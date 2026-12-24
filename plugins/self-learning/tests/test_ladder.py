"""sl-ladder: the trust level from the user's decisions. It informs only; nothing is promoted or injected by it."""
from __future__ import annotations

import os
import subprocess
import unittest

from test_promote import AGENT, PLUGIN, Base, read  # puts lib/ on sys.path

import gate  # noqa: E402
import ladder  # noqa: E402


class Rows:
    """Ledger rows as promote.history() returns them."""

    def __init__(self):
        self.rows, self.next = [], 0

    def add(self, action, draft=None, **fields):
        if draft is None:
            self.next += 1
            draft = self.next
        self.rows.append(dict(fields, action=action, draft="%064x" % draft, n=len(self.rows) + 1))
        return self

    def yes(self, count=1, draft=None):
        """Promote bytes the verifier passed, as sl-promote requires."""
        for _ in range(count):
            sha = draft
            if sha is None:
                self.next += 1
                sha = self.next
            self.add("verify", sha, verdict="pass").add("promote", sha)
        return self

    def no(self, count=1, verdict="pass", draft=None):
        for _ in range(count):
            self.add("reject", draft, verdict=verdict)
        return self

    def back(self, count=1):
        for _ in range(count):
            self.add("rollback", 1)
        return self

    def level(self, money=False):
        return ladder.level(self.rows, money)["level"]


class Assisted(unittest.TestCase):
    def test_no_history_is_manual(self):
        self.assertEqual(Rows().level(), "manual")

    def test_six_decisions_are_needed(self):
        self.assertEqual(Rows().yes(5).level(), "manual")
        self.assertEqual(Rows().yes(6).level(), "assisted")

    def test_a_reject_of_a_verifier_fail_agrees(self):
        self.assertEqual(Rows().no(6, verdict="fail").level(), "assisted")

    def test_a_reject_without_a_verdict_is_not_counted(self):
        self.assertEqual(Rows().yes(5).no(3, verdict=None).level(), "manual")

    def test_ninety_percent_below_ten_decisions(self):
        self.assertEqual(Rows().no().yes(5).level(), "manual")          # 5 of 6
        self.assertEqual(Rows().no().yes(8).level(), "manual")          # 8 of 9

    def test_ninety_percent_of_ten(self):
        self.assertEqual(Rows().no().yes(9).level(), "assisted")        # 9 of 10
        self.assertEqual(Rows().no(2).yes(8).level(), "manual")         # 8 of 10

    def test_only_the_last_ten_count(self):
        self.assertEqual(Rows().no(2).yes(9).level(), "assisted")

    def test_losing_agreement_gives_manual_again(self):
        r = Rows().yes(10).no()
        self.assertEqual(r.level(), "assisted")                         # 9 of 10
        self.assertEqual(r.no().level(), "manual")                      # 8 of 10

    def test_repeating_a_decision_on_the_same_bytes_counts_once(self):
        self.assertEqual(Rows().yes(4).no(5, verdict="fail", draft=99).level(), "manual")
        self.assertEqual(Rows().yes(8, draft=1).level(), "manual")

    def test_a_later_verifier_fail_of_promoted_bytes_is_a_disagreement(self):
        r = Rows().yes(6).add("verify", 6, verdict="fail")
        self.assertEqual(r.level(), "manual")

    def test_a_reject_of_earlier_promoted_bytes_replaces_that_decision(self):
        got = ladder.level(Rows().yes(6).no(draft=1).rows, False)
        self.assertEqual((got["level"], got["decisions"], got["agreed"], got["window"]), ("manual", 6, 5, 6))

    def test_a_promotion_the_verifier_did_not_pass_first_is_a_disagreement(self):
        self.assertEqual(Rows().yes(5).add("promote").level(), "manual")                      # 5 of 6
        got = ladder.level(Rows().yes(5).add("promote", 50).add("verify", 50, verdict="pass").rows, False)
        self.assertEqual((got["level"], got["decisions"], got["agreed"]), ("manual", 6, 5))

    def test_a_disagreement_is_never_taken_back(self):
        got = ladder.level(Rows().no(draft=1).yes(draft=1).no(verdict="fail", draft=1).rows, False)
        self.assertEqual((got["decisions"], got["agreed"]), (1, 0))


class Automatic(unittest.TestCase):
    def test_ten_more_clean_promotions_are_needed(self):
        self.assertEqual(Rows().yes(15).level(), "assisted")            # 6 to get there and 9 more
        self.assertEqual(Rows().yes(16).level(), "automatic")

    def test_rejects_are_not_promotions(self):
        self.assertEqual(Rows().yes(15).no(5, verdict="fail").level(), "assisted")

    def test_a_disagreement_restarts_the_count(self):
        r = Rows().yes(15).no()
        self.assertEqual(r.yes(9).level(), "assisted")
        self.assertEqual(r.yes().level(), "automatic")

    def test_a_disagreement_drops_automatic_to_assisted(self):
        r = Rows().yes(16).no()
        self.assertEqual(r.level(), "assisted")                         # 9 of 10 is still enough for assisted
        self.assertEqual(r.yes(9).level(), "assisted")
        self.assertEqual(r.yes().level(), "automatic")

    def test_a_later_verifier_fail_drops_automatic_to_assisted(self):
        self.assertEqual(Rows().yes(16).add("verify", 16, verdict="fail").level(), "assisted")

    def test_promoting_the_same_bytes_again_does_not_count(self):
        self.assertEqual(Rows().yes(15).yes(5, draft=1).level(), "assisted")


class Rollback(unittest.TestCase):
    def test_a_rollback_drops_one_level(self):
        r = Rows().yes(16).back()
        self.assertEqual(r.level(), "assisted")
        self.assertEqual(r.back().level(), "manual")
        self.assertEqual(r.back().level(), "manual")
        self.assertEqual(Rows().yes(6).back().level(), "manual")

    def test_assisted_needs_six_new_decisions_after_a_rollback(self):
        r = Rows().yes(6).back()
        self.assertEqual(r.yes(5).level(), "manual")
        self.assertEqual(r.yes().level(), "assisted")

    def test_automatic_needs_ten_new_promotions_after_a_rollback(self):
        r = Rows().yes(16).back()
        self.assertEqual(r.yes(9).level(), "assisted")
        self.assertEqual(r.yes().level(), "automatic")

    def test_a_rollback_restarts_the_count_towards_automatic(self):
        r = Rows().yes(6).back().yes(15)
        self.assertEqual(r.level(), "assisted")
        self.assertEqual(r.yes().level(), "automatic")

    def test_disagreements_after_a_rollback_still_give_manual(self):
        self.assertEqual(Rows().yes(16).back().no(2).level(), "manual")


class MoneyPath(unittest.TestCase):
    def test_money_path_is_manual_whatever_the_record(self):
        r = Rows().yes(40)
        self.assertEqual(r.level(), "automatic")
        for money in (True, None, "false", 0):
            self.assertEqual(r.level(money=money), "manual", money)


class Command(Base):
    def run_ladder(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        return subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "sl-ladder"), *args], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, cwd=self.tmp, env=env)

    def shown(self):
        done = self.run_ladder(AGENT, "--data", self.data)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def tree(self):
        out = {}
        for top in (self.data, self.project):
            for folder, _, files in os.walk(top):
                out.update({os.path.join(folder, f): read(os.path.join(folder, f)) for f in files})
        return out

    def decide(self, count):
        for i in range(count):
            self.promote(self.ready(name="grep-%d" % i))

    def test_help(self):
        done = self.run_ladder("--help")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("information only", " ".join(done.stdout.split()))

    def test_levels_from_a_real_ledger(self):
        self.assertIn("level: manual", self.shown())
        self.decide(6)
        self.assertIn("level: assisted", self.shown())

    def test_money_path_and_missing_goal_are_manual(self):
        self.decide(6)
        self.goal("money_path: true")
        self.assertIn("level: manual", self.shown())
        self.assertIn("money-path", self.shown())
        os.remove(os.path.join(self.data, "agents", AGENT, "GOAL.md"))
        self.assertIn("level: manual", self.shown())

    def test_the_stored_flag_or_the_projects_agent_file_is_manual(self):
        self.decide(6)
        agent_file = os.path.join(self.project, ".claude", "agents", AGENT + ".md")
        os.makedirs(os.path.dirname(agent_file))
        with open(agent_file, "w", encoding="utf-8") as fh:
            fh.write("---\nname: scout\nmetadata:\n  money_path: true\n---\n")
        self.assertIn("level: assisted", self.shown())                  # no project was named
        out = self.run_ladder(AGENT, "--data", self.data, "--project", self.project).stdout
        self.assertIn("level: manual", out)
        self.assertIn("reason: money-path agent", out)
        done = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "sl-ladder"), AGENT, "--data", self.data],
                              capture_output=True, text=True, cwd=self.tmp,
                              env=dict(os.environ, CLAUDE_PROJECT_DIR=self.project))
        self.assertIn("reason: money-path agent", done.stdout)          # the default project
        os.remove(agent_file)
        with open(os.path.join(self.data, "agents", AGENT, "money_path"), "w", encoding="utf-8") as fh:
            fh.write("x\n")
        self.assertIn("reason: money-path agent", self.shown())

    def test_a_broken_ledger_is_manual(self):
        self.decide(6)
        log = os.path.join(self.data, "agents", AGENT, "ledger.jsonl")
        whole = read(log)
        stray = (b'{"v":1,"n":99,"ts":"t","action":"rollback","target":98,"level":"user","name":"x",'
                 b'"draft":"' + b"0" * 64 + b'","before":null,"project":""}\n')
        for bad in (whole + b"not json\n", whole[:-1], whole + stray):
            with open(log, "wb") as fh:
                fh.write(bad)
            out = self.shown()
            self.assertIn("level: manual", out)
            self.assertIn("cannot be read", out)

    def test_a_bad_agent_name_is_refused(self):
        done = self.run_ladder("../x", "--data", self.data)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("level:", done.stdout)

    def test_automatic_promotes_and_injects_nothing(self):
        self.decide(16)
        gated = self.draft(name="run-lint")
        self.assertEqual(gate.check(read(gated), self.data, project=self.project), [])
        verified = self.ready(name="read-twice")
        before = self.tree()
        out = self.shown()
        self.assertIn("level: automatic", out)
        self.assertIn("nothing is promoted or injected by itself", out)
        self.assertEqual(self.tree(), before)                          # sl-ladder writes nothing
        for name in ("run-lint", "read-twice"):
            self.assertFalse(os.path.exists(self.learned(name=name)))
            self.assertNotIn(name, [lesson["name"] for lesson in self.approved()])
        self.refused("no verifier pass", self.promote, gated)
        self.refused("approval does not match", self.promote, verified, approve="")
        self.assertEqual(len(self.approved()), 16)


if __name__ == "__main__":
    unittest.main()

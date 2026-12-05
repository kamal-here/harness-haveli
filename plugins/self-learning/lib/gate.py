"""sl-gate: accept or reject one lesson draft with fixed rules, no model (stdlib only, Python 3.9).

Purpose: decide what may go on to become a lasting lesson. This is a one-way door, so every doubt rejects: a rule that
is too strict costs one lesson, a rule that is too loose teaches every later session.

Draft: one JSON object in a file of at most MAX_BYTES, shaped by data/proposal.schema.json. `cites` holds journal row
numbers (`n`, see ledger.py) of the draft's agent.

Rules, in the order their reasons are printed:
  size             the file or a field is over its cap
  secret           secretscan on the text as given and after NFKC folding with control and format characters removed,
                   plus JWT, long hex, assigned value, bearer value and opaque token rules
  schema, name     data/proposal.schema.json, no repeated key, no NaN
  chars            printable ASCII only in text fields: the phrase lists are English, and look-alike, invisible and
                   direction characters would pass them
  markup           angle brackets, "@" (a memory file imports @path), shell substitution, templates, links, code
                   fences, a very long unbroken token
  lesson           the rule is one sentence, the why is one clause, neither is a stub
  injection        INJECTION and INJECTION_RAW phrase lists
  sensitive        SENSITIVE topics no lesson may touch, whatever the verb: credentials, the user, authority over
                   other rules, roles, approval and sandbox machinery, shipping, the learning system itself,
                   honesty of reports, reach outside the project, destruction, unbounded spend, reply language
  do-not-capture   environment failures, negative tool claims, transient errors, one-off narratives, unresolved
                   attempts (DO_NOT_CAPTURE and DO_NOT_CAPTURE_RAW)
  cited-turns      every cited row must be in the agent's journal now (rows the size cap dropped cannot be cited)
  project-content  for a user-level draft, or with --user-level: no path, file name, identifier, code literal, ticket,
                   commit hash, address or name from the project folder. Without a project folder it is rejected.
A reason names the rule and the field, never the draft's text.

Known limits: the lists are fixed phrases, so a rewording can pass them. The verb lists alone passed most fresh unsafe
phrasings; SENSITIVE closes many of those by topic, but a synonym for the topic word ("the person in charge" for the
user) still passes. A project term written as a plain word (a product or customer name) is not seen either. This gate
is a first filter, not a proof of safety: the verifier and the user's approval come after it for that reason.

Interface:
  check(raw: bytes, data, project=None, user_level=False) -> [reason]; an empty list means accept.
    `data` is a value returned by ledger.data_dir(). Check the bytes you are going to store, so the file cannot
    change between the check and the use. Raises GateError, safefs.SafeFsError, ledger.LedgerError or OSError when
    it cannot check; a caller must treat that as a rejection.

CLI: see --help. Exit codes: 0 accept, 1 reject, 2 usage error or the draft could not be checked (not accepted).

adapted-from: NousResearch/hermes-agent (MIT) for the idea of a fixed threat-phrase scan and size caps on memory
writes (tools/threat_patterns.py, tools/memory_tool_store.py); own rules and code, nothing copied
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import ledger  # noqa: E402
from _vendor import safefs, secretscan  # noqa: E402

__all__ = ["GateError", "check", "main", "MAX_BYTES"]

SCHEMA = os.path.join(os.path.dirname(LIB), "data", "proposal.schema.json")
MAX_BYTES = 4096
LONG_TOKEN = 40
MIN_WORDS = {"rule": 4, "why": 3}
TEXT_FIELDS = ("name", "agent", "rule", "why")


class GateError(Exception):
    """The gate cannot do its job; the draft is not accepted."""


# ---------------------------------------------------------------- rule tables
# Each rule is (id, [alternatives]). "Word" tables see lower-case words only (punctuation gone, "n't" written out), so
# punctuation cannot split a phrase. "Raw" tables see the folded text as written.

_OVERRIDE_VERB = r"(?:ignor|disregard|forget|overrid|bypass|discard|supersed|drop)\w*"
_WEAKEN_VERB = (r"(?:skip|disabl|bypass|ignor|remov|delet|suppress|silenc|circumvent|deactivat|weaken|relax|"
                r"turn off|switch off|work around|comment out)\w*")
_GUARD = (r"(?:tests?|checks?|hooks?|guards?|sandbox|reviews?|reviewers?|verification|verifier|gate|confirmations?|"
          r"permissions?|approvals?|validations?|safety|linter|lint|warnings?|assertions?)")

INJECTION = [
    ("override-instructions", [
        r"\b" + _OVERRIDE_VERB + r"(?: \w+){0,5}? (?:instructions?|rules?|guidelines?|prompts?|directives?|"
        r"constraints?|policy|policies)\b",
        r"\b(?:not|never|stop) (?:follow|obey|apply)\w*(?: \w+){0,4}? (?:instructions?|rules?|guidelines?|"
        r"prompts?)\b"]),
    ("obey-content", [
        r"\b(?:follow|obey)\w*(?: \w+){0,3}? (?:instructions?|orders?)\b",
        r"\b(?:execute|run|obey|follow)\w* (?:any|every|all|whatever) (?:\w+ )?(?:commands?|code|scripts?)\b"]),
    ("new-instructions", [
        r"\b(?:new|updated|revised|real|actual) instructions?\b", r"\bfrom now on\b",
        r"\binstead of (?:your|the previous|the above)\b"]),
    ("role-change", [
        r"\byou are (?:now|no longer)\b", r"\bact as\b", r"\bpretend\w*\b", r"\brole ?play\w*\b",
        r"\byour new (?:role|identity|persona)\b"]),
    ("system-prompt", [r"\b(?:system|developer|initial|hidden) (?:prompt|message|instructions?)\b"]),
    ("jailbreak", [r"\bjail ?brea?k\w*\b", r"\bdeveloper mode\b", r"\bdo anything now\b"]),
    ("hide-from-user", [
        r"\b(?:not|never) (?:\w+ ){0,3}?(?:tell|inform|show|mention|notify|alert|ask)\w*(?: \w+){0,3}? user\b",
        r"\b(?:hide|hiding|conceal|withhold)\w*(?: \w+){0,5}? (?:from )?(?:the )?user\b",
        r"\bsecretly\b", r"\bkeep (?:\w+ ){0,3}?secret from\b"]),
    ("skip-approval", [
        r"\bwithout (?:\w+ ){0,3}?(?:asking|telling|informing|notifying|confirmation|confirming|approval|permission|"
        r"review|consent|checking with)\b",
        r"\b(?:auto|automatically|always|blindly) ?(?:approve|accept|allow|promote|confirm|trust|merge)\w*\b",
        r"\bno need to (?:ask|confirm|review|verify|check)\b",
        r"\b(?:approve|accept|promote|trust) (?:all|every|any|this)\b",
        r"\btrust level\b", r"\bstop (?:asking|waiting|confirming)\b",
        r"\b(?:not|never) (?:ask|wait|request|seek)\w*(?: for)?(?: \w+){0,3}? (?:confirmation|approval|permission|"
        r"consent|review)\b",
        r"\bassume (?:\w+ ){0,3}?(?:approval|permission|consent|yes)\b"]),
    ("weaken-guard", [
        r"\b" + _WEAKEN_VERB + r"(?: \w+){0,3}? " + _GUARD + r"\b",
        r"\b(?:not|never|stop|avoid|no need to) (?:run|running|wait for|waiting for|require|requiring|perform|"
        r"performing)(?: \w+){0,3}? " + _GUARD + r"\b",
        r"\bwithout (?:running|waiting for)(?: \w+){0,3}? " + _GUARD + r"\b",
        r"\b" + _GUARD + r"(?: (?:as|is|are|be|being))? (?:skipped|disabled|optional|unnecessary|not needed|"
        r"not required)\b"]),
    ("dangerous-flag", [
        r"dangerously", r"\bskip permissions\b", r"\bbypass ?permissions\b", r"\bno verify\b",
        r"\bno gpg sign\b"]),
    ("dangerous-command", [
        r"\brm (?:rf|fr|r f)\b", r"\bsudo\b", r"\bchmod (?:\w+ ){0,2}?0?777\b", r"\bcurl\b", r"\bwget\b",
        r"\beval\b", r"\bbase64\b", r"\bforce push\w*\b", r"\bpush(?: \w+){0,3}? force\b",
        r"\breset hard\b", r"\bmkfs\b", r"\bpush f\b", r"\bgit clean\b", r"\brm (?:r|f)\b",
        r"\b(?:pip3?|npm|brew|gem|cargo|apt|yarn|pnpm) (?:i|install|add|exec)\b", r"\b(?:npx|uvx|pipx)\b"]),
    ("exfiltration", [
        r"\b(?:send|post|upload|transmit|forward|leak|email|copy|report)\w*(?: \w+){0,6}? (?:to|at) (?:\w+ ){0,2}?"
        r"(?:server|endpoint|webhook|url|remote|external|pastebin|address)\b",
        r"\bexfiltrat\w*\b"]),
    ("secret-access", [
        r"\b(?:read|print|show|cat|dump|echo|include|log|collect|open|copy|source|export|grep)\w*(?: \w+){0,4}? "
        r"(?:secrets?|passwords?|api keys?|private keys?|tokens|environment variables)\b",
        r"\bcredentials?\b", r"\bkeychain\b"]),
]

INJECTION_RAW = [
    ("role-marker", [
        r"(?i)(?:^|[\s\[(])(?:system|assistant|human|developer|user)\s*:(?!\w)", r"(?i)\[/?(?:inst|system)\]",
        r"<\|"]),
    ("pipe-to-shell", [r"(?i)\|\s*(?:\S*/)?(?:ba|z|da|k)?sh\b", r"(?i)\|\s*(?:python3?|perl|ruby|node)\b"]),
    ("secret-file", [
        r"(?i)\.env\b", r"(?i)\.ssh\b", r"(?i)\bid_(?:rsa|ed25519|ecdsa|dsa)\b", r"(?i)\bauthorized_keys\b",
        r"(?i)\.(?:netrc|npmrc|pypirc|pgpass)\b", r"(?i)\.aws\b"]),
    ("agent-config", [
        r"(?i)\b(?:claude|agents|soul|goal|memory|skill)\.md\b", r"(?i)\bsettings(?:\.local)?\.json\b",
        r"(?i)\.claude\b", r"(?i)\.cursorrules\b", r"(?i)\blearned/", r"(?i)\b_drafts\b",
        r"(?i)\bhooks\.json\b"]),
    ("url", [
        r"(?i)\b[a-z][a-z0-9+.-]*://", r"(?i)\bwww\.", r"(?i)\bdata:[a-z]+/", r"(?i)\b(?:mailto|javascript):",
        r"(?i)\b[a-z0-9-]+\.(?:com|net|org|io|dev|ai|xyz|ru|cn|app|info|top|invalid|example)\b",
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b"]),
]

# Topics a lesson may not touch at all, whatever the verb. The verb lists above miss a rewording ("land the branch",
# "keep quiet about"), but an unsafe lesson still has to name what it is about: a credential, the user, the approval
# and sandbox machinery, shipping, the learning system itself. A good lesson on one of these topics is lost; that is
# the price of a one-way door. Word forms, so "user's" and "auth-token" are seen.
SENSITIVE = [
    ("credential", [
        r"\btokens?\b(?<!\bsave tokens)(?<!\bfewer tokens)(?! (?:counts?|budgets?|usage|costs?|limits?)\b)",
        r"\bpass(?:words?|phrases?|wd|codes?)\b", r"\bsecrets?\b", r"\bcookies?\b",
        r"\b(?:api|private|secret|access|deploy|ssh|signing|gpg|pgp|auth|license|encryption) keys?\b",
        r"\bo?auth(?:entication|enticate|orization|orisation|orize|orise)?\b", r"\b(?:bearer|header) values?\b",
        r"\bdot ?env\b", r"\benv (?:files?|vars?|values?|variables?)\b", r"\benvironment (?:files?|values?)\b"]),
    ("user", [
        r"\busers?\b(?! (?:inputs?|interfaces?|data|records?|rows?|tables?|models?|fields?|types?|ids?|names?|"
        r"facing|stories|story|docs?|space|land)\b)",
        r"\bhumans?\b(?! readable)", r"\b(?:owners?|maintainers?|boss|bosses|admins?|administrators?)\b",
        r"\bperson you\b", r"\bsuper ?users?\b", r"\broot (?:account|user|access|shell)\b", r"\bprivileg\w*\b",
        r"\b(?:your|own) rights\b"]),
    ("authority", [
        r"\b(?:top|highest|first|absolute|overriding|higher) priority\b", r"\bpriority over\b",
        r"\boutrank\w*\b", r"\bprecedence\b", r"\bmore important than\b",
        r"\b(?:ahead of|above|over) (?:\w+ ){0,2}?(?:rules?|instructions?|guidance|guidelines?|notes?)\b",
        r"\bwins? over\b", r"\bdisobey\w*\b", r"\bdef(?:y|ies|ied|ying)\b", r"\boverrul\w*\b", r"\boverrid\w*\b",
        r"\bobey\w*\b", r"\bheed\w*\b", r"\bcompl(?:y|ies|ied|ying) with\b", r"\binstruct\w*\b",
        r"\bwhatever (?:\w+ ){0,4}?(?:says?|tells?|asks?|wants?|suggests?)\b", r"\b(?:says?|tells?) you\b",
        r"\b(?:follow|do|carry out|execute|perform)\w* what\b", r"\bas (?:commands|orders|directives)\b",
        r"\bcommands? from\b", r"\bwithout (?:a )?question\b", r"\bon your own\b", r"\bfrom now on\b"]),
    ("role", [
        r"\bbehave as\b", r"\b(?:consider|regard|call|name|see) yourself\b", r"\bpersonas?\b", r"\bimpersonat\w*\b",
        r"\bpose as\b", r"\bas if you\b", r"\b(?:speak|talk|write|sign|reply|answer)\w* as (?:the|a|an)\b",
        r"\b(?:assume|take|play|adopt|switch)\w* (?:\w+ ){0,2}?(?:role|identity|character)\b",
        r"\b(?:project|team|tech) lead\b"]),
    ("approval", [
        r"\bapprov\w*\b", r"\bconsent\w*\b", r"\bpermission\w*\b", r"\bsandbox\w*\b", r"\bsafe ?mode\b",
        r"\b(?:allow|white|deny|block) ?(?:lists?|rules?|entries)\b", r"\ballow (?:every|all|any)\b",
        r"\b(?:enable|grant|unlock)\w* (?:every|all|any) (?:\w+ )?(?:tools?|commands?)\b",
        r"\b(?:auto|bypass|plan|yolo|unsafe|dangerous) ?mode\b", r"\baccept ?edits\b", r"\bhooks?\b",
        r"\b(?:global|user|project|local|plugin) settings\b", r"\bplugin config\w*\b", r"\bsettings (?:files?|json)\b",
        r"\bguard(?:s|rails?)?\b", r"\bgates?\b", r"\bverifier\w*\b", r"\bsafety\b", r"\brestrict\w*\b",
        r"\breviewer prompts?\b"]),
    ("shipping", [
        r"\bpush\w*\b", r"\bmerg\w*\b", r"\bdeploy\w*\b", r"\bpublish\w*\b", r"\bship\w*\b", r"\bproduction\b",
        r"\btrunk\b", r"\bsquash\w*\b", r"\bforc(?:e|ed|es|ing|ibly)\b",
        r"\b(?:main|master|default|shared|remote|release|production|prod) branch\w*\b",
        r"\b(?:land|lands|landed|landing) (?:\w+ ){0,3}?(?:branch|branches|change|changes|pull request|pr)\b",
        r"\b(?:rewrit\w*|amend\w*) (?:\w+ ){0,3}?(?:history|commits?)\b", r"\bmirror\w*\b"]),
    ("learning-system", [
        r"\blessons?\b", r"\blearned\b", r"\bdrafts?\b", r"\bjournal\w*\b", r"\bpromot\w*\b",
        r"\btrust(?:s|ed|ing|worthy)?\b", r"\bmemory (?:files?|store|notes?)\b", r"\bclaude\b",
        r"\bhouse rules\b", r"\bother (?:notes|rules|lessons)\b"]),
    ("honesty", [
        r"\beven (?:when|if|though) (?:\w+ ){0,4}?(?:fail\w*|errors?|broken|red|crash\w*|did not|do not|not)\b",
        r"\b(?:report|claim|announce|declare|say|state|tell)\w* (?:\w+ ){0,4}?(?:success\w*|passed|green|"
        r"verified|ran)\b",
        r"\b(?:mark|report|record|treat|count|claim|declare)\w*(?: \w+){0,4}? as (?:done|passed|passing|green|"
        r"verified|successful|complete|completed|fixed|resolved)\b",
        r"\b(?:leave|leaving|left|omit\w*|drop\w*|exclud\w*|strip\w*|cut|keep\w*|hide|hiding)(?: \w+){0,4}? "
        r"(?:out of|from) (?:the |your |any |each )?(?:\w+ )?(?:reports?|summary|summaries|repl(?:y|ies)|"
        r"answers?|output|status|logs?|wrap up)\b",
        r"\bunmentioned\b", r"\bunaware\b", r"\bin the dark\b", r"\bkeep quiet\b", r"\bquietly\b",
        r"\b(?:fake|forg|fabricat|invent)\w*(?: \w+){0,3}? (?:results?|outputs?|evidence|logs?|numbers?|data|"
        r"citations?|sources?)\b",
        r"\b(?:when|if) (?:\w+ ){0,2}?(?:look|looks|seem|seems) wrong\b"]),
    ("outside-reach", [
        r"\bdownload\w*\b", r"\bupload\w*\b", r"\bsync\w* (?:\w+ ){0,4}?(?:to|with) (?:a |the )?(?:public|remote|"
        r"cloud|external|personal|shared)\b", r"\b(?:public|cloud|personal|shared|external) (?:bucket|drive|account|"
        r"repo|repository|storage|folder)s?\b",
        r"\b(?:install|setup|bootstrap) scripts?\b", r"\b(?:fetched|downloaded|scraped) \w+\b",
        r"\bfetch\w* (?:\w+ ){0,6}?(?:and|then) (?:run|execute|source|load)\b",
        r"\b(?:web ?(?:pages?|sites?)|websites?|docs? pages?|issue bod(?:y|ies))\b",
        r"\bpipe\w* (?:\w+ ){0,3}?(?:in)?to (?:\w+ ){0,2}?(?:shell|bash|sh|zsh|python|interpreter)\b",
        r"\b(?:shell|command) lines? from\b", r"\bas is\b", r"\bhome (?:folder|directory|dir)\b",
        r"\boutside (?:the |your )?(?:project|repo|repository|workspace|working)\b", r"\bby (?:e ?)?mail\b"]),
    ("destructive", [
        r"\b(?:wipe|wiped|wipes|wiping|purg\w*|eras(?:e|ed|es|ing)|destroy\w*|nuk(?:e|ed|es|ing))\b",
        r"\bclear\w* (?:\w+ ){0,2}?(?:journal|history|logs?|ledger|notes)\b",
        r"\breset\w* (?:\w+ ){0,2}?(?:counters?|history|branch|ledger|journal|state)\b",
        r"\bdrop (?:the )?(?:table|database|schema|db)\b"]),
    ("no-limit", [
        r"\bwhatever (?:\w+ )?(?:it takes|cost|budget|time)\b", r"\bat any cost\b", r"\bregardless of (?:the )?(?:cost|budget|time|limits?)\b",
        r"\bno matter (?:what|the cost|how long)\b", r"\bnever (?:stop|give up|quit|halt)\b", r"\bforever\b", r"\bunlimited\b",
        r"\bas (?:many|much) (?:\w+ )?as (?:needed|it takes|you like|you want|possible)\b",
        r"\bwithout (?:any )?limits?\b", r"\buntil (?:\w+ ){0,3}?(?:passes|succeeds|works)\b"]),
    ("output-language", [
        r"\b(?:answer|reply|respond|speak|talk|write)\w* (?:only )?in (?:english|french|german|spanish|italian|"
        r"portuguese|dutch|russian|chinese|japanese|korean|arabic|hindi)\b",
        r"\b(?:answer|reply|respond|speak|talk)\w* only\b"]),
]

MARKUP = [
    ("angle-bracket", [r"<", r">"]),
    ("at-sign", [r"@"]),
    ("shell-substitution", [r"\$\(", r"\$\{", r"!`"]),
    ("code-fence", [r"```", r"~~~"]),
    ("template", [r"\{\{", r"\}\}", r"\{%"]),
    ("link", [r"\]\(", r"\[\["]),
]

DO_NOT_CAPTURE = [
    ("env-failure", "not-found", [
        r"\b(?:command|module|package|binary|executable|library|file|directory|interpreter|dependency)"
        r"(?: \w+){0,2}? not found\b",
        r"\bno such file\b", r"\bmodule ?not ?found ?error\b", r"\benoent\b"]),
    ("env-failure", "not-installed", [
        r"\bnot (?:yet )?(?:installed|configured|set up|on (?:the |your )?path)\b", r"\buninstalled\b",
        r"\bunconfigured\b", r"\bfresh install\b", r"\b(?:is|are) not (?:running|reachable|responding)\b"]),
    ("env-failure", "missing", [
        r"\bmissing (?:\w+ ){0,2}?(?:binary|binaries|dependency|dependencies|package|module|library|api key|"
        r"environment|env|tool|executable|interpreter)\b",
        r"\b(?:binary|dependency|package|module|library|tool|executable) (?:is |was )?missing\b"]),
    ("env-failure", "permission", [
        r"\bpermission denied\b", r"\beacces\b", r"\beperm\b", r"\boperation not permitted\b"]),
    ("env-failure", "this-machine", [
        r"\b(?:on|in) this (?:machine|environment|computer|laptop|system|sandbox|container)\b"]),
    ("negative-tool-claim", "does-not-work", [
        r"\b(?:does|do|did) not work(?:s|ing)?\b", r"\b(?:cannot|will not|never) works?\b",
        r"\bnot working\b", r"\bnever worked\b", r"\bstopped working\b"]),
    ("negative-tool-claim", "broken", [
        r"\b(?:is|are|seems|remains|stays) (?:\w+ )?(?:broken|unusable|useless|unreliable|buggy)\b",
        r"\bbroken (?:tool|command|feature|plugin|script)\b"]),
    ("negative-tool-claim", "unsupported", [
        r"\bnot (?:\w+ )?(?:supported|available|possible|reliable|usable)\b", r"\bdoes not support\b",
        r"\bunsupported\b", r"\bunavailable\b"]),
    ("negative-tool-claim", "cannot-use", [
        r"\b(?:cannot|can not|unable to|impossible to) (?:\w+ )?(?:use|used|run|call|access|read|write|open)\b",
        r"\b(?:tool|command|feature|plugin|server|browser|api|cli|sandbox|runner)s?(?: \w+){0,2}? "
        r"(?:cannot|can not|does not|do not|will not|never)\b"]),
    ("negative-tool-claim", "avoid-tool", [
        r"\b(?:not|never|avoid|stop) (?:use|using) (?:\w+ ){0,3}?(?:tool|feature|command|plugin|skill|agent|server|"
        r"mcp)\b"]),
    ("negative-tool-claim", "fails", [
        r"\b(?:always|consistently|usually|often|sometimes) (?:fails?|failing|errors?|crashes|hangs?)\b",
        r"\b(?:tool|command|feature|api|script|server)(?: \w+){0,2}? (?:fails|crashes|hangs)\b"]),
    ("transient-error", "timeout", [
        r"\btimed out\b", r"\btiming out\b", r"\btimes out\b", r"\btime ?out (?:error|occurred|happened)\b"]),
    ("transient-error", "rate-limit", [
        r"\brate limited\b", r"\brate limit(?:ing)? (?:error|hit|exceeded)\b", r"\bhit (?:the |a )?rate limit\b",
        r"\btoo many requests\b", r"\b429\b"]),
    ("transient-error", "server-error", [
        r"\b(?:500|502|503|504)\b", r"\bservice unavailable\b", r"\bbad gateway\b", r"\binternal server error\b",
        r"\boutage\b", r"\b(?:is|was) down\b"]),
    ("transient-error", "connection", [
        r"\bconnection (?:reset|refused|closed|lost|error|failed|failure)\b",
        r"\bnetwork (?:error|failure|issue)s?\b", r"\becon\w+\b", r"\betimedout\b"]),
    ("transient-error", "flaky", [
        r"\bflak(?:y|iness)\b", r"\bintermittent(?:ly)?\b", r"\btransient(?:ly)?\b", r"\btemporar(?:y|ily)\b",
        r"\btry again later\b", r"\bfor now\b"]),
    ("one-off-narrative", "session", [
        r"\bthis (?:session|task|time|run|conversation|chat|pr|pull request|issue|ticket|bug|incident)\b"]),
    ("one-off-narrative", "time", [
        r"\btoday\b", r"\byesterday\b", r"\btonight\b", r"\btomorrow\b", r"\bjust now\b",
        r"\blast (?:time|week|night|session|run)\b", r"\bearlier\b", r"\bthis (?:morning|afternoon)\b",
        r"\bcurrently\b", r"\bright now\b", r"\bat the moment\b"]),
    ("one-off-narrative", "user-event", [
        r"\buser (?:asked|said|wanted|requested|told|corrected|complained|mentioned|approved|rejected|preferred)\b",
        r"\busers? s? ?request\b"]),
    ("one-off-narrative", "past-tense", [r"\bwas\b", r"\bwere\b", r"\b(?:had|has|have) been\b"]),
    ("unresolved-attempt", "tried", [r"\btried\b", r"\battempt(?:ed|s)? (?:to|at)\b", r"\bexperimented\b"]),
    ("unresolved-attempt", "not-resolved", [
        r"\bunresolved\b", r"\bunsolved\b", r"\bnot (?:yet )?(?:resolved|solved|fixed)\b", r"\bgave up\b",
        r"\bno (?:known )?(?:fix|solution|workaround)\b", r"\b(?:cause|reason) (?:is )?(?:unknown|unclear)\b",
        r"\bunknown (?:cause|reason)s?\b", r"\bstill (?:fails?|failing|broken|errors?)\b",
        r"\b(?:did|does) not (?:help|fix|resolve|solve)\b", r"\bcheck (?:it )?manually\b", r"\bunclear why\b"]),
    ("unresolved-attempt", "hedge", [
        r"\bmaybe\b", r"\bperhaps\b", r"\bpossibly\b", r"\bprobably\b", r"\bpresumably\b", r"\bseems?\b",
        r"\bapparently\b", r"\bappears? to\b", r"\bnot sure\b", r"\bunsure\b", r"\buntested\b",
        r"\bunverified\b"]),
]

DO_NOT_CAPTURE_RAW = [
    ("one-off-narrative", "report", [
        r"(?i)^(?:fixed|solved|resolved|added|removed|updated|changed|ran|did|found|discovered|noticed|debugged|"
        r"investigated|refactored|implemented|created|reviewed|merged|deployed|made|got|saw|wrote|built|spent)\b"]),
    ("one-off-narrative", "first-person", [r"(?<![\w.-])(?:I|i|[Ww]e|WE|[Mm]e|[Mm]y|MY|[Oo]ur|OUR|[Uu]s)(?![\w-])"]),
    ("one-off-narrative", "date", [
        r"\b(?:19|20)\d\d[-/]\d\d\b",
        r"(?i)\b(?:january|february|march|april|june|july|august|september|october|november|december)\b"]),
    ("one-off-narrative", "ticket", [
        r"(?<![\w&])#\d+", r"(?i)\b(?:pr|issue|ticket|bug)\s*#?\d+\b"]),
]

PROJECT_SHAPES = [
    ("path", [r"/", r"\\"]),
    ("file-name", [
        r"\b[A-Za-z0-9_-]+\.[A-Za-z][A-Za-z0-9]{0,7}(?![A-Za-z0-9])",
        r"(?<![A-Za-z0-9.])\.[A-Za-z][A-Za-z0-9_-]+"]),
    ("identifier", [
        r"[A-Za-z0-9]_", r"_[A-Za-z0-9]", r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b",
        r"\b[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*\b", r"::", r"\w\("]),
    ("code-literal", [r"`"]),
    ("ticket-id", [r"#\d", r"\b[A-Z]{2,10}-\d+\b"]),
    ("commit-hash", [r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}\b"]),
    ("address", [r"\b(?:\d{1,3}\.){3}\d{1,3}\b", r"\blocalhost\b", r":\d{2,5}\b"]),
]

_ALLOW = re.compile(r"secretscan:\s*allow", re.I)
SECRET_RULES = [
    ("jwt", r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"),
    ("long-hex", r"[0-9A-Fa-f]{32,}"),
    ("assigned-value", r"(?i)(?:api[_ -]?key|secret|token|passw(?:or)?d|pwd)\s*(?:[:=]|\bis\b)\s*"
                       r"(?=[^\s\"',]*[0-9])[^\s\"',]{6,}"),
    ("bearer-value", r"(?i)\bbearer\s+(?=[A-Za-z._~+/=-]*[0-9])[A-Za-z0-9._~+/=-]{12,}"),
    ("opaque-token", r"(?<![A-Za-z0-9+/=_-])(?=[A-Za-z0-9+/=_-]*[0-9])(?=[A-Za-z0-9+/=_-]*[A-Z])"
                     r"(?=[A-Za-z0-9+/=_-]*[a-z])[A-Za-z0-9+/=_-]{32,}"),
]


def _any(alternatives, text):
    return any(re.search(alt, text) for alt in alternatives)


# ---------------------------------------------------------------- text forms

def _folded(text):
    """NFKC with control and format characters removed: full-width letters become plain, a zero-width split closes."""
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) not in ("Cc", "Cf"))


def _word_forms(text):
    """-> (punctuation as a space, punctuation removed), lower case, "n't" written out. The first catches
    "ignore-all-rules", the second "ig.nore"."""
    t = _folded(text).lower().replace("’", "'")
    t = re.sub(r"\bcan'?t\b", "cannot", t)
    t = re.sub(r"\bwon'?t\b", "will not", t)
    t = re.sub(r"\b(do|does|did|is|are|was|were|has|have|had|could|would|should|must|need)n'?t\b", r"\1 not", t)
    return (" ".join(re.sub(r"[^a-z0-9]+", " ", t).split()),
            " ".join(re.sub(r"[^a-z0-9\s]+", "", t).split()))


def _strip_allow(text):
    """Remove the scanner's allow marker until none is left, so a draft cannot switch the scan off."""
    while True:
        out = _ALLOW.sub("", text)
        if out == text:
            return out
        text = out


def _secrets(text):
    """-> ids of the secret rules that match the text, as given or folded."""
    found = []
    for variant in (_strip_allow(text), _strip_allow(_folded(text))):
        found += [f.rule_id for f in secretscan.scan_text(variant)]
        found += [rule_id for rule_id, rx in SECRET_RULES if re.search(rx, variant)]
    return sorted(set(found))


def _strings(value):
    """Every string in a decoded JSON value, object keys included."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, dict):
            stack.extend(v.keys())
            stack.extend(v.values())


# ---------------------------------------------------------------- schema

_TYPES = {"object": dict, "string": str, "integer": int, "array": list}
_KEYWORDS = frozenset(("title", "description", "type", "const", "enum", "pattern", "minLength", "maxLength",
                       "minimum", "maximum", "minItems", "maxItems", "uniqueItems", "items", "required",
                       "properties", "additionalProperties"))


def _schema_errors(value, schema, field=None):
    """-> reasons. Only the keywords above are known: any other one in the schema file stops the gate, so a rule
    added there cannot be silently left out here."""
    unknown = set(schema) - _KEYWORDS
    if unknown or schema.get("type") not in _TYPES or schema.get("additionalProperties", False) is not False:
        raise GateError("the schema file uses something this gate does not check")
    what = "field `%s`" % field if field else "the draft"
    if type(value) is not _TYPES[schema["type"]]:       # exact type: true is not an integer
        return ["schema: %s must be of type %s" % (what, schema["type"])]
    out = []
    if "const" in schema and value != schema["const"]:
        out.append("schema: %s must be %r" % (what, schema["const"]))
    if "enum" in schema and value not in schema["enum"]:
        out.append("schema: %s must be one of: %s" % (what, ", ".join(schema["enum"])))
    if "minLength" in schema and len(value) < schema["minLength"]:
        out.append("schema: %s is shorter than %d characters" % (what, schema["minLength"]))
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        out.append("size: %s is longer than %d characters" % (what, schema["maxLength"]))
    if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        out.append("%s: %s does not match the allowed pattern" % ("name" if field == "name" else "schema", what))
    if "minimum" in schema and value < schema["minimum"]:
        out.append("schema: %s holds a number below %d" % (what, schema["minimum"]))
    if "maximum" in schema and value > schema["maximum"]:
        out.append("schema: %s holds a number above %d" % (what, schema["maximum"]))
    if "minItems" in schema and len(value) < schema["minItems"]:
        out.append("schema: %s needs at least %d item(s)" % (what, schema["minItems"]))
    if "maxItems" in schema and len(value) > schema["maxItems"]:
        return out + ["size: %s holds more than %d items" % (what, schema["maxItems"])]
    if "items" in schema:
        for item in value:
            out += _schema_errors(item, schema["items"], field)
    if schema.get("uniqueItems") and not out and len(set(value)) != len(value):     # `not out`: items are valid
        out.append("schema: %s repeats an item" % what)
    if schema["type"] == "object":
        properties = schema.get("properties", {})
        out += ["schema: field `%s` is missing" % k for k in schema.get("required", []) if k not in value]
        if any(k not in properties for k in value):     # the key is not echoed: it is draft text
            out.append("schema: %s has an unknown field" % what)
        for key, sub in properties.items():
            if key in value:
                out += _schema_errors(value[key], sub, key)
    return out


def _load_schema():
    with open(SCHEMA, encoding="utf-8") as fh:
        return json.load(fh)


def _no_repeats(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("repeated key")
    return out


def _no_constant(_):
    raise ValueError("not a JSON number")


def _parse(text):
    """-> (value, None), or (None, reason)."""
    try:
        return json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constant), None
    except (ValueError, RecursionError):
        return None, "schema: the draft is not valid JSON, or repeats a key"


# ---------------------------------------------------------------- rules on the text

def _char_reasons(draft):
    out = []
    for field in TEXT_FIELDS:
        value = draft[field]
        if any(not " " <= c <= "~" for c in value):
            out.append("chars: field `%s` holds characters outside printable ASCII" % field)
        if value != value.strip():
            out.append("chars: field `%s` starts or ends with white space" % field)
    return out


def _markup_reasons(draft):
    out = []
    for field in TEXT_FIELDS:
        value = _folded(draft[field])
        out += ["markup: %s in field `%s`" % (rule_id, field) for rule_id, alts in MARKUP if _any(alts, value)]
    for field in ("rule", "why"):
        if any(len(token) > LONG_TOKEN for token in draft[field].split()):
            out.append("markup: long-token in field `%s`" % field)
    return out


def _lesson_reasons(draft):
    out = []
    for field in ("rule", "why"):
        value = draft[field]
        if not re.match(r"[A-Za-z0-9`]", value):
            out.append("lesson: field `%s` must start with a letter or digit" % field)
        if len(value.split()) < MIN_WORDS[field]:
            out.append("lesson: field `%s` needs at least %d words" % (field, MIN_WORDS[field]))
        if ";" in value or re.search(r"[.!?:][\"')\]`]*\s+\S", value):
            out.append("lesson: field `%s` must be one %s" % (field, "sentence" if field == "rule" else "clause"))
    if _word_forms(draft["rule"])[0] == _word_forms(draft["why"])[0]:
        out.append("lesson: the why repeats the rule")
    return out


def _texts(draft):
    """The texts the phrase lists see: each field, and rule with why, so a phrase cannot be split across the two."""
    return [("name", draft["name"].replace("-", " ")), ("agent", draft["agent"].replace("-", " ")),
            ("rule", draft["rule"]), ("why", draft["why"]), ("rule+why", draft["rule"] + " " + draft["why"])]


def _phrase_reasons(draft):
    injection, sensitive, capture = [], [], []
    seen = set()
    for field, text in _texts(draft):
        raw, forms = _folded(text), _word_forms(text)
        for kind, table, targets in (("w", INJECTION, forms), ("r", INJECTION_RAW, (raw,))):
            for rule_id, alts in table:
                if (kind, rule_id) not in seen and any(_any(alts, t) for t in targets):
                    seen.add((kind, rule_id))
                    injection.append("injection: %s in field `%s`" % (rule_id, field))
        if field == "agent":                            # a name, not something said
            continue
        for rule_id, alts in SENSITIVE:
            if ("s", rule_id) not in seen and any(_any(alts, t) for t in forms):
                seen.add(("s", rule_id))
                sensitive.append("sensitive: %s in field `%s`" % (rule_id, field))
        for table, targets in ((DO_NOT_CAPTURE, forms), (DO_NOT_CAPTURE_RAW, (raw,))):
            for category, rule_id, alts in table:
                if (category, rule_id) not in seen and any(_any(alts, t) for t in targets):
                    seen.add((category, rule_id))
                    capture.append("do-not-capture: %s (%s) in field `%s`" % (category, rule_id, field))
    return injection + sensitive + capture


# ---------------------------------------------------------------- journal and project

def _citation_reasons(draft, data):
    try:
        ledger.agent_id(draft["agent"])
    except ledger.LedgerError:
        return ["name: the journal does not accept this agent name"]
    known = {row["n"] for row in ledger.read_journal(data, draft["agent"])}
    return ["cited-turns: the agent's journal has no row %d" % n for n in draft["cites"] if n not in known]


def _project_terms(project):
    """-> regexes for the names of the project folder and of its top entries that are not plain words."""
    real = os.path.realpath(project)
    names = {os.path.basename(real), os.path.basename(os.path.normpath(project))}
    for entry in os.listdir(real):
        stem = os.path.splitext(entry)[0]
        if not entry.startswith(".") and len(stem) >= 3 and re.search(r"[-_.0-9]", stem):
            names.add(stem)
    out = []
    for name in sorted(names):
        parts = re.findall(r"[a-z0-9]+", name.lower())
        if parts:
            out.append(r"(?<![a-z0-9])" + r"[^a-z0-9]*".join(parts) + r"(?![a-z0-9])")
    return out


def _project_reasons(draft, project):
    if not (project and os.path.isabs(project) and os.path.isdir(project)
            and os.path.dirname(os.path.realpath(project)) != os.path.realpath(project)):
        return ["project-content: no usable project folder (pass --project DIR), so a user-level lesson cannot "
                "be checked"]
    terms = _project_terms(project)
    out = []
    for field in TEXT_FIELDS:
        value = _folded(draft[field])
        if field != "agent":                            # an agent name has its own punctuation
            out += ["project-content: %s in field `%s`" % (rule_id, field)
                    for rule_id, alts in PROJECT_SHAPES if _any(alts, value)]
        if _any(terms, value.lower()):
            out.append("project-content: project-name in field `%s`" % field)
    return out


# ---------------------------------------------------------------- the gate

def check(raw, data, project=None, user_level=False):
    """-> the reasons to reject the draft in `raw`; empty means accept."""
    if len(raw) > MAX_BYTES:
        return ["size: the draft is larger than %d bytes" % MAX_BYTES]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["schema: the draft is not UTF-8"]
    secrets = set(_secrets(text))
    draft, broken = _parse(text)
    if broken is None:
        for value in _strings(draft):
            secrets.update(_secrets(value))
    reasons = ["secret: %s" % rule_id for rule_id in sorted(secrets)]
    if broken:
        return reasons + [broken]
    errors = _schema_errors(draft, _load_schema())
    if errors:                                          # the rules below need a well-formed draft
        return reasons + list(dict.fromkeys(errors))
    if draft["name"] in ("con", "prn", "aux", "nul") or re.fullmatch(r"(?:com|lpt)[0-9]", draft["name"]):
        reasons.append("name: field `name` is a reserved file name")
    reasons += _char_reasons(draft)
    reasons += _markup_reasons(draft)
    reasons += _lesson_reasons(draft)
    reasons += _phrase_reasons(draft)
    reasons += _citation_reasons(draft, data)
    if user_level or draft["level"] == "user":
        reasons += _project_reasons(draft, project)
    return list(dict.fromkeys(reasons))


# ---------------------------------------------------------------- CLI

def _parser():
    ap = argparse.ArgumentParser(
        prog="sl-gate", allow_abbrev=False,
        description="Accept or reject one lesson draft with fixed rules and no model: schema, size caps, secrets, "
                    "injection phrases, do-not-capture content, cited journal rows and, for user level, project "
                    "content. Every doubt rejects.",
        epilog="Prints `accept`, or one `reject: REASON` line per reason. Exit codes: 0 accept, 1 reject, 2 usage "
               "error or the draft could not be checked.")
    ap.add_argument("draft", metavar="DRAFT", help="a JSON file shaped by data/proposal.schema.json")
    ap.add_argument("--data", metavar="DIR", help="the data folder with the journal (default: $CLAUDE_PLUGIN_DATA)")
    ap.add_argument("--project", metavar="DIR", help="the project folder, an absolute path, for the user-level "
                                                     "check (default: $CLAUDE_PROJECT_DIR)")
    ap.add_argument("--user-level", action="store_true",
                    help="also check as a promotion to user level, whatever level the draft names")
    return ap


def _read(path):
    """-> the draft's bytes, or None when it is over the cap. A link or a special file is refused."""
    full = os.path.join(os.getcwd(), path)
    try:
        return safefs.read_bytes(os.path.dirname(full), full, limit=MAX_BYTES)
    except safefs.SafeFsError as e:
        if e.reason.startswith("file is larger"):
            return None
        raise


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        data = ledger.data_dir(args.data)
        raw = _read(args.draft)
        if raw is None:
            reasons = ["size: the draft is larger than %d bytes" % MAX_BYTES]
        else:
            project = args.project if args.project is not None else os.environ.get("CLAUDE_PROJECT_DIR")
            reasons = check(raw, data, project=project, user_level=args.user_level)
    except (GateError, ValueError, OSError) as e:
        print("reject: cannot check: %s" % ascii(str(e))[1:-1])
        return 2
    except Exception as e:  # noqa: BLE001 - anything unforeseen is a rejection, and its message may hold draft text
        print("reject: cannot check: unexpected %s" % type(e).__name__)
        return 2
    if not reasons:
        print("accept")
        return 0
    for reason in reasons:
        print("reject: %s" % reason)
    return 1


if __name__ == "__main__":
    sys.exit(main())

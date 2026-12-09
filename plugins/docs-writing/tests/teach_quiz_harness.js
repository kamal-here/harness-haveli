// Runs assets/quiz.js against a tiny fake DOM and prints "ok". Used by test_teach.py.
"use strict";
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[2], "utf8");

function node(tag) {
  return {
    tag, children: [], attrs: {}, listeners: {}, className: "", disabled: false, own: "",
    set textContent(v) { this.own = String(v); this.children = []; },
    get textContent() { return this.own + this.children.map((c) => c.textContent).join(""); },
    appendChild(c) { this.children.push(c); return c; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(k, f) { this.listeners[k] = f; },
  };
}

function all(root, tag) {
  return (root.tag === tag ? [root] : []).concat(...root.children.map((c) => all(c, tag)));
}

// What the reader sees: everything in the box except the data <script>.
function shown(box) {
  return box.children.filter((c) => c.tag !== "script").map((c) => c.textContent).join("");
}

function render(json, random) {
  const data = node("script");
  data.textContent = json;
  const box = node("div");
  box.appendChild(data);
  box.querySelector = () => data;
  const document = {
    readyState: "complete",
    createElement: node,
    querySelectorAll: () => [box],
    addEventListener() {},
  };
  const math = Object.create(Math);
  math.random = random;
  vm.runInNewContext(source, { document, Math: math });
  return box;
}

const quiz = JSON.stringify([
  { question: "<b>q</b>", answers: ["right", "w1", "w2", "<img src=x>"], correct: 0, why: "because" },
]);
const orders = new Set();
for (const r of [0, 0.3, 0.6, 0.99]) {
  const buttons = all(render(quiz, () => r), "button");
  assert.strictEqual(buttons.length, 4);
  assert.deepStrictEqual(buttons.map((b) => b.textContent).sort(), ["<img src=x>", "right", "w1", "w2"]);
  orders.add(buttons.map((b) => b.textContent).join("|"));
}
assert.ok(orders.size > 1, "answer order never changes");

for (const [pick, word] of [["right", "Correct"], ["w1", "Not quite"]]) {
  const box = render(quiz, () => 0);
  assert.ok(shown(box).includes("<b>q</b>"), "question must stay literal text");
  assert.ok(!shown(box).includes("because"), "no feedback before an answer");
  const buttons = all(box, "button");
  buttons.find((b) => b.textContent === pick).listeners.click();
  assert.ok(shown(box).includes(word), "feedback missing: " + word);
  assert.ok(shown(box).includes("because"));
  assert.ok(shown(box).includes("The answer is: right") || word === "Correct");
  assert.ok(buttons.every((b) => b.disabled));
}

for (const bad of ["not json", "{}", "[null]", '[{"question":"q","answers":["a"],"correct":0}]',
  '[{"question":"q","answers":["a","b"],"correct":2}]']) {
  const box = render(bad, () => 0);
  assert.strictEqual(all(box, "button").length, 0);
  assert.ok(shown(box).includes("quiz data"), "bad data must say so: " + bad);
}
console.log("ok");

// quiz.js: shared quiz for teaching lessons. Runs from a local file and talks to nothing.
//
// Data in the lesson page:
//   <div class="quiz"><script type="application/json">
//     [{"question": "...", "answers": ["...", "..."], "correct": 0, "why": "..."}]
//   </script></div>
// "correct" is the position in "answers" as written, counted from 0. The order shown is shuffled on every load.
// Strings from the lesson are only ever set as text, never as markup or code.
(function () {
  "use strict";

  function shuffle(list) {
    var out = list.slice();
    for (var i = out.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var held = out[i];
      out[i] = out[j];
      out[j] = held;
    }
    return out;
  }

  function add(parent, tag, className, text) {
    var node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) {
      node.textContent = text;
    }
    parent.appendChild(node);
    return node;
  }

  function usable(item) {
    return Boolean(item) && typeof item.question === "string" && Array.isArray(item.answers) &&
      item.answers.length > 1 && Number.isInteger(item.correct) &&
      item.correct >= 0 && item.correct < item.answers.length;
  }

  function ask(box, item, number) {
    var block = add(box, "div", "quiz-question");
    add(block, "p", "quiz-prompt", number + ". " + item.question);
    var choices = item.answers.map(function (text, index) {
      return { text: String(text), right: index === item.correct };
    });
    var buttons = [];
    var feedback;
    shuffle(choices).forEach(function (choice) {
      var button = add(block, "button", "quiz-answer", choice.text);
      button.setAttribute("type", "button");
      buttons.push(button);
      button.addEventListener("click", function () {
        buttons.forEach(function (other) {
          other.disabled = true;
        });
        button.className = "quiz-answer " + (choice.right ? "is-right" : "is-wrong");
        var answer = String(item.answers[item.correct]).trim();
        if (!/[.!?]["')\]]*$/.test(answer)) {
          answer += ".";
        }
        var message = choice.right ? "Correct." : "Not quite. The answer is: " + answer;
        if (typeof item.why === "string") {
          message += " " + item.why;
        }
        feedback.className = "quiz-feedback " + (choice.right ? "is-right" : "is-wrong");
        feedback.textContent = message;
      });
    });
    feedback = add(block, "p", "quiz-feedback");
    feedback.setAttribute("aria-live", "polite");
  }

  function render(box) {
    var items = null;
    try {
      items = JSON.parse(box.querySelector('script[type="application/json"]').textContent);
    } catch (error) {
      items = null;
    }
    if (!Array.isArray(items) || !items.length || !items.every(usable)) {
      add(box, "p", "quiz-feedback is-wrong", "This quiz cannot be shown: the quiz data is not valid.");
      return;
    }
    items.forEach(function (item, index) {
      ask(box, item, index + 1);
    });
  }

  function renderAll() {
    Array.prototype.forEach.call(document.querySelectorAll(".quiz"), render);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", renderAll);
  } else {
    renderAll();
  }
})();

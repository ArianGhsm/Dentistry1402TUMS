"use strict";
// The exam page keeps each question in its place and shows simple HTML in explanations as formatting.
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const source = fs.readFileSync(path.join(__dirname, "../public_html/assets/site/scripts/exam-quiz.js"), "utf8");
const extract = (name) => {
    const match = source.match(new RegExp("\\n    function " + name + "\\([\\s\\S]*?\\n    }\\n"));
    assert(match, name + " exists");
    return match[0];
};
const contentText = new Function(extract("normalizeText") + extract("contentText") + "return contentText;")();

assert.strictEqual(contentText("<strong>منبع:</strong> صفحه ۳<br>متن"), "**منبع:** صفحه ۳\nمتن");
assert.strictEqual(contentText("p<0.05 و a > b"), "p<0.05 و a > b");
assert.strictEqual(contentText("<ul><li>یک</li><li>دو</li></ul>"), "• یک\n• دو");
assert.strictEqual(contentText("**پررنگ**"), "**پررنگ**");
assert(!/\.map\(normalizeQuestion\)\.filter/.test(source), "questions are never dropped from the list");
assert(source.includes('":u-"') === false && source.includes('"u-" + exam.viewerState.viewerKey'), "drafts are named per account");
assert(/window\.addEventListener\("pagehide", flushBeforeLeaving\)/.test(source), "a closing page sends its last change");
assert(!/state\.assessment\.filter = "unanswered";/.test(source), "jumping to an unanswered question keeps the full list");
assert(source.includes("draft.answers.splice(missing, 0, null)"), "answers saved before question 125 was restored keep their question");
console.log("Exam client text checks passed.");

// Builds public_html/assets/site/scripts/exam-quiz.min.js from exam-quiz.js and writes
// its version into exam-bootstrap.js. Run after every change of exam-quiz.js:
//   npx --yes -p esbuild@0.28.2 -c 'node scripts/build_exam_quiz_min.cjs'
// `--check` only verifies that the built file belongs to the current source (used in CI).
// Why: the network in front of the server can drop a connection after about 32 KB, and the
// full runtime is larger than that even when compressed.
"use strict";
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { execFileSync } = require("child_process");

const dir = path.join(__dirname, "../public_html/assets/site/scripts");
const sourcePath = path.join(dir, "exam-quiz.js");
const minPath = path.join(dir, "exam-quiz.min.js");
const bootstrapPath = path.join(dir, "exam-bootstrap.js");
const versionPattern = /var QUIZ_RUNTIME_VERSION = "[^"]*";/;

const source = fs.readFileSync(sourcePath, "utf8").replace(/\r\n/g, "\n");
const version = crypto.createHash("sha256").update(source).digest("hex").slice(0, 16);
const header = "/* built from exam-quiz.js " + version + " */\n";

if (process.argv.includes("--check")) {
    const built = fs.existsSync(minPath) ? fs.readFileSync(minPath, "utf8") : "";
    const bootstrap = fs.readFileSync(bootstrapPath, "utf8");
    if (!built.startsWith(header) || !bootstrap.includes('var QUIZ_RUNTIME_VERSION = "' + version + '";')) {
        console.error("exam-quiz.min.js is older than exam-quiz.js: run scripts/build_exam_quiz_min.cjs");
        process.exit(1);
    }
    new Function(built);
    console.log("exam-quiz.min.js is current");
    process.exit(0);
}

const minified = execFileSync("esbuild", ["--minify", "--charset=utf8", "--target=es2018"], {
    input: source,
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024
});
fs.writeFileSync(minPath, header + minified);
fs.writeFileSync(bootstrapPath, fs.readFileSync(bootstrapPath, "utf8")
    .replace(versionPattern, 'var QUIZ_RUNTIME_VERSION = "' + version + '";'));
console.log(version, minified.length);

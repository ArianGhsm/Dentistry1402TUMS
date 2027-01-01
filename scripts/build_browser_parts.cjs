// Builds the small browser copies of the three scripts that are too large for one short
// connection, and writes their versions into the files that load them.
//   exam-quiz.js -> exam-quiz.min.js (loaded by exam-bootstrap.js)
//   account.js, chat.js -> <name>.part1.txt ... (joined by load-parts.js; plain text, as a part is not
//   runnable on its own)
// Run after every change of one of them:
//   npx --yes -p esbuild@0.28.2 -c 'node scripts/build_browser_parts.cjs'
// `--check` only verifies that the built files belong to the current sources (used in CI).
// Why: the network in front of the server can drop a connection after about 32 KB.
"use strict";
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { execFileSync } = require("child_process");

const PART_CHARS = 48000;
const site = path.join(__dirname, "../public_html");
const dir = path.join(site, "assets/site/scripts");
const read = (file) => fs.readFileSync(file, "utf8").replace(/\r\n/g, "\n");
const check = process.argv.includes("--check");
const problems = [];

function versionOf(name) {
    return crypto.createHash("sha256").update(read(path.join(dir, name + ".js"))).digest("hex").slice(0, 16);
}

function minify(name) {
    return execFileSync("esbuild", ["--minify", "--charset=utf8", "--target=es2018"], {
        input: read(path.join(dir, name + ".js")), encoding: "utf8", maxBuffer: 64 * 1024 * 1024
    });
}

// Updates the loading line in `file`, or reports it as stale with --check.
function expectLine(file, pattern, line) {
    const text = read(file);
    if (!pattern.test(text)) {
        throw new Error("loading line not found in " + file);
    }
    const next = text.replace(pattern, () => line);
    if (next !== text) {
        if (check) { problems.push(path.relative(site, file)); } else { fs.writeFileSync(file, next); }
    }
}

const quizVersion = versionOf("exam-quiz");
const quizHeader = "/* built from exam-quiz.js " + quizVersion + " */\n";
const quizPath = path.join(dir, "exam-quiz.min.js");
if (!check) { fs.writeFileSync(quizPath, quizHeader + minify("exam-quiz")); }
if (!fs.existsSync(quizPath) || !read(quizPath).startsWith(quizHeader)) { problems.push("exam-quiz.min.js"); } else { new Function(read(quizPath)); }
expectLine(path.join(dir, "exam-bootstrap.js"), /var QUIZ_RUNTIME_VERSION = "[^"]*";/,
    'var QUIZ_RUNTIME_VERSION = "' + quizVersion + '";');

for (const name of ["account", "chat"]) {
    const version = versionOf(name);
    const existing = () => fs.readdirSync(dir).filter((file) => new RegExp("^" + name + "\\.part\\d+\\.txt$").test(file))
        .sort((a, b) => parseInt(a.split(".part")[1], 10) - parseInt(b.split(".part")[1], 10));
    if (!check) {
        existing().forEach((file) => fs.unlinkSync(path.join(dir, file)));
        const code = Array.from("/* built from " + name + ".js " + version + " */\n" + minify(name));
        for (let i = 0; i * PART_CHARS < code.length; i++) {
            fs.writeFileSync(path.join(dir, name + ".part" + (i + 1) + ".txt"), code.slice(i * PART_CHARS, (i + 1) * PART_CHARS).join(""));
        }
    }
    const parts = existing();
    const joined = parts.map((file) => fs.readFileSync(path.join(dir, file), "utf8")).join("");
    if (!joined.startsWith("/* built from " + name + ".js " + version + " */\n")) { problems.push(name + ".part*.txt"); } else { new Function(joined); }
    expectLine(path.join(site, name, "index.html"), new RegExp('<script src="/assets/site/scripts/load-parts\\.js[^>]*>'),
        '<script src="/assets/site/scripts/load-parts.js?v=20270101-parts1" data-name="' + name + '" data-parts="' + parts.length + '" data-version="' + version + '">');
}

if (problems.length) {
    console.error("Older than their source, run scripts/build_browser_parts.cjs: " + problems.join(", "));
    process.exit(1);
}
console.log("Browser copies are current.");

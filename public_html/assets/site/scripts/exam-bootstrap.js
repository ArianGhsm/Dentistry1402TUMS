(function () {
    "use strict";

    var appRoot = document.querySelector("[data-exam-app]");
    var body = document.body;
    var courseSlug = body && body.dataset ? String(body.dataset.examsCourse || "").trim() : "";
    var examSlug = body && body.dataset ? String(body.dataset.examsExam || "").trim() : "";
    // Set by scripts/build_browser_parts.cjs from the content of exam-quiz.js.
    var QUIZ_RUNTIME_VERSION = "9bf0a07f74d6576f";
    var QUIZ_RUNTIME_URL = "/assets/site/scripts/exam-quiz.min.js?v=" + QUIZ_RUNTIME_VERSION;
    var QUIZ_RUNTIME_WHOLE_TIMEOUT_MS = 10000;
    var QUIZ_RUNTIME_PIECE_TIMEOUT_MS = 12000;
    var QUIZ_RUNTIME_PIECE_BYTES = 12288;
    var EXAM_ANSWER_TIMEOUT_MS = 15000;
    if (!appRoot || !courseSlug || !examSlug) {
        return;
    }

    var params = new URLSearchParams(window.location.search);
    var started = false;
    var authRechecked = false;
    var quizRuntimePromise = null;

    appRoot.addEventListener("click", function (event) {
        var target = event.target && event.target.closest
            ? event.target.closest("[data-exam-bootstrap-action]")
            : null;
        if (!target || target.dataset.examBootstrapAction !== "retry") {
            return;
        }
        started = false;
        authRechecked = false;
        loadExam();
    });

    function escapeHtml(value) {
        return String(value == null ? "" : value).replace(/[&<>"]/g, function (char) {
            switch (char) {
                case "&": return "&amp;";
                case "<": return "&lt;";
                case ">": return "&gt;";
                case "\"": return "&quot;";
                default: return char;
            }
        });
    }

    function parseJson(text, status) {
        var payload = null;
        if (text) {
            try {
                payload = JSON.parse(text);
            } catch (_error) {
                payload = null;
            }
        }
        if (!payload || typeof payload !== "object") {
            payload = { success: false, error: "پاسخ نامعتبر از سرور دریافت شد." };
        }
        payload.httpStatus = status;
        return payload;
    }

    function loginHref() {
        if (window.Dent1402Auth && typeof window.Dent1402Auth.loginUrl === "function") {
            return window.Dent1402Auth.loginUrl(window.location.pathname + window.location.search);
        }
        return "/account/";
    }

    function queryWithCohort() {
        var query = new URLSearchParams({
            action: "exam",
            course: courseSlug,
            exam: examSlug
        });
        var cohort = String(params.get("cohort") || "").trim();
        if (cohort) {
            query.set("cohort", cohort);
        }
        query.set("_t", String(Date.now()));
        return query;
    }

    function renderShell(title, copy, extraHtml) {
        appRoot.innerHTML = [
            '<div class="background-overlay" aria-hidden="true"></div>',
            '<main class="exam-main">',
            '  <section class="exam-panel exam-empty-state">',
            '    <h1>' + escapeHtml(title) + "</h1>",
            '    <p>' + escapeHtml(copy) + "</p>",
                 extraHtml || "",
            "  </section>",
            "</main>"
        ].join("");
    }

    function renderLoading() {
        renderShell("در حال بارگذاری آزمون", "دسترسی و داده‌های آزمون در حال بررسی است.");
    }

    function renderFailure(message) {
        renderShell("بارگذاری آزمون انجام نشد", message || "این آزمون فعلا در دسترس نیست.", [
            '<div class="exam-empty-state__actions">',
            '  <button class="back-btn" type="button" data-exam-bootstrap-action="retry">تلاش دوباره</button>',
            '  <a class="back-btn" href="/exams/">بازگشت به آزمون‌ها</a>',
            '</div>'
        ].join(""));
    }

    function renderLogin() {
        var guard = "";
        if (window.Dent1402Auth && typeof window.Dent1402Auth.renderLoginRequiredGuard === "function") {
            guard = window.Dent1402Auth.renderLoginRequiredGuard({
                loginHref: loginHref(),
                fallbackHref: "/exams/",
                primaryClass: "back-btn",
                secondaryClass: "back-btn"
            });
        } else {
            guard = '<a class="back-btn" href="' + escapeHtml(loginHref()) + '">ورود به حساب</a>';
        }
        renderShell("نیاز به ورود", "برای مشاهده سوال‌های این آزمون باید ابتدا وارد حساب کاربری خود شوید.", guard);
        if (window.Dent1402Auth && typeof window.Dent1402Auth.enhanceLoginGuards === "function") {
            window.Dent1402Auth.enhanceLoginGuards(appRoot);
        }
    }

    function renderPaywall(course) {
        var title = course && course.title ? "این درس نیاز به فعال‌سازی دارد" : "نیاز به پرداخت";
        var copy = course && course.paymentDescription
            ? course.paymentDescription
            : "برای مشاهده سوال‌های این درس، ابتدا باید دسترسی آن را فعال کنید.";
        var button = course && course.paymentPath
            ? '<a class="back-btn" href="' + escapeHtml(course.paymentPath) + '">ورود به صفحه پرداخت این درس</a>'
            : '<a class="back-btn" href="/exams/">بازگشت به آزمون‌ها</a>';
        renderShell(title, copy, button);
    }

    function mountExam(exam) {
        var existing = document.getElementById("exam-data");
        if (existing) {
            existing.remove();
        }

        var node = document.createElement("script");
        node.id = "exam-data";
        node.type = "application/json";
        node.textContent = JSON.stringify(exam || {});
        document.body.appendChild(node);

        loadQuizRuntime().then(function (source) {
            var script = document.createElement("script");
            script.textContent = source + "\n//# sourceURL=exam-quiz.min.js";
            document.body.appendChild(script);
        }).catch(function () {
            quizRuntimePromise = null;
            renderFailure("صفحه آزمون کامل بارگذاری نشد. اتصال اینترنت خود را بررسی کنید و دوباره تلاش کنید.");
        });
    }

    // The network in front of the server can silently drop a connection after a few
    // dozen kilobytes. The runtime is asked for once as a whole; when that stalls it is
    // fetched in small pieces, each of which fits in its own short connection.
    function loadQuizRuntime() {
        if (!quizRuntimePromise) {
            quizRuntimePromise = fetchText(QUIZ_RUNTIME_URL, {}, QUIZ_RUNTIME_WHOLE_TIMEOUT_MS)
                .catch(fetchQuizRuntimeInPieces);
            quizRuntimePromise.catch(function () {});
        }
        return quizRuntimePromise;
    }

    // The timer covers the whole body, not only the response headers.
    function fetchText(url, options, timeoutMs) {
        return fetchBuffer(url, options, timeoutMs).then(function (result) {
            return new TextDecoder("utf-8").decode(result.buffer);
        });
    }

    function fetchBuffer(url, options, timeoutMs, anyStatus) {
        var controller = typeof AbortController === "function" ? new AbortController() : null;
        var timer = 0;
        var timeout = new Promise(function (_resolve, reject) {
            timer = window.setTimeout(function () {
                reject(new Error("timeout"));
                if (controller) {
                    controller.abort();
                }
            }, timeoutMs);
        });
        var load = fetch(url, Object.assign({ credentials: "same-origin" }, options,
            controller ? { signal: controller.signal } : {})).then(function (response) {
            if (!response.ok && !anyStatus) {
                throw new Error("HTTP " + response.status);
            }
            return response.arrayBuffer().then(function (buffer) {
                return { status: response.status, range: response.headers.get("Content-Range") || "", buffer: buffer };
            });
        });
        return Promise.race([load, timeout]).finally(function () {
            window.clearTimeout(timer);
        });
    }

    function fetchPiece(index, attemptsLeft) {
        var start = index * QUIZ_RUNTIME_PIECE_BYTES;
        return fetchBuffer(QUIZ_RUNTIME_URL, {
            cache: "no-store",
            headers: { Range: "bytes=" + start + "-" + (start + QUIZ_RUNTIME_PIECE_BYTES - 1) }
        }, QUIZ_RUNTIME_PIECE_TIMEOUT_MS).catch(function (error) {
            if (attemptsLeft > 0) {
                return fetchPiece(index, attemptsLeft - 1);
            }
            throw error;
        });
    }

    function fetchQuizRuntimeInPieces() {
        return fetchPiece(0, 2).then(function (first) {
            if (first.status !== 206) {
                return [first.buffer];
            }
            var total = Number((first.range.match(/\/(\d+)$/) || [])[1]);
            if (!total) {
                throw new Error("unknown runtime size");
            }
            var pieces = [first.buffer];
            var next = 1;
            var count = Math.ceil(total / QUIZ_RUNTIME_PIECE_BYTES);
            function worker() {
                if (next >= count) {
                    return Promise.resolve();
                }
                var index = next++;
                return fetchPiece(index, 2).then(function (piece) {
                    pieces[index] = piece.buffer;
                    return worker();
                });
            }
            return Promise.all([worker(), worker(), worker()]).then(function () {
                var size = pieces.reduce(function (sum, piece) { return sum + piece.byteLength; }, 0);
                if (size !== total) {
                    throw new Error("incomplete runtime");
                }
                return pieces;
            });
        }).then(function (pieces) {
            var size = pieces.reduce(function (sum, piece) { return sum + piece.byteLength; }, 0);
            var joined = new Uint8Array(size);
            var offset = 0;
            pieces.forEach(function (piece) {
                joined.set(new Uint8Array(piece), offset);
                offset += piece.byteLength;
            });
            return new TextDecoder("utf-8").decode(joined);
        });
    }

    function fetchExamAnswer(from, attemptsLeft) {
        var query = queryWithCohort();
        query.set("pieces", "1");
        if (from) {
            query.set("from", String(from));
        }
        return fetchBuffer("/api/exams_api.php?" + query.toString(), {
            method: "GET",
            cache: "no-store",
            headers: { Accept: "application/json" }
        }, EXAM_ANSWER_TIMEOUT_MS, true).then(function (result) {
            return parseJson(new TextDecoder("utf-8").decode(result.buffer), result.status);
        }).catch(function (error) {
            if (attemptsLeft > 0) {
                return fetchExamAnswer(from, attemptsLeft - 1);
            }
            throw error;
        });
    }

    // A large exam comes in several answers; the questions are joined here.
    function fetchWholeExam() {
        return fetchExamAnswer(0, 1).then(function (payload) {
            if (!payload.success || !payload.exam) {
                return payload;
            }
            var exam = payload.exam;
            function more() {
                var next = Number(exam.questionsNext) || 0;
                if (!next) {
                    return payload;
                }
                return fetchExamAnswer(next, 2).then(function (piece) {
                    var added = piece.success && piece.exam && piece.exam.questions;
                    if (!Array.isArray(added) || !added.length || piece.exam.questionsTotal !== exam.questionsTotal) {
                        throw new Error("سؤال‌های آزمون کامل دریافت نشد. دوباره تلاش کنید.");
                    }
                    exam.questions = exam.questions.concat(added);
                    exam.questionsNext = piece.exam.questionsNext;
                    return more();
                });
            }
            return more();
        });
    }

    function loadExam() {
        if (started) {
            return;
        }
        started = true;
        renderLoading();
        fetchWholeExam().then(function (payload) {
            if (payload && payload.success && payload.exam) {
                mountExam(payload.exam);
                return;
            }
            if (payload && payload.httpStatus === 401) {
                // A single 401 can be a transient session-lock/race hiccup, not a real
                // logout. Re-verify once with the canonical session before showing login.
                var authApi = window.Dent1402Auth;
                if (!authRechecked && authApi && typeof authApi.verifySession === "function") {
                    authRechecked = true;
                    authApi.verifySession().then(function (loggedIn) {
                        if (loggedIn === false) {
                            renderLogin();
                        } else {
                            // Session is actually valid (or check was transient) — retry.
                            started = false;
                            loadExam();
                        }
                    });
                    return;
                }
                renderLogin();
                return;
            }
            if (payload && payload.httpStatus === 403 && payload.course) {
                renderPaywall(payload.course);
                return;
            }
            throw new Error((payload && payload.error) || "بارگذاری آزمون انجام نشد.");
        }).catch(function (error) {
            if (error && (error.name === "AbortError" || error.message === "timeout")) {
                renderFailure("پاسخ سرور بیش از حد طول کشید. دوباره تلاش کنید.");
                return;
            }
            if (error instanceof TypeError) {
                renderFailure("ارتباط با سرور برقرار نشد. اتصال اینترنت خود را بررسی کنید.");
                return;
            }
            renderFailure(error && error.message ? error.message : "بارگذاری آزمون انجام نشد.");
        });
    }

    function boot() {
        renderLoading();
        loadQuizRuntime();
        // The exam endpoint performs the canonical session/permission check on
        // its own. Starting it immediately avoids a full auth-request waterfall;
        // a genuine or transient 401 is still verified through Dent1402Auth.
        loadExam();
    }

    boot();
})();

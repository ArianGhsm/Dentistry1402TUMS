// Loads a large script as small files and runs it once all of them have arrived.
// The network in front of the server can silently drop a connection after a few dozen
// kilobytes, so every part fits in its own short connection and is asked for again when
// it stalls. Parts are written by scripts/build_browser_parts.cjs.
(function () {
    "use strict";

    var PART_TIMEOUT_MS = 12000;
    var ATTEMPTS = 3;
    var tag = document.currentScript;
    var name = tag.getAttribute("data-name");
    var count = Number(tag.getAttribute("data-parts"));
    var version = tag.getAttribute("data-version");

    function fetchPart(index, attemptsLeft) {
        var controller = typeof AbortController === "function" ? new AbortController() : null;
        var timer = 0;
        var timeout = new Promise(function (_resolve, reject) {
            timer = window.setTimeout(function () {
                reject(new Error("timeout"));
                if (controller) {
                    controller.abort();
                }
            }, PART_TIMEOUT_MS);
        });
        var load = fetch("/assets/site/scripts/" + name + ".part" + index + ".txt?v=" + version,
            controller ? { signal: controller.signal } : {}).then(function (response) {
            if (!response.ok) {
                throw new Error("HTTP " + response.status);
            }
            return response.text();
        });
        return Promise.race([load, timeout]).then(function (text) {
            window.clearTimeout(timer);
            return text;
        }, function (error) {
            window.clearTimeout(timer);
            if (attemptsLeft > 1) {
                return fetchPart(index, attemptsLeft - 1);
            }
            throw error;
        });
    }

    function showFailure() {
        var note = document.createElement("div");
        note.setAttribute("role", "alert");
        note.style.cssText = "position:fixed;inset:auto 12px 84px;z-index:9999;padding:14px;border-radius:12px;background:#7a1f1f;color:#fff;text-align:center";
        note.textContent = "صفحه کامل نرسید. اتصال اینترنت خود را بررسی کنید. ";
        var retry = document.createElement("button");
        retry.type = "button";
        retry.textContent = "تلاش دوباره";
        retry.addEventListener("click", function () { window.location.reload(); });
        note.appendChild(retry);
        document.body.appendChild(note);
    }

    var parts = [];
    for (var i = 1; i <= count; i++) {
        parts.push(fetchPart(i, ATTEMPTS));
    }
    Promise.all(parts).then(function (texts) {
        var script = document.createElement("script");
        script.textContent = texts.join("") + "\n//# sourceURL=" + name + ".min.js";
        document.body.appendChild(script);
    }, showFailure);
})();

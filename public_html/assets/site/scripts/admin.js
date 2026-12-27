(function () {
    "use strict";

    function $(id) {
        return document.getElementById(id);
    }

    function siteApi() {
        return window.Dent1402Site && typeof window.Dent1402Site === "object"
            ? window.Dent1402Site
            : null;
    }

    function authApi() {
        return window.Dent1402Auth && typeof window.Dent1402Auth === "object"
            ? window.Dent1402Auth
            : null;
    }

    function toFaDigits(value) {
        return String(value == null ? "" : value).replace(/\d/g, function (digit) {
            return ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"][Number(digit)] || digit;
        });
    }

    function formatNumber(value) {
        var number = Number(value || 0);
        if (!Number.isFinite(number)) {
            number = 0;
        }
        return number.toLocaleString("fa-IR");
    }

    function formatDate(value) {
        var date = new Date(String(value || ""));
        if (Number.isNaN(date.getTime())) {
            return "ثبت نشده";
        }
        try {
            return new Intl.DateTimeFormat("fa-IR", {
                year: "numeric",
                month: "2-digit",
                day: "2-digit",
                hour: "2-digit",
                minute: "2-digit"
            }).format(date);
        } catch (error) {
            return toFaDigits(String(value || ""));
        }
    }

    function parseJsonResponse(response) {
        var site = siteApi();
        if (site && typeof site.parseJsonResponse === "function") {
            return site.parseJsonResponse(response);
        }
        return response.json().catch(function () {
            return { success: false, error: "پاسخ نامعتبر از سرور دریافت شد." };
        }).then(function (payload) {
            payload.httpStatus = response.status;
            return payload;
        });
    }

    function consumeUnauthorized(payload) {
        var site = siteApi();
        if (site && typeof site.consumeUnauthorized === "function") {
            return !!site.consumeUnauthorized(payload, "برای مدیریت سایت باید با حساب مالک وارد شوید.");
        }
        var auth = authApi();
        if (auth && typeof auth.handleUnauthorizedPayload === "function") {
            return !!auth.handleUnauthorizedPayload(payload, "برای مدیریت سایت باید با حساب مالک وارد شوید.");
        }
        return !!(payload && (payload.loggedOut || payload.httpStatus === 401));
    }

    function requestDashboard() {
        return fetch("/api/admin_api.php?action=dashboard", {
            method: "GET",
            credentials: "same-origin",
            headers: { Accept: "application/json" }
        }).then(parseJsonResponse).catch(function () {
            return {
                success: false,
                error: "ارتباط با سرور برقرار نشد."
            };
        });
    }

    function requestSaveAppearance(settings) {
        var appearance = settings && typeof settings === "object" ? settings : {};
        var body = new FormData();
        body.set("bottomNavSwipeEnabled", appearance.bottomNavSwipeEnabled ? "1" : "0");
        body.set("bottomNavLabelsEnabled", appearance.bottomNavLabelsEnabled ? "1" : "0");
        body.set("bottomNavGlassEnabled", appearance.bottomNavGlassEnabled ? "1" : "0");
        body.set("visualEffectsLiteEnabled", appearance.visualEffectsLiteEnabled ? "1" : "0");
        return fetch("/api/admin_api.php?action=saveAppearance", {
            method: "POST",
            credentials: "same-origin",
            body: body,
            headers: { Accept: "application/json" }
        }).then(parseJsonResponse).catch(function () {
            return {
                success: false,
                error: "ارتباط با سرور برقرار نشد."
            };
        });
    }

    function setFeedback(text) {
        var node = $("admin-feedback");
        if (!node) {
            return;
        }
        node.textContent = text || "";
        node.hidden = !text;
    }

    function clearNode(node) {
        while (node && node.firstChild) {
            node.removeChild(node.firstChild);
        }
    }

    // A row is a link when it has an address; the value sits at the end of the row.
    function createRow(row) {
        var node = document.createElement(row.href ? "a" : "div");
        node.className = "adm-row";
        if (row.href) {
            node.href = row.href;
        }
        if (row.tone) {
            node.dataset.tone = row.tone;
        }
        var copy = document.createElement("span");
        copy.className = "adm-row__copy";
        var strong = document.createElement("strong");
        strong.textContent = row.title;
        copy.appendChild(strong);
        if (row.meta) {
            var small = document.createElement("small");
            small.textContent = row.meta;
            copy.appendChild(small);
        }
        node.appendChild(copy);
        if (row.value) {
            var value = document.createElement("span");
            value.className = "adm-row__value";
            value.textContent = row.value;
            node.appendChild(value);
        }
        return node;
    }

    function renderRows(id, rows) {
        var root = $(id);
        if (!root) {
            return;
        }
        clearNode(root);
        rows.forEach(function (row) {
            root.appendChild(createRow(row));
        });
    }

    function renderPending(pending) {
        var orders = Number((pending.payments || {}).pendingOrders || 0);
        var receipts = Number((pending.forms || {}).uploadedReceipts || 0);
        var hamiad = pending.navid || {};
        var rows = [];
        if (orders) {
            rows.push({ title: "سفارش‌های در انتظار پرداخت", value: formatNumber(orders), tone: "warn", href: "/buy/manage/" });
        }
        if (receipts) {
            rows.push({ title: "رسیدهای بررسی‌نشدهٔ فرم‌ها", value: formatNumber(receipts), tone: "warn", href: "/forms/?manage=1" });
        }
        if (hamiad.credentialsMissing || hamiad.credentialsInvalid || hamiad.requiresReconnect) {
            rows.push({ title: "اتصال همیاد برقرار نیست", meta: "برای خواندن همیاد باید دوباره وارد شوید.", value: "ورود", tone: "danger", href: "/hamiad/" });
        }
        renderRows("admin-pending-list", rows.length ? rows : [{ title: "کاری در انتظار نیست" }]);
    }

    function renderHealth(dashboard) {
        var health = dashboard.health || {};
        var storage = health.storage || {};
        var errors = health.errors || {};
        var sms = health.sms || {};
        var appVersion = dashboard.appVersion || {};
        var totals = (dashboard.activity || {}).totals || {};
        var errorsToday = Number(errors.last24h || 0);
        renderRows("admin-health-list", [
            {
                title: "ذخیره‌سازی",
                value: storage.rootWritable ? "سالم" : "قابل نوشتن نیست",
                tone: storage.rootWritable ? "" : "danger"
            },
            {
                title: "خطای سرور در ۲۴ ساعت",
                value: errors.available ? formatNumber(errorsToday) : "ثبت نشده",
                tone: errorsToday ? "warn" : ""
            },
            {
                title: "پیامک",
                meta: sms.lastHealthAt ? "آخرین بررسی: " + formatDate(sms.lastHealthAt) : "",
                value: sms.enabled ? "فعال" : "خاموش",
                tone: sms.lastHealthStatus === "error" ? "warn" : ""
            },
            {
                title: "نسخهٔ سایت",
                meta: appVersion.generatedAt ? formatDate(appVersion.generatedAt) : "",
                value: appVersion.version ? toFaDigits(appVersion.version) : "نامشخص"
            },
            { title: "کاربران", value: formatNumber(totals.totalUsers) },
            { title: "بازدید در ۳۰ روز", value: formatNumber(totals.pageViews30d) },
            { title: "ورود به حساب در ۳۰ روز", value: formatNumber(totals.logins30d) }
        ]);
        var recent = Array.isArray(errors.recent) ? errors.recent : [];
        renderRows("admin-error-list", recent.length ? recent.map(function (entry) {
            return {
                title: String(entry.message || entry.type || "خطای سرور").slice(0, 220),
                meta: [
                    formatDate(entry.at),
                    entry.status ? "کد " + toFaDigits(entry.status) : "",
                    entry.uri || "",
                    entry.file ? String(entry.file).split(/[\\/]/).pop() : ""
                ].filter(Boolean).join("، ")
            };
        }) : [{ title: "خطایی ثبت نشده است" }]);
    }

    function renderLinks(links) {
        var root = $("admin-links");
        if (!root) {
            return;
        }
        clearNode(root);
        [{ label: "امور کلاس", href: "/classops/" }].concat(Array.isArray(links) ? links : []).forEach(function (link) {
            var node = document.createElement("a");
            node.href = link.href;
            node.textContent = link.label;
            root.appendChild(node);
        });
    }

    var switches = {
        bottomNavSwipeEnabled: { id: "admin-bottom-nav-swipe", fallback: false },
        bottomNavLabelsEnabled: { id: "admin-bottom-nav-labels", fallback: true },
        bottomNavGlassEnabled: { id: "admin-bottom-nav-glass", fallback: true },
        visualEffectsLiteEnabled: { id: "admin-visual-effects-lite", fallback: false }
    };

    // The form can be saved only while it shows settings that really came from the server.
    var appearanceLoaded = false;

    function setAppearanceBusy(saving) {
        var button = $("admin-appearance-save");
        if (button) {
            button.disabled = saving || !appearanceLoaded;
            button.textContent = saving ? "در حال ذخیره…" : "ذخیرهٔ ظاهر سایت";
        }
        Object.keys(switches).forEach(function (key) {
            var input = $(switches[key].id);
            if (input) {
                input.disabled = saving || !appearanceLoaded;
            }
        });
    }

    function setAppearanceStatus(text) {
        var status = $("admin-appearance-status");
        if (status) {
            status.textContent = text || "";
        }
    }

    function readAppearanceForm() {
        var settings = {};
        Object.keys(switches).forEach(function (key) {
            var input = $(switches[key].id);
            settings[key] = !!(input && input.checked);
        });
        return settings;
    }

    function renderAppearance(settings) {
        appearanceLoaded = !!settings && typeof settings === "object" && typeof settings.bottomNavSwipeEnabled === "boolean";
        if (appearanceLoaded) {
            Object.keys(switches).forEach(function (key) {
                var input = $(switches[key].id);
                if (input) {
                    input.checked = typeof settings[key] === "boolean" ? settings[key] : switches[key].fallback;
                }
            });
        }
        setAppearanceBusy(false);
    }

    function show(id, visible) {
        var node = $(id);
        if (node) {
            node.hidden = !visible;
        }
    }

    function showGate(signedOut) {
        show("admin-content", false);
        show("admin-refresh", false);
        if (signedOut) {
            $("admin-gate-text").textContent = "برای دیدن این صفحه با حساب مالک وارد شوید.";
            $("admin-gate-primary").textContent = "ورود به حساب";
            $("admin-gate-primary").href = "/account/";
        }
        show("admin-gate", true);
    }

    function setLoading(loading) {
        var refresh = $("admin-refresh");
        if (refresh) {
            refresh.disabled = loading;
            refresh.textContent = loading ? "در حال دریافت…" : "تازه‌سازی";
        }
        show("admin-loading", loading && $("admin-content").hidden);
    }

    var loadedOnce = false;

    function loadDashboard() {
        setLoading(true);
        setFeedback("");
        return requestDashboard().then(function (payload) {
            if (consumeUnauthorized(payload)) {
                showGate(true);
                return;
            }
            if (payload && payload.httpStatus === 403) {
                showGate(false);
                return;
            }
            if (!payload || !payload.success || !payload.dashboard) {
                throw new Error((payload && payload.error) || "وضعیت سایت خوانده نشد.");
            }
            var dashboard = payload.dashboard;
            renderPending(dashboard.pending || {});
            renderHealth(dashboard);
            renderLinks(dashboard.links);
            renderAppearance((dashboard.appearance || {}).site);
            show("admin-content", true);
            show("admin-refresh", true);
            if (!loadedOnce) {
                loadedOnce = true;
                var target = window.location.hash === "#appearance" ? $("appearance") : null;
                if (target && typeof target.scrollIntoView === "function") {
                    target.scrollIntoView();
                }
            }
        }).catch(function (error) {
            show("admin-refresh", true);
            setFeedback((error && error.message ? error.message : "وضعیت سایت خوانده نشد.") + " دوباره تلاش کنید.");
        }).finally(function () {
            setLoading(false);
        });
    }

    function saveAppearance(event) {
        event.preventDefault();
        if (!appearanceLoaded) {
            return;
        }
        var settings = readAppearanceForm();
        setAppearanceBusy(true);
        setAppearanceStatus("");
        requestSaveAppearance(settings).then(function (payload) {
            if (consumeUnauthorized(payload)) {
                showGate(true);
                return;
            }
            if (!payload || !payload.success) {
                throw new Error((payload && payload.error) || "ذخیره نشد.");
            }
            renderAppearance((payload.appearance || {}).site || settings);
            setAppearanceStatus("ذخیره شد.");
            var auth = authApi();
            if (auth && typeof auth.verifySession === "function") {
                auth.verifySession({ attempts: 1 });
            }
        }).catch(function (error) {
            setAppearanceStatus((error && error.message ? error.message : "ذخیره نشد.") + " دوباره تلاش کنید.");
        }).finally(function () {
            setAppearanceBusy(false);
        });
    }

    function bind() {
        var refresh = $("admin-refresh");
        if (refresh) {
            refresh.addEventListener("click", loadDashboard);
        }
        var form = $("admin-appearance-form");
        if (form) {
            form.addEventListener("submit", saveAppearance);
        }
    }

    function boot() {
        bind();
        loadDashboard();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot, { once: true });
    } else {
        boot();
    }
})();

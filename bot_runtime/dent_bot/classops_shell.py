from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from .persian_datetime import format_jalali_datetime, parse_datetime, to_persian_digits
from .ui import Screen, button, keyboard

HAMIAD_COURSE_ACTION = "hamiad:course:{}"
_LMS_URL = "https://lms.tums.ac.ir"


CANONICAL_HOME_ROWS: tuple[tuple[tuple[str, str], ...], ...] = (
    (("🧭 مرکز همیاد", "hamiad-center"),),
    (("📚 جزوات", "notes"), ("💳 اشتراک جزوات", "term-subscription:7")),
    (("📊 نمرات", "grades"), ("🗂 امور کلاس", "class-operations")),
    (("👤 حساب من", "account"), ("🔔 اعلان‌ها", "notifications")),
    (("⚙️ تنظیمات", "ui-settings"), ("❓ راهنما", "help")),
)

STATUS_MARKERS = {
    "ready": ("🟢", "سالم"),
    "healthy": ("🟢", "سالم"),
    "active": ("🟢", "فعال"),
    "delivered": ("🟢", "تحویل‌شده"),
    "degraded": ("🟡", "نیازمند توجه"),
    "warning": ("🟡", "نیازمند توجه"),
    "planned": ("🟡", "برنامه‌ریزی‌شده"),
    "scheduled": ("🟡", "زمان‌بندی‌شده"),
    "leased": ("🟡", "در حال ارسال"),
    "retry": ("🟡", "در انتظار تلاش مجدد"),
    "pending": ("🟡", "در انتظار"),
    "failed": ("🔴", "خطا"),
    "unavailable": ("🔴", "در دسترس نیست"),
    "error": ("🔴", "خطا"),
    "unknown": ("⚪️", "بررسی‌نشده"),
    "not_checked": ("⚪️", "بررسی‌نشده"),
    "superseded": ("⚪️", "جایگزین‌شده"),
    "cancelled": ("⚪️", "لغوشده"),
    "canceled": ("⚪️", "لغوشده"),
}


def status_marker(state: object) -> tuple[str, str]:
    return STATUS_MARKERS.get(str(state or "unknown").strip().lower(), STATUS_MARKERS["unknown"])


def canonical_home_screen(*, is_owner: bool, cart_count: int = 0) -> Screen:
    # «همیاد» opens the owner's own university session, so only the owner sees it.
    rows = [
        [button(label, action=action) for label, action in row]
        for row in CANONICAL_HOME_ROWS
        if is_owner or row[0][1] != "hamiad-center"
    ]
    if cart_count > 0:
        rows.insert(len(rows) - 3, [button(f"🛒 سبد خرید ({to_persian_digits(cart_count)})", action="cart", style="primary")])
    if is_owner:
        rows.append([button("🛠 مدیریت ربات", action="admin", style="primary")])
    return Screen(
        "<b>دنت‌یار | ورودی ۱۴۰۲</b>\n\n"
        "کجا بریم؟ یکی از بخش‌های زیر را انتخاب کن.",
        keyboard(*rows),
    )


def owner_management_screen() -> Screen:
    return Screen(
        "<b>🛠 مدیریت ربات</b>\n\n"
        "یکی از بخش‌های مدیریت را انتخاب کن.",
        keyboard(
            [button("🖥 وضعیت سرویس‌ها", action="system-status"), button("🗂 مدیریت امور کلاس", action="c3:owner")],
            [button("🧭 مرکز همیاد", action="hamiad-center"), button("💳 پرداخت‌ها", action="admin-payments")],
            [button("📈 آمار فروش جزوات", action="booklet-sales", style="primary")],
            [button("📊 مدیریت نمرات", action="admin-grades"), button("✏️ درخواست‌های مشخصات", action="profile-edit-requests")],
            [button("🔗 اتصال حساب‌ها", action="identity-mappings")],
            [button("🏠 خانه", action="home")],
        ),
    )


def service_status_screen(payload: dict[str, Any] | None, *, api_failed: bool = False) -> Screen:
    services = [item for item in dict(payload or {}).get("services", []) if isinstance(item, dict)]
    if api_failed:
        services = [
            {"label": "اتصال API سایت", "state": "unavailable"},
            {"label": "امور کلاس", "state": "unknown"},
            {"label": "اعلان‌ها", "state": "unknown"},
            {"label": "تلگرام", "state": "unknown"},
            {"label": "بله", "state": "unknown"},
        ]
    lines = ["<b>🖥 وضعیت سرویس‌ها</b>", ""]
    if not services:
        services = [{"label": "وضعیت سرویس‌ها", "state": "unknown"}]
    for item in services:
        marker, label = status_marker(item.get("state"))
        name = html.escape(str(item.get("label") or "سرویس"))
        lines.append(f"{marker} <b>{name}</b> · {label}")
    lines.extend(("", "این وضعیت همین الان بررسی شد."))
    return Screen(
        "\n".join(lines),
        keyboard(
            [button("↻ تازه‌سازی", action="system-status", style="primary")],
            [button("↩️ مدیریت ربات", action="admin"), button("🏠 خانه", action="home")],
        ),
    )


def navid_center_screen(response: dict[str, Any], *, site_url: str = "https://dentistry1402tums.ir") -> Screen:
    return Screen(
        "<b>🧭 مرکز همیاد</b>\n\n"
        "📚 منابع آموزشی و درس‌های جدید از حساب همیاد دانشگاه خوانده می‌شوند.\n\n"
        "<blockquote>🔐 اتصال و مدیریت نشست فقط در سایت انجام می‌شود.</blockquote>",
        keyboard(
            [button("🔐 ورود و مشاهده درس‌ها", url=site_url.rstrip("/") + "/hamiad/", style="primary")],
            [button("🏠 خانه", action="home")],
        ),
    )


def _hamiad_title(raw: object) -> str:
    """Trim operational Moodle metadata without rewriting official course titles."""
    text = " ".join(str(raw or "").split())
    text = re.sub(r"^ارتدنسی نظری", "ارتودانتیکس نظری", text)
    text = re.sub(r"\s*-\s*ترم\s*[۰-۹0-9]+\s*-\s*کدگروه\s*[۰-۹0-9]+$", "", text)
    return html.escape(to_persian_digits(text)[:110])


def _hamiad_course_name(raw: object) -> str:
    """Only the course, without its teacher, for a button (plain text)."""
    name = html.unescape(_hamiad_title(raw)).split(" - ")[0].strip()
    return name[:40] or "درس"


def _hamiad_task_title(raw: object, limit: int = 90) -> str:
    text = " ".join(str(raw or "").split())
    while text and unicodedata.combining(text[0]):
        text = text[1:]
    return to_persian_digits(text[:limit]) or "تکلیف"


def _count(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _dicts(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [item for item in data.get(key) or [] if isinstance(item, dict)]


def _hamiad_counts(resources: int, tasks: int) -> str:
    parts = []
    if resources:
        parts.append(f"{to_persian_digits(resources)} فایل")
    if tasks:
        parts.append(f"{to_persian_digits(tasks)} تکلیف")
    return " · ".join(parts)


def _hamiad_footer(data: dict[str, Any], saved_at: float, note: str) -> str:
    """When these facts were read, and whether anything is missing."""
    lines = []
    if saved_at > 0:
        rendered = format_jalali_datetime(datetime.fromtimestamp(saved_at, timezone.utc).isoformat())
        if rendered:
            lines.append(f"🕓 آخرین بررسی همیاد: {rendered}")
    if note:
        lines.append(note)
    elif not data.get("connected"):
        lines.append("⚠️ اتصال همیاد قطع شده است. این اطلاعات ذخیره‌شده است؛ برای تازه شدنش دوباره وارد شو.")
    elif data.get("stale"):
        lines.append("⚠️ همیاد جواب نداد؛ این آخرین اطلاعات ذخیره‌شده است. اگر تکرار شد، دوباره وارد شو.")
    elif data.get("partial"):
        lines.append("⚠️ جزئیات بعضی تکلیف‌ها تازه نشد؛ اطلاعات قبلی‌شان مانده است.")
    return "\n".join(lines)


def _hamiad_login_rows(data: dict[str, Any]) -> list[list[dict]]:
    if data.get("connected") and not data.get("stale"):
        return []
    return [[button("🔐 ورود دوباره به همیاد", action="hamiad:login", style="primary")]]


def _hamiad_state(data: dict[str, Any]) -> str:
    raw = str(data.get("submissionStatus") or "")
    handed_in = re.search(r"تحویل\s*داده\s*شده|ارسال\s*شده|ثبت\s*شده|submitted", raw, re.IGNORECASE)
    if handed_in and not re.search(r"\bnot\s+submitted|\bno\s+submission|نشده|هیچ|عدم", raw, re.IGNORECASE):
        return "submitted"
    return str(data.get("submissionWindowStatus") or data.get("dueStatus") or "unknown")


def _hamiad_task_order(task: dict[str, Any]) -> tuple[int, float]:
    """Work that is still open first, by deadline; finished work after it, newest first."""
    due = parse_datetime(task.get("deadlineAt"))
    stamp = due.timestamp() if due is not None else 0.0
    if _hamiad_state(task) in {"submitted", "overdue", "closed"}:
        return 1, -stamp
    return 0, stamp or float("inf")


def hamiad_overview_screen(
    data: dict[str, Any], *, site_url: str, saved_at: float = 0.0, note: str = "",
) -> Screen:
    courses = _dicts(data, "courses")
    tasks = sorted(_dicts(data, "assignments"), key=_hamiad_task_order)
    site_button = button("🌐 همیاد در سایت", url=site_url.rstrip("/") + "/hamiad/")
    if not data.get("connected") and not courses:
        return Screen(
            "<b>🎓 همیاد | ترم ۷</b>\n\n"
            "به حساب همیاد وصل نیستم. یک بار وارد شو تا درس‌ها و تکلیف‌ها را بخوانم.",
            keyboard(
                [button("🔐 ورود به همیاد", action="hamiad:login", style="primary")],
                [button("🔄 بررسی دوباره", action="hamiad:refresh:center"), site_button],
                [button("🏠 خانه", action="home")],
            ),
        )
    parts = [
        "<b>🎓 همیاد | ترم ۷</b>",
        f"📚 <b>{to_persian_digits(len(courses))}</b> درس · "
        f"📎 <b>{to_persian_digits(_count(data.get('resources')))}</b> فایل · "
        f"⏰ <b>{to_persian_digits(len(tasks))}</b> تکلیف",
    ]
    open_tasks = [task for task in tasks if _hamiad_task_order(task)[0] == 0]
    if open_tasks:
        first = open_tasks[0]
        parts.append(
            f"📌 <b>{html.escape(_hamiad_task_title(first.get('title')))}</b>\n"
            f"<blockquote>{_hamiad_assignment_timing(first)}</blockquote>"
        )
        if len(open_tasks) > 1:
            parts.append(f"و {to_persian_digits(len(open_tasks) - 1)} تکلیف باز دیگر.")
    else:
        parts.append("تکلیف بازی نداری.")
    footer = _hamiad_footer(data, saved_at, note)
    if footer:
        parts.append(footer)
    return Screen(
        "\n\n".join(parts),
        keyboard(
            [button("📚 درس‌ها", action="hamiad:courses:0", style="primary"),
             button("⏰ تکلیف‌ها", action="hamiad:tasks:0", style="primary")],
            *_hamiad_login_rows(data),
            [button("🔄 تازه‌سازی", action="hamiad:refresh:center"), site_button],
            [button("🏠 خانه", action="home")],
        ),
    )


def hamiad_courses_screen(
    data: dict[str, Any], *, page: int = 0, saved_at: float = 0.0, note: str = "",
) -> Screen:
    courses = _dicts(data, "courses")
    filled = [c for c in courses if _count(c.get("resourceCount")) or _count(c.get("assignmentCount"))]
    empty = [c for c in courses if c not in filled]
    page_size = 8
    last_page = max(0, (len(filled) - 1) // page_size)
    page = max(0, min(page, last_page))
    parts = ["<b>📚 درس‌های همیاد | ترم ۷</b>"]
    if not courses:
        parts.append("هنوز درسی از ترم جاری در همیاد پیدا نشده است.")
    elif filled:
        parts.append("درس موردنظرت را انتخاب کن.")
    if empty and page == last_page:
        names = "\n".join("• " + html.escape(_hamiad_course_name(c.get("title"))) for c in empty)
        parts.append(f"<b>هنوز فایل یا تکلیفی ندارند:</b>\n{names}")
    footer = _hamiad_footer(data, saved_at, note)
    if footer:
        parts.append(footer)
    buttons = [
        [button(
            f"{_hamiad_course_name(c.get('title'))} · "
            + _hamiad_counts(_count(c.get("resourceCount")), _count(c.get("assignmentCount"))),
            action=HAMIAD_COURSE_ACTION.format(_count(c.get("id"))),
        )]
        for c in filled[page * page_size:(page + 1) * page_size]
    ]
    navigation = []
    if page > 0:
        navigation.append(button("◀ صفحهٔ قبل", action=f"hamiad:courses:{page - 1}"))
    if page < last_page:
        navigation.append(button("صفحهٔ بعد ▶", action=f"hamiad:courses:{page + 1}"))
    if navigation:
        buttons.append(navigation)
    buttons.append([button("⏰ تکلیف‌ها", action="hamiad:tasks:0"),
                    button("🔄 تازه‌سازی", action=f"hamiad:refresh:courses:{page}")])
    buttons.append([button("↩️ مرکز همیاد", action="hamiad-center")])
    return Screen("\n\n".join(parts), keyboard(*buttons))


def hamiad_course_screen(data: dict[str, Any]) -> Screen:
    course = dict(data.get("course") or {})
    course_id = _count(course.get("id"))
    items = _dicts(data, "items")
    resources = [x for x in items if str(x.get("kind")) != "assign"]
    tasks = [x for x in items if str(x.get("kind")) == "assign"]
    parts = [f"<b>📚 {_hamiad_title(course.get('title'))}</b>"]
    if resources:
        lines = [
            ("📂 " if item.get("kind") == "folder" else "📎 ")
            + html.escape(to_persian_digits(str(item.get("title") or "بدون عنوان"))[:125])
            for item in resources[:30]
        ]
        if len(resources) > 30:
            lines.append(f"و {to_persian_digits(len(resources) - 30)} فایل دیگر در همیاد.")
        parts.append("\n".join(lines))
    else:
        parts.append("برای این درس هنوز فایل یا صفحهٔ آموزشی ثبت نشده است.")
    buttons = [
        [button("⏰ " + _hamiad_task_title(item.get("title"), 40),
                action=f"hamiad:assignment:{course_id}:{_count(item.get('id'))}")]
        for item in tasks[:8]
    ]
    if course_id:
        buttons.append([button("🌐 باز کردن درس در همیاد", url=f"{_LMS_URL}/course/view.php?id={course_id}")])
    buttons.append([button("↩️ درس‌ها", action="hamiad:courses:0"),
                    button("🎓 مرکز همیاد", action="hamiad-center")])
    return Screen("\n\n".join(parts), keyboard(*buttons))


def _hamiad_moment(data: dict[str, Any], stem: str) -> str:
    rendered = format_jalali_datetime(data.get(stem + "At"))
    return html.escape(rendered or to_persian_digits(str(data.get(stem + "Text") or ""))[:100])


def _hamiad_assignment_timing(data: dict[str, Any]) -> str:
    states = {
        "not_open": "هنوز شروع نشده", "open": "باز است و هنوز تحویل نداده‌ای",
        "upcoming": "باز است و هنوز تحویل نداده‌ای", "closed": "مهلت تمام شده است",
        "submitted": "تحویل داده‌ای", "overdue": "مهلت تمام شده است",
    }
    opening, deadline = _hamiad_moment(data, "opens"), _hamiad_moment(data, "deadline")
    lines = []
    if opening:
        lines.append(f"📅 شروع ارسال: {opening}")
    lines.append(f"⏳ آخرین مهلت ارسال: {deadline or 'در همیاد مشخص نشده'}")
    lines.append(f"📤 وضعیت: {states.get(_hamiad_state(data), 'در همیاد مشخص نشده')}")
    return "\n".join(lines)


def hamiad_tasks_screen(
    data: dict[str, Any], *, page: int = 0, saved_at: float = 0.0, note: str = "",
) -> Screen:
    tasks = sorted(_dicts(data, "assignments"), key=_hamiad_task_order)
    page_size = 6
    last_page = max(0, (len(tasks) - 1) // page_size)
    page = max(0, min(page, last_page))
    parts = ["<b>⏰ تکلیف‌های همیاد | ترم ۷</b>"]
    if not tasks:
        parts.append("فعلاً هیچ تکلیفی در درس‌های ترم ۷ ثبت نشده است.")
    buttons = []
    for task in tasks[page * page_size:(page + 1) * page_size]:
        title = _hamiad_task_title(task.get("title"))
        parts.append(
            f"📌 <b>{html.escape(title)}</b>\n"
            f"<blockquote>📚 {_hamiad_title(task.get('courseTitle'))}\n{_hamiad_assignment_timing(task)}</blockquote>"
        )
        buttons.append([button(
            "📌 " + title[:40], action=f"hamiad:assignment:{_count(task.get('courseId'))}:{_count(task.get('id'))}",
        )])
    footer = _hamiad_footer(data, saved_at, note)
    if footer:
        parts.append(footer)
    nav = []
    if page > 0:
        nav.append(button("◀ صفحهٔ قبل", action=f"hamiad:tasks:{page - 1}"))
    if page < last_page:
        nav.append(button("صفحهٔ بعد ▶", action=f"hamiad:tasks:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.extend([
        [button("📚 درس‌ها", action="hamiad:courses:0"),
         button("🔄 تازه‌سازی", action=f"hamiad:refresh:tasks:{page}")],
        [button("↩️ مرکز همیاد", action="hamiad-center")],
    ])
    return Screen("\n\n".join(parts), keyboard(*buttons))


def hamiad_assignment_screen(data: dict[str, Any]) -> Screen:
    title = html.escape(_hamiad_task_title(data.get("title"), 120))
    description = html.escape(to_persian_digits(str(data.get("description") or ""))[:950])
    grading = html.escape(to_persian_digits(str(data.get("gradingStatus") or ""))[:140])
    details = _hamiad_assignment_timing(data)
    remaining = str(data.get("remainingText") or "")
    if _hamiad_state(data) == "submitted" and "تحویل" in remaining:
        details += "\n🕓 " + html.escape(to_persian_digits(remaining)[:120])
    if grading:
        details += f"\n📋 تصحیح: {grading}"
    parts = [f"<b>⏰ {title}</b>", f"<blockquote>{details}</blockquote>"]
    if data.get("detailStale") or data.get("stale"):
        parts.append("⚠️ همیاد جواب نداد؛ این آخرین اطلاعات ذخیره‌شده است.")
    parts.append(f"📝 {description}" if description else "در همیاد توضیحی برای این تکلیف نوشته نشده است.")
    rows = []
    if _count(data.get("id")):
        rows.append([button("🌐 باز کردن تکلیف در همیاد", url=f"{_LMS_URL}/mod/assign/view.php?id={_count(data.get('id'))}")])
    rows.append([button("↩️ تکلیف‌ها", action="hamiad:tasks:0"), button("🎓 مرکز همیاد", action="hamiad-center")])
    return Screen("\n\n".join(parts), keyboard(*rows))

from __future__ import annotations

import html
import time
from copy import deepcopy
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from . import class_operations as classops
from .classops_owner_workflows import (
    decorate_owner_detail,
    dialog_kind_supported,
    handle_dialog_message,
    owner_action_screen,
)
from .classops_shell import service_status_screen
from .final_exam_schedule import exam_schedule_parts, final_exam_schedule_screen
from .persian_datetime import PERSIAN_WEEKDAYS, format_jalali_datetime, gregorian_to_jalali, to_persian_digits
from .site_api import SiteApiError
from .hamiad_center import open_hamiad
from .hamiad_login import start_hamiad_login
from .ui import Screen, button, format_rials, keyboard, native_rich_text

if TYPE_CHECKING:
    from .app import DentBotApp

_TEHRAN = ZoneInfo("Asia/Tehran")
_MONTH_PAGE_SIZE = 7
_DAILY_PAGE_SIZE = 8
_WEEKLY_DAY_PREVIEW = 3
_MONTH_DAY_PREVIEW = 4

_FILTER_PAGE_ITEMS = 15
# The first letters of "exams" and "events" are the same.
_FILTER_BACK_TOKENS = {"exams": "e", "events": "v", "tasks": "t"}

ITEM_META: dict[str, tuple[str, str]] = {
    "exam": ("📝", "امتحان"), "event": ("📌", "رویداد"), "class_change": ("⚠️", "تغییر مهم"),
    "task": ("✅", "کار"), "deadline": ("⏰", "مهلت"), "requirement": ("📎", "الزام"),
    "practical": ("🦷", "کارآموزی"), "theory": ("📚", "جلسه آموزشی"),
    "critical_notice": ("⚠️", "اطلاعیه مهم"), "announcement": ("🔔", "اطلاعیه"),
    "service_reminder": ("🔔", "یادآوری"),
}
FILTER_TYPES = {"exams": {"exam"}, "events": {"event", "class_change", "announcement", "critical_notice"}, "tasks": {"task", "deadline", "requirement"}}
FILTER_TITLES = {"exams": "📝 امتحان‌ها", "events": "📌 رویدادها و تغییرات", "tasks": "✅ کارها و مهلت‌ها"}

STATUS_META = {
    "completed": ("✅", "انجام‌شده"), "cancelled": ("❌", "لغوشده"), "canceled": ("❌", "لغوشده"),
    "scheduled": ("🟡", "زمان‌بندی‌شده"), "active": ("🟢", "فعال"), "pending": ("🟡", "در انتظار"),
    "submitted": ("🟢", "ارسال‌شده"), "failed": ("🔴", "ناموفق"), "retry": ("🟡", "تلاش مجدد"),
    "leased": ("🟡", "در حال ارسال"), "delivered": ("🟢", "تحویل‌شده"), "superseded": ("⚪️", "جایگزین‌شده"),
    "unknown": ("⚪️", "نامشخص"), "planned": ("🟡", "برنامه‌ریزی‌شده"),
}


def _plain(value: object, limit: int = 180) -> str:
    raw = " ".join(str(value or "").replace("\x00", "").split())
    if len(raw) > limit:
        raw = raw[: max(1, limit - 1)].rstrip() + "…"
    return to_persian_digits(raw)


def _esc(value: object, limit: int = 180) -> str:
    return html.escape(_plain(value, limit))


def _meta(item: dict[str, Any]) -> tuple[str, str]:
    return ITEM_META.get(str(item.get("type") or ""), ("•", "مورد کلاس"))


def _restorative_pm_group_text(payload: dict[str, Any]) -> str:
    assignment = dict(payload.get("assignment") or {})
    group = assignment.get("restorativePmSubgroup")
    if type(group) is not int or group not in (1, 2, 3, 4):
        return ""
    weekday = str(assignment.get("restorativePmWeekdayLabel") or "").strip()
    return f"گروه {to_persian_digits(group)}" + (f" · {weekday}" if weekday else "")


def _account_academic_context_block(payload: dict[str, Any] | None) -> str:
    context = dict(payload or {})
    if not context or not context.get("eligible"):
        return "<b>🎓 وضعیت تحصیلی</b>\n<blockquote>اطلاعات امور کلاس برای این حساب فعلاً در دسترس نیست.</blockquote>"
    term = dict(context.get("academicTerm") or {})
    schedule = dict(context.get("scheduleContext") or {})
    groups = dict(context.get("groups") or {})
    morning = dict(groups.get("morning") or {})
    afternoon = dict(groups.get("afternoon") or {})
    lines = ["<b>🎓 وضعیت تحصیلی</b>"]
    term_label = str(term.get("termLabel") or "").strip()
    lines.append(f"<code>ترم</code>  <b>{html.escape(term_label or '—')}</b>")
    rotation = str(schedule.get("rotationLabel") or "").strip()
    if not rotation and term.get("state") == "active" and not schedule.get("inSchedule"):
        rotation = "هنوز شروع نشده"
    lines.append(f"<code>روتیشن</code>  <b>{html.escape(rotation or '—')}</b>")
    for label, group in (("صبح", morning), ("عصر", afternoon)):
        number = group.get("group")
        number_text = f"گروه {to_persian_digits(number)}" if isinstance(number, int) else "—"
        leader = str(group.get("leaderName") or "").strip()
        suffix = f" · سرگروه: {html.escape(leader)}" if leader else ""
        lines.append(f"<code>{label}</code>  <b>{html.escape(number_text)}</b>{suffix}")
    restorative_group = _restorative_pm_group_text(context)
    if restorative_group:
        lines.append(f"<code>ترمیمی عصر</code>  <b>{html.escape(restorative_group)}</b>")
    practical = [str(item.get("title") or "").strip() for item in schedule.get("currentPractical", []) if isinstance(item, dict)]
    if practical:
        lines.append("<code>بخش فعلی</code>  <b>" + html.escape("، ".join(value for value in practical if value)) + "</b>")
    if notice := _closure_notice(schedule):
        lines.append(notice)
    period = dict(schedule.get("rotationPeriod") or {})
    if period.get("from") and period.get("through"):
        lines.append(f"<code>بازه</code>  {html.escape(to_persian_digits(period['from']))} تا {html.escape(to_persian_digits(period['through']))}")
    next_item = dict(schedule.get("nextPractical") or {})
    next_events = [str(item.get("title") or "").strip() for item in next_item.get("events", []) if isinstance(item, dict)]
    if next_item.get("date") and next_events:
        lines.append(f"<code>بعدی</code>  {html.escape(to_persian_digits(next_item['date']))} · {html.escape('، '.join(next_events))}")
    return "\n".join(lines)


def account_screen_with_academic_context(
    base: Screen, linked_user: dict[str, Any] | None, academic_context: dict[str, Any] | None
) -> Screen:
    if str(dict(linked_user or {}).get("cohortKey") or "") != "dentistry-1402":
        return base
    block = _account_academic_context_block(academic_context)
    text = str(base.text)
    marker = "\n\n<b>🆔 کد DIS</b>"
    if marker in text:
        text = text.replace(marker, "\n\n" + block + marker, 1)
    else:
        text += "\n\n" + block
    rows = deepcopy(dict(base.keyboard or {}).get("inline_keyboard", []))
    academic_row = [button("👥 گروه‌بندی من", action="c3:g"), button("🗂 امور کلاس", action="class-operations")]
    insert_at = 1 if rows else 0
    rows.insert(insert_at, academic_row)
    return Screen(text, {"inline_keyboard": rows})


def _destination_label(value: object) -> str:
    raw = str(value or "").strip().lower()
    labels = {
        "private.telegram": "پیام خصوصی", "private.bale": "پیام خصوصی",
        "private_users": "پیام خصوصی", "group.telegram": "گروه کلاس",
        "group.bale": "گروه کلاس", "class_group": "گروه کلاس",
        "channel.telegram": "کانال اطلاع‌رسانی", "channel.bale": "کانال اطلاع‌رسانی",
        "information_channel": "کانال اطلاع‌رسانی",
    }
    return labels.get(raw, "مسیر نامشخص")


def _status(item: dict[str, Any]) -> tuple[str, str]:
    if bool(item.get("overdue")):
        return "⏰", "از موعد گذشته"
    return STATUS_META.get(str(item.get("status") or "unknown"), STATUS_META["unknown"])


def _date_parts(local_date: object) -> tuple[date | None, str, str]:
    try:
        parsed = date.fromisoformat(str(local_date or ""))
    except ValueError:
        return None, "تاریخ نامشخص", ""
    jy, jm, jd = gregorian_to_jalali(parsed)
    return parsed, PERSIAN_WEEKDAYS[parsed.weekday()], to_persian_digits(f"{jy}/{jm:02d}/{jd:02d}")


def _relative_day(parsed: date | None) -> str:
    if parsed is None:
        return ""
    delta = (parsed - datetime.now(_TEHRAN).date()).days
    if delta == 0:
        return "امروز"
    if delta == 1:
        return "فردا"
    if delta < 0:
        return "گذشته"
    return ""


def _clock(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_TEHRAN)
    return to_persian_digits(parsed.astimezone(_TEHRAN).strftime("%H:%M"))


def _item_sort_key(item: dict[str, Any]) -> tuple[str, int, str]:
    values = [str(item.get(key) or "").strip() for key in ("startsAt", "dueAt", "endsAt")]
    effective = next((value for value in values if value), "9999-12-31T23:59:59+00:00")
    raw_session = item.get("sessionNumber")
    session_number = raw_session if isinstance(raw_session, int) and raw_session > 0 else 1_000_000
    return effective, session_number, _plain(item.get("title"), 160)


def _row_time(item: dict[str, Any]) -> str:
    start = _clock(item.get("startsAt"))
    end = _clock(item.get("endsAt"))
    due = _clock(item.get("dueAt"))
    if due:
        return due
    if start and end:
        return f"{start}–{end}"
    if start:
        return start
    label = _plain(item.get("timeLabel"), 20)
    return label or "—"


def _closure_notice(context: dict[str, Any]) -> str:
    reason = _plain(context.get("practicalClosureReason"), 180)
    return f"<blockquote>ℹ️ {html.escape(reason)}</blockquote>" if reason else ""


def _day_title(day: dict[str, Any]) -> tuple[str, str]:
    parsed, weekday, jalali = _date_parts(day.get("localDate"))
    relative = _relative_day(parsed)
    title = f"{weekday} {jalali}".strip()
    return title, relative


def _item_button(item: dict[str, Any], back: str) -> dict[str, Any] | None:
    ref = str(item.get("ref") or "")
    if not ref.startswith("cop_"):
        return None
    label = _plain(item.get("title") or _meta(item)[1], 30)
    return button(label, action=f"c3:i:{ref}:{back}")


def _instructor(item: dict[str, Any]) -> str:
    return _plain(item.get("instructor"), 80)


def _resident(item: dict[str, Any]) -> str:
    return _plain(item.get("resident"), 80)


def _session_mode_label(item: dict[str, Any]) -> str:
    mode = str(item.get("sessionMode") or "").strip()
    if mode in {"", "in_person"}:
        return ""
    return _plain(item.get("sessionModeLabel") or "مجازی", 60)


def _display_title(item: dict[str, Any], limit: int) -> str:
    title = _plain(item.get("title") or _meta(item)[1], 240)
    mode_label = _session_mode_label(item)
    suffix = f" · {mode_label}" if mode_label else ""
    if suffix and title.endswith(suffix):
        title = title[: -len(suffix)].rstrip()
    return html.escape(_plain(title, limit))


def _presentation(item: dict[str, Any]) -> dict[str, str] | None:
    raw = item.get("presentation")
    if not isinstance(raw, dict):
        return None
    topic = _plain(raw.get("topic"), 180)
    if not topic:
        return None
    partner_label = _plain(raw.get("partnerLabel"), 160)
    if not partner_label:
        partners = raw.get("partners")
        if isinstance(partners, list):
            partner_names = [_plain(name, 80) for name in partners if _plain(name, 80)]
            partner_label = "، ".join(partner_names)
    return {
        "label": _plain(raw.get("label"), 40) or "شما ارائه دارید",
        "topic": topic,
        "partnerLabel": partner_label or "انفرادی",
    }


def _presentation_html(item: dict[str, Any]) -> str:
    presentation = _presentation(item)
    if presentation is None:
        return ""
    partner = presentation["partnerLabel"]
    partner_text = "ارائه انفرادی" if partner == "انفرادی" else f"همراه با: {partner}"
    return (
        f"<br/><b>🎤 {html.escape(presentation['label'])}</b>"
        f"<br/>موضوع: {html.escape(presentation['topic'])}"
        f"<br/>{html.escape(partner_text)}"
    )


def _rich_day_table(day: dict[str, Any], *, limit: int | None = None) -> str:
    items = [item for item in day.get("items", []) if isinstance(item, dict)]
    visible = items if limit is None else items[: max(0, limit)]
    if not visible:
        return "<blockquote>برای این روز موردی ثبت نشده است.</blockquote>"
    parts = ["<table bordered striped compact><tr><th>زمان</th><th>مورد</th><th>استاد</th></tr>"]
    for item in visible:
        icon, label = _meta(item)
        marker, state = _status(item)
        instructor = _instructor(item)
        resident = _resident(item)
        staff_lines = []
        if instructor:
            staff_lines.append(html.escape(instructor))
        if resident:
            staff_lines.append(f"🩺 رزیدنت: {html.escape(resident)}")
        staff_html = "<br/>".join(staff_lines)
        status_key = str(item.get("status") or "unknown")
        status_suffix = f" · {marker} {html.escape(state)}" if status_key not in {"active", "unknown"} else ""
        presentation_html = _presentation_html(item)
        mode_label = _session_mode_label(item)
        mode_html = f" · <b>{html.escape(mode_label)}</b>" if mode_label else ""
        parts.append(
            f"<tr><td><code>{_esc(_row_time(item), 30)}</code></td>"
            f"<td>{icon} <b>{_display_title(item, 120)}</b><br/>{_esc(label, 40)}{mode_html}{status_suffix}{presentation_html}</td>"
            f"<td>{staff_html}</td></tr>"
        )
    parts.append("</table>")
    omitted = len(items) - len(visible)
    if omitted > 0:
        parts.append(f"<footer>{to_persian_digits(omitted)} مورد دیگر در برنامهٔ همان روز هست.</footer>")
    return "".join(parts)


def classops_home_screen(items: list[dict[str, Any]], academic: dict[str, Any] | None) -> Screen:
    active = [item for item in items if str(item.get("status") or "") not in {"completed", "cancelled", "canceled", "archived"}]
    exams = sum(1 for item in active if str(item.get("type") or "") == "exam")
    tasks = sum(1 for item in active if str(item.get("type") or "") in FILTER_TYPES["tasks"])
    summary = f"موارد باز: <b>{to_persian_digits(len(active))}</b> · امتحان: <b>{to_persian_digits(exams)}</b> · کار/مهلت: <b>{to_persian_digits(tasks)}</b>"
    if isinstance(academic, dict) and academic.get("eligible"):
        term = dict(academic.get("academicTerm") or {})
        schedule = dict(academic.get("scheduleContext") or {})
        groups = dict(academic.get("groups") or {})
        morning = dict(groups.get("morning") or {})
        afternoon = dict(groups.get("afternoon") or {})
        context_bits = [str(term.get("termLabel") or "").strip(), str(schedule.get("rotationLabel") or "").strip()]
        if isinstance(morning.get("group"), int): context_bits.append(f"صبح {to_persian_digits(morning['group'])}")
        if isinstance(afternoon.get("group"), int): context_bits.append(f"عصر {to_persian_digits(afternoon['group'])}")
        context = " · ".join(bit for bit in context_bits if bit)
        if context: summary += f"\n{html.escape(context)}"
    return Screen(
        "<b><u>🗂 امور کلاس</u></b>\n\n" + summary,
        keyboard(
            [button("📅 امروز", action="c3:d:today", style="primary"), button("🗓 هفته من", action="c3:w:0")],
            [button("📆 ماه پیش رو", action="c3:m:0")],
            *([[button("📝 برنامه امتحانات", action="c3:final-exams")]] if isinstance(academic, dict) and academic.get("eligible") else []),
            [button("📝 امتحان‌ها", action="c3:l:exams"), button("📌 رویدادها", action="c3:l:events")],
            [button("✅ کارها و مهلت‌ها", action="c3:l:tasks")],
            [button("👥 گروه‌بندی من", action="c3:g"), button("🔔 اعلان‌های کلاس", action="c3:n")],
            [button("🏠 خانه", action="home")],
        ),
    )


def daily_screen(day: dict[str, Any], *, owner: bool = False, page: int = 0) -> Screen:
    items = sorted((item for item in day.get("items", []) if isinstance(item, dict)), key=_item_sort_key)
    max_page = max(0, (len(items) - 1) // _DAILY_PAGE_SIZE)
    page = max(0, min(page, max_page))
    visible = items[page * _DAILY_PAGE_SIZE:(page + 1) * _DAILY_PAGE_SIZE]
    title, relative = _day_title(day)
    heading = f"📅 {title}" + (f" · {relative}" if relative else "")
    if max_page:
        heading += f" · صفحه {to_persian_digits(page + 1)} از {to_persian_digits(max_page + 1)}"
    fallback = [f"<b><u>{html.escape(heading)}</u></b>", ""]
    rows: list[list[dict[str, Any]]] = []
    local_date = str(day.get("localDate") or "")
    back_date = local_date.replace("-", "")
    for item in visible:
        icon, label = _meta(item)
        marker, state = _status(item)
        status_key = str(item.get("status") or "unknown")
        status_suffix = f" · {marker} {html.escape(state)}" if status_key not in {"active", "unknown"} else ""
        fallback.append(f"<code>{html.escape(_row_time(item))}</code>  {icon} <b>{_display_title(item, 120)}</b>{status_suffix}")
        meta = [label]
        mode_label = _session_mode_label(item)
        if mode_label: meta.append(mode_label)
        instructor = _instructor(item)
        if instructor: meta.append("👤 " + instructor)
        resident = _resident(item)
        if resident: meta.append("🩺 رزیدنت: " + resident)
        if item.get("location"): meta.append("📍 " + _plain(item.get("location"), 70))
        fallback.append("   " + html.escape(" · ".join(meta)))
        presentation = _presentation(item)
        if presentation is not None:
            partner = presentation["partnerLabel"]
            partner_text = "ارائه انفرادی" if partner == "انفرادی" else f"همراه با: {partner}"
            fallback.append(
                "   🎤 <b>"
                + html.escape(presentation["label"])
                + "</b> · "
                + html.escape(presentation["topic"])
                + " · "
                + html.escape(partner_text)
            )
        prefix = "od" if owner else "d"
        item_button = _item_button(item, f"{prefix}{back_date}p{page}")
        if item_button is not None: rows.append([item_button])
    if not items:
        fallback.append("برای این روز موردی ثبت نشده است.")
    rich_day = dict(day); rich_day["items"] = visible
    notice = _closure_notice(day)
    if notice: fallback.insert(1, notice)
    rich = [f"<h2>{html.escape(heading)}</h2>", notice, _rich_day_table(rich_day)]
    upcoming = day.get("upcomingFinalExams")
    if isinstance(upcoming, list) and upcoming:
        exam_fallback, exam_rich = exam_schedule_parts(upcoming, "📝 امتحان‌های پیش رو",
                                                       subtitle="تا ۱۰ روز آینده")
        fallback.extend(("", *exam_fallback))
        rich.extend(exam_rich)

    if max_page:
        nav = []
        prefix = "c3:o:d" if owner else "c3:d"
        if page > 0: nav.append(button("‹ موارد قبلی", action=f"{prefix}:{local_date}:{page - 1}"))
        if page < max_page: nav.append(button("موارد بعدی ›", action=f"{prefix}:{local_date}:{page + 1}"))
        if nav: rows.append(nav)
    if owner:
        rows.append([button("↩️ مدیریت امور کلاس", action="c3:owner"), button("🏠 خانه", action="home")])
    else:
        parsed, _, _ = _date_parts(local_date)
        if parsed:
            rows.append([
                button("‹ روز قبل", action=f"c3:d:{(parsed - timedelta(days=1)).isoformat()}:0"),
                button("روز بعد ›", action=f"c3:d:{(parsed + timedelta(days=1)).isoformat()}:0"),
            ])
        rows.append([button("↩️ امور کلاس", action="class-operations"), button("🏠 خانه", action="home")])
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard(*rows))


def weekly_screen(days: list[dict[str, Any]], week_offset: int, *, owner: bool = False) -> Screen:
    title = "🗓 این هفته" if week_offset == 0 else ("🗓 هفته بعد" if week_offset == 1 else "🗓 برنامه هفتگی")
    fallback = [f"<b><u>{title}</u></b>"]
    rich = [f"<h2>{title}</h2>"]
    rows: list[list[dict[str, Any]]] = []
    for day in sorted(days, key=lambda value: str(value.get("localDate") or "")):
        day_title, relative = _day_title(day)
        items = sorted((item for item in day.get("items", []) if isinstance(item, dict)), key=_item_sort_key)
        fallback.extend(("", f"<b>{html.escape(day_title)}</b>" + (f" · {relative}" if relative else "")))
        notice = _closure_notice(day)
        if notice:
            fallback.append(notice)
        if not items:
            fallback.append("<code>—</code>  بدون مورد")
            rich.append(f"<p><b>{html.escape(day_title)}</b> · بدون مورد</p>" + notice)
            continue
        rich.append(f"<h3>{html.escape(day_title)} · {to_persian_digits(len(items))} مورد</h3>" + notice)
        rich.append(_rich_day_table(day, limit=_WEEKLY_DAY_PREVIEW))
        for item in items[:_WEEKLY_DAY_PREVIEW]:
            icon, label = _meta(item)
            instructor = _instructor(item)
            resident = _resident(item)
            suffix = f" · 👤 {html.escape(instructor)}" if instructor else ""
            if resident:
                suffix += f" · 🩺 رزیدنت: {html.escape(resident)}"
            mode_label = _session_mode_label(item)
            if mode_label:
                suffix += f" · {html.escape(mode_label)}"
            if _presentation(item) is not None:
                suffix += " · 🎤 ارائه داری"
            fallback.append(f"<code>{html.escape(_row_time(item))}</code>  {icon} <b>{_display_title(item, 90)}</b>{suffix}")
        if len(items) > _WEEKLY_DAY_PREVIEW:
            fallback.append(f"+{to_persian_digits(len(items) - _WEEKLY_DAY_PREVIEW)} مورد دیگر؛ دکمهٔ همان روز را بزن")
        local = str(day.get("localDate") or "")
        drill_action = f"c3:o:d:{local}" if owner else f"c3:d:{local}"
        rows.append([button(f"{day_title} · {to_persian_digits(len(items))} مورد", action=drill_action)])
    prefix = "c3:o:w" if owner else "c3:w"
    nav = []
    if week_offset > 0: nav.append(button("‹ هفته قبل", action=f"{prefix}:{week_offset - 1}"))
    if week_offset < 8: nav.append(button("هفته بعد ›", action=f"{prefix}:{week_offset + 1}"))
    if nav: rows.append(nav)
    rows.append([button("↩️ مدیریت امور کلاس" if owner else "↩️ امور کلاس", action="c3:owner" if owner else "class-operations"), button("🏠 خانه", action="home")])
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard(*rows))


def month_screen(days: list[dict[str, Any]], page: int, *, owner: bool = False) -> Screen:
    ordered_days = sorted(days, key=lambda value: str(value.get("localDate") or ""))
    max_page = max(0, (len(ordered_days) - 1) // _MONTH_PAGE_SIZE)
    page = max(0, min(page, max_page))
    visible = ordered_days[page * _MONTH_PAGE_SIZE:(page + 1) * _MONTH_PAGE_SIZE]
    fallback = ["<b><u>📆 ماه پیش رو</u></b>", ""]
    rich = ["<h2>📆 ماه پیش رو</h2>"]
    rows: list[list[dict[str, Any]]] = []
    for day in visible:
        day_title, relative = _day_title(day)
        parsed, _, _ = _date_parts(day.get("localDate"))
        delta = (parsed - datetime.now(_TEHRAN).date()).days if parsed else 99
        items = sorted((item for item in day.get("items", []) if isinstance(item, dict)), key=_item_sort_key)
        accent = "🔵" if delta == 0 else ("📅" if 0 < delta <= 7 else ("📆" if 7 < delta <= 14 else "▫️"))
        fallback.append(f"{accent} <b>{html.escape(day_title)}</b> · {to_persian_digits(len(items))} مورد")
        notice = _closure_notice(day)
        if notice:
            fallback.append(notice)
        if items:
            for item in items[:4]:
                icon, label = _meta(item)
                instructor = _instructor(item)
                resident = _resident(item)
                suffix = f" · 👤 {html.escape(instructor)}" if instructor else ""
                if resident:
                    suffix += f" · 🩺 رزیدنت: {html.escape(resident)}"
                mode_label = _session_mode_label(item)
                if mode_label:
                    suffix += f" · {html.escape(mode_label)}"
                if _presentation(item) is not None:
                    suffix += " · 🎤 ارائه داری"
                fallback.append(f"   <code>{html.escape(_row_time(item))}</code> {icon} {_display_title(item, 76)}{suffix}")
            if len(items) > 4: fallback.append(f"   +{to_persian_digits(len(items) - 4)} مورد دیگر")
            rich.append(f"<h3>{html.escape(day_title)} · {to_persian_digits(len(items))} مورد</h3>" + notice)
            rich.append(_rich_day_table(day, limit=_MONTH_DAY_PREVIEW))
            local = str(day.get("localDate") or "")
            drill_action = f"c3:o:d:{local}" if owner else f"c3:d:{local}"
            rows.append([button(f"{day_title} · {to_persian_digits(len(items))} مورد", action=drill_action)])
        else:
            fallback.append("   <code>—</code> بدون مورد")
            if notice: rich.append(f"<p><b>{html.escape(day_title)}</b></p>" + notice)
    prefix = "c3:o:m" if owner else "c3:m"
    nav = []
    if page > 0: nav.append(button("‹ قبلی", action=f"{prefix}:{page - 1}"))
    if page < max_page: nav.append(button("بعدی ›", action=f"{prefix}:{page + 1}"))
    if nav: rows.append(nav)
    rows.append([button("↩️ مدیریت امور کلاس" if owner else "↩️ امور کلاس", action="c3:owner" if owner else "class-operations"), button("🏠 خانه", action="home")])
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard(*rows))


def _item_day_and_time(item: dict[str, Any]) -> tuple[str, str]:
    """(sortable moment, what to show) for timed and all-day items alike."""
    timing = dict(item.get("timing") or {})
    for key in ("dueAt", "startsAt", "endsAt"):
        raw = str(timing.get(key) or item.get(key) or "").strip()
        shown = format_jalali_datetime(raw) if raw else ""
        if shown:
            return raw, shown
    for key in ("localDate", "date", "startDate", "dueDate"):
        raw = str(timing.get(key) or item.get(key) or "").strip()[:10]
        parsed, weekday, jalali = _date_parts(raw)
        if parsed is not None:
            return raw, f"{weekday} {jalali}"
    return "", ""


def filtered_screen(items: list[dict[str, Any]], mode: str, *, owner: bool = False) -> Screen:
    allowed = FILTER_TYPES.get(mode, set())
    today = datetime.now(_TEHRAN).date().isoformat()
    upcoming: list[tuple[str, str, dict[str, Any]]] = []
    past: list[tuple[str, str, dict[str, Any]]] = []
    for item in items:
        if str(item.get("type") or "") not in allowed:
            continue
        if not owner and str(item.get("status") or "") in {"cancelled", "canceled", "archived"}:
            continue
        moment, when = _item_day_and_time(item)
        (past if moment and moment[:10] < today else upcoming).append((moment or "9999", when, dict(item)))
    # What is still ahead comes first; the latest past items only fill the page.
    upcoming.sort(key=lambda entry: entry[0])
    past.sort(key=lambda entry: entry[0], reverse=True)
    shown = (upcoming + past)[:_FILTER_PAGE_ITEMS]
    hidden = len(upcoming) + len(past) - len(shown)
    title = FILTER_TITLES.get(mode, "🗂 موارد")
    fallback = [f"<b><u>{title}</u></b>", ""]
    rich = [f"<h2>{title}</h2>"]
    rows: list[list[dict[str, Any]]] = []
    if shown:
        rich.append("<table bordered striped compact><tr><th>مورد</th><th>زمان</th><th>وضعیت</th></tr>")
        for moment, when, item in shown:
            icon, label = _meta(item)
            marker, state = _status(item)
            if moment[:10] < today and str(item.get("status") or "") in {"", "active", "scheduled", "planned", "unknown"}:
                marker, state = "⚪️", "گذشته"
            when = when or "زمان اعلام نشده"
            fallback.append(f"{icon} <b>{_esc(item.get('title') or label, 110)}</b>\n   <code>{html.escape(_plain(when, 80))}</code> · {marker} {html.escape(state)}")
            rich.append(f"<tr><td>{icon} <b>{_esc(item.get('title') or label, 100)}</b></td><td>{_esc(when, 80)}</td><td>{marker} {_esc(state, 60)}</td></tr>")
            ref = str(item.get("id") or item.get("ref") or "")
            if ref.startswith("cop_"):
                token = _FILTER_BACK_TOKENS[mode]
                rows.append([button(_plain(item.get("title") or label, 30), action=f"c3:i:{ref}:{'o' + token if owner else token}")])
        rich.append("</table>")
        if hidden > 0:
            note = f"{to_persian_digits(hidden)} مورد قدیمی‌تر یا دورتر در «ماه پیش رو» و سایت هست."
            fallback.extend(("", note))
            rich.append(f"<footer>{note}</footer>")
    else:
        fallback.append("فعلاً چیزی در این بخش نیست.")
        rich.append("<blockquote>فعلاً چیزی در این بخش نیست.</blockquote>")
    rows.append([button("↩️ مدیریت امور کلاس" if owner else "↩️ امور کلاس", action="c3:owner" if owner else "class-operations"), button("🏠 خانه", action="home")])
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard(*rows))


def subscription_price_text(monthly_price_rials: int) -> str:
    if monthly_price_rials <= 0:
        return "ماهانه، با پرداخت"
    return f"{format_rials(monthly_price_rials)} در ماه"


def grouping_screen(payload: dict[str, Any], *, monthly_price_rials: int = 0) -> Screen:
    if not payload.get("eligible"):
        return Screen(
            "<b><u>👥 گروه‌بندی من</u></b>\n\nگروهی برای این حساب ثبت نشده است.",
            keyboard([button("↩️ امور کلاس", action="class-operations"), button("🏠 خانه", action="home")]),
        )
    groups = dict(payload.get("groups") or {})
    booklet = dict(payload.get("bookletSystem") or {})
    schedule = dict(payload.get("scheduleContext") or {})
    term = dict(payload.get("academicTerm") or {})
    fallback = ["<b><u>👥 گروه‌بندی من</u></b>", ""]
    rich = ["<h2>👥 گروه‌بندی من</h2>", "<table bordered striped compact>"]
    facts = [("ترم", term.get("termLabel") or "—"), ("روتیشن", schedule.get("rotationLabel") or "—")]
    for key, label in (("morning", "صبح"), ("afternoon", "عصر")):
        group = dict(groups.get(key) or {})
        number = group.get("group")
        value = f"گروه {to_persian_digits(number)}" if isinstance(number, int) else "بدون گروه"
        leader = str(group.get("leaderName") or "").strip()
        if leader:
            value += f" · سرگروه: {leader}"
        facts.append((label, value))
    booklet_group = booklet.get("group")
    booklet_value = (
        f"گروه {to_persian_digits(booklet_group)} · {str(booklet.get('statusLabel') or 'عضو')}"
        if isinstance(booklet_group, int)
        else "عضو گروه نیست"
    )
    facts.append(("جزوه‌نویسی", booklet_value))
    restorative_group = _restorative_pm_group_text(payload)
    if restorative_group:
        facts.append(("ترمیمی عملی عصر", restorative_group))
    for label, value in facts:
        fallback.append(f"<code>{html.escape(label)}</code>  <b>{_esc(value, 180)}</b>")
        rich.append(f"<tr><th>{html.escape(label)}</th><td><b>{_esc(value, 180)}</b></td></tr>")
    rich.append("</table>")

    for key, label in (("morning", "اعضای گروه صبح"), ("afternoon", "اعضای گروه عصر")):
        members = [_plain(name, 80) for name in dict(groups.get(key) or {}).get("members", []) if str(name).strip()]
        fallback.extend(("", f"<b>{label}</b>", "، ".join(html.escape(name) for name in members) if members else "عضوی ثبت نشده است."))
        rich.append(f"<details><summary>{label}</summary><p>{html.escape('، '.join(members) if members else 'عضوی ثبت نشده است.')}</p></details>")

    booklet_members = [
        _plain(item.get("name"), 80)
        for item in booklet.get("members", [])
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    if isinstance(booklet_group, int):
        booklet_members_text = "، ".join(booklet_members) if booklet_members else "عضوی ثبت نشده است."
        fallback.extend(("", "<b>📝 اعضای گروه جزوه‌نویسی</b>", html.escape(booklet_members_text)))
        rich.append(f"<details><summary>📝 اعضای گروه جزوه‌نویسی</summary><p>{html.escape(booklet_members_text)}</p></details>")

    manager_courses = [
        _plain(item.get("title"), 90)
        for item in booklet.get("managerCourses", [])
        if isinstance(item, dict) and item.get("title")
    ]
    special_roles = [
        _plain(item.get("label"), 80)
        for item in booklet.get("specialRoles", [])
        if isinstance(item, dict) and item.get("label")
    ]
    role_lines = []
    if manager_courses:
        role_lines.append("مسئول جزوه: " + "، ".join(manager_courses))
    if special_roles:
        role_lines.append("مسئولیت: " + "، ".join(special_roles))
    if role_lines:
        fallback.extend(("", "<b>🎯 مسئولیت‌ها</b>", "\n".join(html.escape(line) for line in role_lines)))
        rich.append("<blockquote>" + "<br>".join(html.escape(line) for line in role_lines) + "</blockquote>")

    subscription_text = (
        "رایگان · هر ماه خودکار فعال می‌شود"
        if booklet.get("freeSubscriptionEligible") is True
        else subscription_price_text(monthly_price_rials)
    )
    fallback.extend(("", f"<code>اشتراک جزوات</code>  <b>{subscription_text}</b>"))
    rich.append(f"<p><b>اشتراک جزوات:</b> {subscription_text}</p>")

    practical = [_plain(item.get("title"), 90) for item in schedule.get("currentPractical", []) if isinstance(item, dict) and item.get("title")]
    if practical:
        current_text = "، ".join(practical)
        fallback.extend(("", "<b>🦷 بخش فعلی</b>", html.escape(current_text)))
        rich.append(f"<blockquote>🦷 بخش فعلی: {html.escape(current_text)}</blockquote>")
    if notice := _closure_notice(schedule):
        fallback.extend(("", notice))
        rich.append(notice)
    period = dict(schedule.get("rotationPeriod") or {})
    if period.get("from") and period.get("through"):
        period_text = f"{to_persian_digits(period['from'])} تا {to_persian_digits(period['through'])}"
        fallback.extend(("", f"<code>بازه</code>  {html.escape(period_text)}"))
        rich.append(f"<p><b>بازه:</b> {html.escape(period_text)}</p>")
    next_item = dict(schedule.get("nextPractical") or {})
    next_events = [_plain(item.get("title"), 80) for item in next_item.get("events", []) if isinstance(item, dict) and item.get("title")]
    if next_item.get("date") and next_events:
        next_text = f"{to_persian_digits(next_item['date'])} · {'، '.join(next_events)}"
        fallback.extend(("", f"<b>⏭ برنامه بعدی</b>\n{html.escape(next_text)}"))
        rich.append(f"<blockquote>⏭ برنامه بعدی: {html.escape(next_text)}</blockquote>")
    return Screen(
        native_rich_text("\n".join(fallback), "".join(rich)),
        keyboard(
            [button("📅 امروز", action="c3:d:today")],
            [button("↩️ امور کلاس", action="class-operations"), button("🏠 خانه", action="home")],
        ),
    )


def student_notifications_screen(response: dict[str, Any]) -> Screen:
    data = dict(response.get("data") or {})
    items = []
    for item in data.get("items", []):
        if not isinstance(item, dict): continue
        meta = dict(item.get("meta") or {})
        source = str(item.get("source") or meta.get("source") or "")
        source_key = str(item.get("sourceKey") or meta.get("sourceKey") or "")
        if source == "classops" or source_key.startswith("classops:") or source_key.startswith("item:"):
            items.append(item)
    fallback = ["<b><u>🔔 اعلان‌های امور کلاس</u></b>", ""]
    rich = ["<h2>🔔 اعلان‌های امور کلاس</h2>"]
    if items:
        rich.append("<table bordered striped compact><tr><th>اعلان</th><th>زمان</th><th>وضعیت</th></tr>")
        for item in items[:12]:
            seen = bool(item.get("read") or item.get("isRead"))
            marker, state = ("🟢", "مشاهده‌شده") if seen else ("🟡", "جدید")
            when = format_jalali_datetime(item.get("publishAt") or item.get("effectiveAt")) or "—"
            title = item.get("title") or "اعلان امور کلاس"
            fallback.append(f"{marker} <b>{_esc(title, 120)}</b>\n   <code>{_esc(when, 80)}</code> · {state}")
            rich.append(f"<tr><td><b>{_esc(title, 110)}</b></td><td>{_esc(when, 80)}</td><td>{marker} {state}</td></tr>")
        rich.append("</table>")
    else:
        fallback.append("فعلاً اعلانی از امور کلاس نداری.")
        rich.append("<blockquote>فعلاً اعلانی از امور کلاس نداری.</blockquote>")
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard([button("↻ تازه‌سازی", action="c3:n", style="primary")], [button("↩️ امور کلاس", action="class-operations"), button("🏠 خانه", action="home")]))


def owner_notification_status_screen(payload: dict[str, Any], ack_payload: dict[str, Any] | None = None) -> Screen:
    deliveries = [item for item in payload.get("deliveries", []) if isinstance(item, dict)]
    ack = dict(dict(ack_payload or {}).get("ack") or {})
    fallback = ["<b><u>🔔 وضعیت اعلان‌های امور کلاس</u></b>", ""]
    rich = ["<h2>🔔 وضعیت اعلان‌های امور کلاس</h2>"]
    if ack:
        summary = f"تأیید: {to_persian_digits(ack.get('acked') or 0)} · در انتظار: {to_persian_digits(ack.get('pending') or 0)}"
        fallback.append(f"<blockquote>{summary}</blockquote>")
        rich.append(f"<blockquote>{summary}</blockquote>")
    notices = [item for item in dict(ack_payload or {}).get("notices", []) if isinstance(item, dict)]
    if notices:
        fallback.extend(("", "<b>✅ تأیید اطلاعیه‌های مهم</b>"))
        rich.append("<table bordered striped compact><caption>تأیید اطلاعیه‌های مهم</caption><tr><th>مورد</th><th>تأیید</th><th>در انتظار</th></tr>")
        for notice in notices[:10]:
            title = _plain(notice.get("title") or "اطلاعیه مهم", 90)
            acked = to_persian_digits(notice.get("acked") or 0); pending = to_persian_digits(notice.get("pending") or 0)
            fallback.append(f"• <b>{html.escape(title)}</b> · ✅ {acked} · 🟡 {pending}")
            rich.append(f"<tr><td><b>{html.escape(title)}</b></td><td>✅ {acked}</td><td>🟡 {pending}</td></tr>")
        rich.append("</table>")
    if deliveries:
        rich.append("<table bordered striped compact><tr><th>مورد</th><th>زمان</th><th>مسیر</th><th>وضعیت</th></tr>")
        for entry in deliveries[:15]:
            state_key = str(entry.get("status") or "unknown")
            marker, state = STATUS_META.get(state_key, STATUS_META["unknown"])
            platform = {"telegram": "تلگرام", "bale": "بله"}.get(str(entry.get("platform") or ""), "نامشخص")
            when = format_jalali_datetime(entry.get("scheduledAt")) or "—"
            destination = _destination_label(entry.get("destination"))
            title = _plain(entry.get("itemTitle") or "مورد امور کلاس", 90)
            fallback.append(f"{marker} <b>{html.escape(title)}</b>\n   <code>{html.escape(_plain(when, 80))}</code> · {platform} · {html.escape(destination)} · {state}")
            rich.append(f"<tr><td><b>{html.escape(title)}</b></td><td>{_esc(when, 80)}</td><td>{platform} · {html.escape(destination)}</td><td>{marker} {state}</td></tr>")
        rich.append("</table>")
    else:
        fallback.append("⚪️ سابقه ارسالی ثبت نشده است.")
        rich.append("<blockquote>سابقه ارسالی ثبت نشده است.</blockquote>")
    return Screen(native_rich_text("\n".join(fallback), "".join(rich)), keyboard([button("↻ تازه‌سازی", action="c3:o:n", style="primary")], [button("↩️ مدیریت امور کلاس", action="c3:owner")]))


def owner_home_screen() -> Screen:
    return Screen(
        "<b><u>🗂 مدیریت امور کلاس</u></b>\n\n"
        "<blockquote>قبل از ثبت هر تغییر، پیش‌نمایش می‌بینی و تأیید می‌کنی.</blockquote>",
        keyboard(
            [button("📅 امروز", action="c3:o:d:today", style="primary"), button("🗓 هفته جاری", action="c3:o:w:0")],
            [button("📆 ماه پیش رو", action="c3:o:m:0"), button("🔔 وضعیت اعلان‌ها", action="c3:o:n")],
            [button("📝 امتحان‌ها", action="c3:o:l:exams"), button("📌 رویدادها", action="c3:o:l:events")],
            [button("✅ کارها و مهلت‌ها", action="c3:o:l:tasks")],
            [button("👥 مرور گروه‌بندی", action="t7")],
            [button("➕ امتحان", action="c3:o:add:exam"), button("➕ رویداد", action="c3:o:add:event")],
            [button("➕ کار", action="c3:o:add:task"), button("➕ مهلت", action="c3:o:add:deadline")],
            [button("➕ الزام", action="c3:o:add:requirement")],
            [button("↩️ مدیریت ربات", action="admin"), button("🏠 خانه", action="home")],
        ),
    )


def _back_action(token: str) -> tuple[str, str]:
    import re
    match = re.fullmatch(r"(od|d)(\d{8})p(\d{1,2})", token)
    if match:
        owner_prefix, raw, page = match.groups()
        local = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
        prefix = "c3:o:d" if owner_prefix == "od" else "c3:d"
        return f"{prefix}:{local}:{int(page)}", "↩️ همان روز"
    legacy = re.fullmatch(r"(od|d)(\d{8})", token)
    if legacy:
        owner_prefix, raw = legacy.groups()
        local = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
        prefix = "c3:o:d" if owner_prefix == "od" else "c3:d"
        return f"{prefix}:{local}:0", "↩️ همان روز"
    mapping = {"e": ("c3:l:exams", "↩️ امتحان‌ها"), "v": ("c3:l:events", "↩️ رویدادها"), "t": ("c3:l:tasks", "↩️ کارها")}
    if token in mapping: return mapping[token]
    owner_mapping = {"oe": ("c3:o:l:exams", "↩️ امتحان‌ها"), "ov": ("c3:o:l:events", "↩️ رویدادها"), "ot": ("c3:o:l:tasks", "↩️ کارها")}
    if token in owner_mapping: return owner_mapping[token]
    if token.startswith("o"): return "c3:owner", "↩️ مدیریت امور کلاس"
    return "class-operations", "↩️ امور کلاس"


def detail_with_back(screen: Screen, token: str) -> Screen:
    action, label = _back_action(token)
    rows: list[list[dict[str, Any]]] = []
    replaced = False
    for row in dict(screen.keyboard or {}).get("inline_keyboard", []):
        new_row: list[dict[str, Any]] = []
        for entry in row:
            current = dict(entry)
            raw = str(current.get("callback_data") or "")
            stripped = raw[3:] if raw.startswith("v1:") else raw
            if stripped in {"class-operations:list:all", "class-operations"}:
                if not replaced:
                    current = button(label, action=action)
                    replaced = True
                else:
                    continue
            new_row.append(current)
        if new_row: rows.append(new_row)
    if not replaced:
        rows.append([button(label, action=action)])
    return Screen(screen.text, {"inline_keyboard": rows})


def _context(callback: dict[str, Any]) -> tuple[int, int, str]:
    message = dict(callback.get("message") or {})
    sender = dict(callback.get("from") or message.get("from") or {})
    chat = dict(message.get("chat") or {})
    try:
        chat_id = int(chat.get("id") or sender.get("id") or 0)
        user_id = int(sender.get("id") or 0)
    except (TypeError, ValueError):
        return 0, 0, ""
    raw = str(callback.get("data") or "")
    return chat_id, user_id, raw[3:] if raw.startswith("v1:") else raw


def _week_start(week_offset: int) -> date:
    today = datetime.now(_TEHRAN).date()
    days_since_saturday = (today.weekday() - 5) % 7
    return today - timedelta(days=days_since_saturday) + timedelta(days=7 * week_offset)


# Same screen, same student, a few seconds apart: answer from memory. Anything the
# owner changes in this bot empties it at once.
_VIEW_SECONDS = 30.0
_ACADEMIC_SECONDS = 300.0
_VIEW_OUTAGE_SECONDS = 600.0


def _remembered(app: DentBotApp, key: tuple, seconds: float, load) -> Any:
    views = getattr(app, "_class_views", None)
    if not isinstance(views, dict):
        views = {}
        app._class_views = views
    now = time.monotonic()
    entry = views.get(key)
    if entry is not None and now - entry[0] < seconds:
        return deepcopy(entry[1])
    try:
        value = load()
    except SiteApiError as error:
        unreachable = error.status == 0 or error.status >= 500
        if entry is not None and unreachable and now - entry[0] < _VIEW_OUTAGE_SECONDS:
            return deepcopy(entry[1])
        raise
    if len(views) >= 1000:
        views.clear()
    views[key] = (now, value)
    return deepcopy(value)


def forget_class_views(app: DentBotApp) -> None:
    views = getattr(app, "_class_views", None)
    if isinstance(views, dict):
        views.clear()


def academic_self(app: DentBotApp, user_id: int) -> dict[str, Any]:
    return _remembered(
        app, ("academic", user_id), _ACADEMIC_SECONDS,
        lambda: app.site_api.request("academicTerm7Self", user_id),
    )


def _timeline(app: DentBotApp, user_id: int, *, start_date: str = "", days: int = 1) -> list[dict[str, Any]]:
    fields: dict[str, Any] = {"days": days}
    if start_date: fields["startDate"] = start_date
    # "today" without a date must not survive midnight.
    today = datetime.now(_TEHRAN).date().isoformat()
    response = _remembered(
        app, ("timeline", user_id, start_date or today, days), _VIEW_SECONDS,
        lambda: app.site_api.request("classopsTimelineV3", user_id, **fields),
    )
    return [day for day in response.get("days", []) if isinstance(day, dict)]


def _list_items(app: DentBotApp, user_id: int) -> list[dict[str, Any]]:
    response = _remembered(
        app, ("list", user_id), _VIEW_SECONDS,
        lambda: app.site_api.request("classopsList", user_id, limit=50),
    )
    return [item for item in dict(response.get("data") or {}).get("items", []) if isinstance(item, dict)]


def _show(app: DentBotApp, chat_id: int, callback: dict[str, Any], screen: Screen) -> None:
    classops._render_screen(app, chat_id, screen, callback=callback)


def _owner_allowed(app: DentBotApp, user_id: int) -> bool:
    """Raises SiteApiError when the website could not confirm the role."""
    if user_id != int(getattr(app, "owner_id", -1)):
        return False
    capabilities = _remembered(
        app, ("capabilities", user_id), _ACADEMIC_SECONDS,
        lambda: app.site_api.request("classopsCapabilities", user_id),
    )
    return str(capabilities.get("role") or "") == "owner"


def _parse_daily_target(raw: str) -> tuple[str, int]:
    parts = raw.rsplit(":", 1)
    if len(parts) == 2 and parts[1].isdigit():
        target, page_text = parts
        page = int(page_text)
    else:
        target, page = raw, 0
    if page < 0 or page > 20:
        raise ValueError("daily page")
    if target != "today":
        date.fromisoformat(target)
    return target, page


def _daily_from_action(app: DentBotApp, user_id: int, target: str) -> dict[str, Any]:
    start_date = "" if target == "today" else target
    days = _timeline(app, user_id, start_date=start_date, days=1)
    return days[0] if days else {"localDate": start_date or datetime.now(_TEHRAN).date().isoformat(), "items": []}


def _error_screen(owner: bool = False, *, retry: str = "") -> Screen:
    rows = []
    # Retrying repeats the button itself, so only for views that change nothing.
    if retry and len(retry) <= 60 and not retry.startswith(("c3:o:add", "c3:o:edit", "c3:o:confirm")):
        rows.append([button("🔄 تلاش دوباره", action=retry, style="primary")])
    rows.append([
        button("↩️ مدیریت امور کلاس" if owner else "↩️ امور کلاس", action="c3:owner" if owner else "class-operations"),
        button("🏠 خانه", action="home"),
    ])
    text = (
        "ارتباط با سایت برقرار نشد؛ چند لحظه بعد دوباره امتحان کن."
        if retry else "این دکمه قدیمی است؛ از منوی امور کلاس دوباره وارد شو."
    )
    return Screen(f"<b>⚠️ امور کلاس</b>\n\n{text}", keyboard(*rows))


def monthly_price_rials(app: "DentBotApp") -> int:
    """The price the owner set in the bot, never a number written in a text."""
    try:
        return int(dict(app.state.term_access_policy(7) or {}).get("monthlyPriceRials") or 0)
    except (AttributeError, TypeError, ValueError):
        return 0


def _legacy_classops_action(data: str) -> str:
    """Translate callbacks already present in old bot messages to canonical routes.

    New renderers never emit ``classops-v2:*``. Keeping translation at the
    ingress boundary lets pre-deploy messages remain usable without retaining a
    second renderer or installer generation.
    """
    if not data.startswith("classops-v2:"):
        return data
    if data == "classops-v2:owner":
        return "c3:owner"
    if data == "classops-v2:grouping":
        return "c3:g"
    if data == "classops-v2:student-notifications":
        return "c3:n"
    if data == "classops-v2:notification-status":
        return "c3:o:n"
    if data == "classops-v2:compose-cancel":
        return "c3:o:compose-cancel"
    translations = (
        ("classops-v2:month:", "c3:m:"),
        ("classops-v2:list:", "c3:l:"),
        ("classops-v2:future:", "c3:o:m:"),
        ("classops-v2:add:", "c3:o:add:"),
        ("classops-v2:edit:", "c3:o:edit:"),
        ("classops-v2:confirm-cancel:", "c3:o:confirm-cancel:"),
        ("classops-v2:confirm-archive:", "c3:o:confirm-archive:"),
    )
    for old, new in translations:
        if data.startswith(old):
            return new + data[len(old):]
    return data


def _callback_with_action(callback: dict[str, Any], action: str) -> dict[str, Any]:
    clone = deepcopy(callback)
    clone["data"] = "v1:" + action
    return clone


def handle_classops_ui_callback(
    app: "DentBotApp",
    callback: dict[str, Any],
    *,
    interaction_version: int | None = None,
) -> bool:
    """Handle the current ClassOps callback surface without replacing DentBotApp methods."""
    chat_id, user_id, raw_data = _context(callback)
    data = _legacy_classops_action(raw_data)
    if data in {"navid", "navid-check"} and user_id == int(getattr(app, "owner_id", -1)):
        data = "hamiad-center"  # Buttons of older messages.
    handled = (
        data in {"class-operations", "class-operations:owner", "system-status", "hamiad-center", "navid-center"}
        or data.startswith(("c3:", "hamiad:"))
    )
    if not handled or chat_id == 0 or user_id == 0:
        return False

    callback_id = str(callback.get("id") or "")

    def acknowledge() -> None:
        if callback_id:
            try:
                app.api.answer_callback(callback_id)
            except Exception:
                pass

    chat = dict(dict(callback.get("message") or {}).get("chat") or {})
    if str(chat.get("type") or "private") != "private":
        acknowledge()
        app.api.send(chat_id, "این بخش فقط در گفت‌وگوی خصوصی ربات در دسترس است.", {"inline_keyboard": []})
        return True

    if data in {"navid-center", "hamiad-center"} or data.startswith("hamiad:"):
        acknowledge()
        if user_id != int(getattr(app, "owner_id", -1)):
            _show(app, chat_id, callback, Screen(
                "<b>🔐 همیاد</b>\n\nاین اتصال اختصاصی مالک است و اطلاعات شخصی دانشگاه در دسترس دیگران قرار نمی‌گیرد.",
                keyboard([button("🏠 خانه", action="home")]),
            ))
            return True
        if data == "hamiad:login":
            start_hamiad_login(app, chat_id)
            return True
        open_hamiad(
            app, data,
            show=lambda screen: _show(app, chat_id, callback, screen),
            is_current=lambda: interaction_version is None
            or app._interaction_is_current(user_id, interaction_version),
        )
        return True

    if data == "system-status":
        if user_id != int(getattr(app, "owner_id", -1)):
            return False
        acknowledge()
        try:
            status_screen = service_status_screen(app.site_api.request("classopsRuntimeStatus", user_id))
        except SiteApiError:
            status_screen = service_status_screen(None, api_failed=True)
        _show(app, chat_id, callback, status_screen)
        return True

    blocked = getattr(app, "_private_access_gate", lambda _uid: None)(user_id)
    if blocked is not None:
        acknowledge()
        _show(app, chat_id, callback, blocked)
        return True

    owner_route = (
        data in {"class-operations:owner", "c3:owner"}
        or data.startswith("c3:o:")
    )
    owner_detail_route = False
    if data.startswith("c3:i:cop_"):
        parts = data.split(":", 3)
        owner_detail_route = len(parts) == 4 and parts[3].startswith("o")
    if owner_route or owner_detail_route:
        try:
            allowed = _owner_allowed(app, user_id)
        except SiteApiError:
            acknowledge()
            _show(app, chat_id, callback, _error_screen(True, retry=data))
            return True
        if not allowed:
            return False

    acknowledge()
    try:
        if data == "class-operations":
            items = _list_items(app, user_id)
            academic = academic_self(app, user_id)
            _show(app, chat_id, callback, classops_home_screen(items, academic))
            return True
        if data in {"class-operations:owner", "c3:owner"}:
            _show(app, chat_id, callback, owner_home_screen())
            return True

        workflow_handled, workflow_screen = owner_action_screen(app, callback, data, owner_home_screen)
        if workflow_handled:
            if workflow_screen is not None:
                _show(app, chat_id, callback, workflow_screen)
            return True

        if data.startswith("c3:d:"):
            target, page = _parse_daily_target(data.split(":", 2)[2])
            _show(app, chat_id, callback, daily_screen(_daily_from_action(app, user_id, target), page=page))
            return True
        if data.startswith("c3:o:d:"):
            target, page = _parse_daily_target(data.split(":", 3)[3])
            _show(app, chat_id, callback, daily_screen(_daily_from_action(app, user_id, target), owner=True, page=page))
            return True
        if data.startswith("c3:w:") or data.startswith("c3:o:w:"):
            owner = data.startswith("c3:o:w:")
            week_offset = int(data.rsplit(":", 1)[-1])
            if week_offset < 0 or week_offset > 8:
                raise ValueError("week offset")
            start_date = _week_start(week_offset).isoformat()
            _show(app, chat_id, callback, weekly_screen(_timeline(app, user_id, start_date=start_date, days=7), week_offset, owner=owner))
            return True
        if data.startswith("c3:m:") or data.startswith("c3:o:m:"):
            owner = data.startswith("c3:o:m:")
            page = int(data.rsplit(":", 1)[-1])
            if page < 0 or page > 4:
                raise ValueError("month page")
            _show(app, chat_id, callback, month_screen(_timeline(app, user_id, days=31), page, owner=owner))
            return True
        if data.startswith("c3:l:") or data.startswith("c3:o:l:"):
            owner = data.startswith("c3:o:l:")
            mode = data.rsplit(":", 1)[-1]
            if mode not in FILTER_TYPES:
                raise ValueError("filter")
            _show(app, chat_id, callback, filtered_screen(_list_items(app, user_id), mode, owner=owner))
            return True
        if data == "c3:final-exams":
            payload = app.site_api.request("academicTerm7FinalExams", user_id)
            _show(app, chat_id, callback, final_exam_schedule_screen(payload))
            return True
        if data == "c3:g":
            _show(app, chat_id, callback, grouping_screen(
                academic_self(app, user_id), monthly_price_rials=monthly_price_rials(app),
            ))
            return True
        if data == "c3:n":
            _show(app, chat_id, callback, student_notifications_screen(app.site_api.notifications(user_id, limit=30)))
            return True
        if data == "c3:o:n":
            status = app.site_api.request("classopsNotificationStatusV3", user_id)
            ack = app.site_api.request("classopsAckStatusV2", user_id)
            _show(app, chat_id, callback, owner_notification_status_screen(status, ack))
            return True
        if data.startswith("c3:i:cop_"):
            parts = data.split(":", 3)
            if len(parts) != 4:
                raise ValueError("detail")
            item_id, back = parts[2], parts[3]
            owner_detail = back.startswith("o")
            response = app.site_api.request("classopsGet", user_id, id=item_id)
            item = dict(response.get("item") or {})
            actions = dict(response.get("actions") or {})
            screen = classops._detail_screen(item, actions)
            if owner_detail:
                screen = decorate_owner_detail(screen, item, actions)
            _show(app, chat_id, callback, detail_with_back(screen, back))
            return True
    except SiteApiError:
        _show(app, chat_id, callback, _error_screen(owner_route, retry=data))
        return True
    except ValueError:
        pass
    # A button from an old message that no longer leads anywhere.
    _show(app, chat_id, callback, _error_screen(owner_route))
    return True


def decorate_classops_dynamic_screen(
    app: "DentBotApp",
    name: str,
    user_id: int,
    screen: Screen,
) -> Screen:
    """Add Term 7 account context after the canonical DentBot screen is resolved."""
    if name not in {"account", "check-link", "link-required"} or app.site_api is None:
        return screen
    try:
        # The account screen itself has just read a live copy.
        account = app._account_snapshot(user_id)
    except SiteApiError:
        return screen
    linked_user = (
        dict(account.get("user") or {})
        if account.get("linked") and account.get("authComplete")
        else None
    )
    if not linked_user or str(linked_user.get("cohortKey") or "") != "dentistry-1402":
        return screen
    try:
        academic_context = academic_self(app, user_id)
    except SiteApiError:
        academic_context = None
    return account_screen_with_academic_context(screen, linked_user, academic_context)


def handle_classops_ui_message(app: "DentBotApp", message: dict[str, Any]) -> bool:
    """Handle current ClassOps dialogs and /classops before the base message router."""
    sender = dict(message.get("from") or {})
    try:
        user_id = int(sender.get("id") or 0)
    except (TypeError, ValueError):
        user_id = 0
    if user_id:
        dialog = app.state.dialog(user_id)
        if (
            dialog is not None
            and dialog_kind_supported(dialog.get("kind"))
            and not str(message.get("text") or "").startswith("/")
        ):
            if handle_dialog_message(app, message, dialog, owner_home_screen):
                return True

    text = str(message.get("text") or "").strip().lower()
    first = text.split(maxsplit=1)[0] if text else ""
    if first != "/classops" and not first.startswith("/classops@"):
        return False
    chat = dict(message.get("chat") or {})
    try:
        chat_id = int(chat.get("id") or user_id)
    except (TypeError, ValueError):
        return False
    blocked = getattr(app, "_private_access_gate", lambda _uid: None)(user_id)
    if blocked is not None:
        app.api.send(chat_id, blocked.text, blocked.keyboard)
        return True
    try:
        academic = academic_self(app, user_id)
        screen = classops_home_screen(_list_items(app, user_id), academic)
    except SiteApiError:
        screen = _error_screen(False)
    app.api.send(chat_id, screen.text, screen.keyboard)
    return True

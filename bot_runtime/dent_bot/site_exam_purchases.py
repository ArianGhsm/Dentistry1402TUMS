"""One always-current list of website exam purchases in the owner's private chat.

Every new purchase sends the updated list as a fresh message (so it notifies)
and then deletes the previous one, so the chat never fills up.
"""
from __future__ import annotations

import html
import json
import logging
import time
from datetime import datetime

from .api import BotApiError
from .persian_datetime import (
    PERSIAN_MONTH_NAMES,
    format_jalali_datetime,
    gregorian_to_jalali,
    parse_datetime,
    tehran_timezone,
    to_persian_digits,
)
from .ui import Screen, button, format_rials, keyboard

STATE_KEY = "site_exam_purchases_v1"
LIST_LIMIT = 15
# Bots cannot delete a message older than 48 hours. The list is silently
# re-posted before that, so the previous message can always be removed.
RENEW_AFTER_SECONDS = 40 * 3600


def _short(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _short_time(value: object) -> str:
    parsed = parse_datetime(value)
    if parsed is None:
        return "—"
    _year, month, day = gregorian_to_jalali(parsed.date())
    return to_persian_digits(f"{month}/{day} ساعت {parsed:%H:%M}")


def _summary(label: str, bucket: object) -> str:
    data = bucket if isinstance(bucket, dict) else {}
    count = max(0, int(data.get("count") or 0))
    return f"{label}: <b>{to_persian_digits(count)}</b> خرید · <b>{format_rials(data.get('amountRials'))}</b>"


def _day_label(epoch: float) -> str:
    """Name the day: the message can stay in the chat long after it."""
    _year, month, day = gregorian_to_jalali(datetime.fromtimestamp(epoch, tehran_timezone()).date())
    return f"{to_persian_digits(day)} {PERSIAN_MONTH_NAMES[month - 1]}"


def site_exam_purchases_screen(feed: dict, new_ids: set[int], *, now: float) -> Screen:
    items = [item for item in feed.get("items", []) if isinstance(item, dict)]
    fresh = [item for item in items if int(item.get("orderId") or 0) in new_ids]
    if len(fresh) == 1:
        item = fresh[0]
        lines = [
            "<b>💰 خرید جدید آزمون سایت</b>",
            "",
            f"نام: <b>{html.escape(_short(item.get('payerName') or '—', 60))}</b>",
            f"شماره دانشجویی: <code>{html.escape(str(item.get('studentNumber') or '—'))}</code>",
            f"آزمون: <b>{html.escape(_short(item.get('title'), 90))}</b>",
            f"مبلغ: <code>{format_rials(item.get('amountRials'))}</code>",
            f"زمان: {html.escape(format_jalali_datetime(item.get('verifiedAt')) or '—')}",
            f"کد پیگیری: <code>{html.escape(str(item.get('trackingRef') or '—'))}</code>",
        ]
    elif fresh:
        lines = [f"<b>💰 {to_persian_digits(len(fresh))} خرید جدید آزمون سایت</b>"]
    else:
        lines = ["<b>🧾 خریدهای آزمون سایت</b>"]
    lines.extend(("", _summary(_day_label(now), feed.get("today")), _summary("کل", feed.get("total"))))
    if items:
        lines.extend(("", f"<b>📋 {to_persian_digits(len(items))} خرید آخر</b>"))
        for index, item in enumerate(items, start=1):
            marker = "🆕 " if int(item.get("orderId") or 0) in new_ids else ""
            lines.append(
                f"{to_persian_digits(index)}. {marker}<b>{html.escape(_short(item.get('payerName') or '—', 40))}</b>"
                f" · {html.escape(_short(item.get('title'), 60))}"
                f" · {format_rials(item.get('amountRials'))} · {_short_time(item.get('verifiedAt'))}"
            )
    else:
        lines.extend(("", "هنوز خریدی ثبت نشده است."))
    return Screen("\n".join(lines), keyboard([button("↩️ پرداخت‌ها", action="admin-payments")]))


def _load(state) -> dict:
    try:
        value = json.loads(state.runtime_value(STATE_KEY) or "{}")
    except (TypeError, ValueError):
        value = {}
    return value if isinstance(value, dict) else {}


def _save(state, saved: dict) -> None:
    state.set_runtime_value(STATE_KEY, json.dumps(saved, separators=(",", ":")))


def _remove_old_messages(*, api, state, chat_id: int, saved: dict) -> None:
    """Delete replaced lists; keep only temporarily failed ones for the next poll."""
    old = [int(value) for value in saved.get("oldMessageIds", [])]
    if not old:
        return
    remaining = []
    for message_id in old:
        try:
            api.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        except BotApiError as error:
            if error.transient:
                remaining.append(message_id)
                continue
            if "not found" in str(error).lower():
                continue
            # Too old to delete (bot was down for days): shrink it instead.
            try:
                api.edit(chat_id, message_id, "🧾 فهرست به‌روز خریدهای آزمون سایت پایین‌تر است.", {"inline_keyboard": []})
            except BotApiError:
                logging.warning("Old site exam purchase list could not be removed")
    if remaining != old:
        saved["oldMessageIds"] = remaining
        _save(state, saved)


def dispatch_site_exam_purchases(*, settings, api, state, site_api, now: float | None = None) -> str:
    chat_id = int(settings.owner_id or 0)
    if chat_id <= 0:
        return "disabled"
    current = time.time() if now is None else float(now)
    saved = _load(state)
    first_run = not saved.get("messageId")
    renew = not first_run and current - float(saved.get("sentAt") or 0) >= RENEW_AFTER_SECONDS

    # A previous delete that failed temporarily is retried even when nothing is new.
    _remove_old_messages(api=api, state=state, chat_id=chat_id, saved=saved)

    feed = site_api.site_exam_purchases(
        settings.owner_id,
        known_revision="" if first_run or renew else str(saved.get("revision") or ""),
        limit=LIST_LIMIT,
    )
    if feed.get("unchanged") is True:
        return "unchanged"
    if not isinstance(feed.get("items"), list):
        raise ValueError("Invalid site exam purchase feed")

    items = [item for item in feed["items"] if isinstance(item, dict)]
    seen = {int(value) for value in saved.get("seenOrderIds", [])}
    cursor = int(saved.get("cursorEpoch") or 0)
    # The time check keeps an old order from looking new when it slides back
    # into the list after a newer order is refunded.
    new_ids = set() if first_run else {
        int(item.get("orderId") or 0)
        for item in items
        if int(item.get("orderId") or 0) not in seen and int(item.get("verifiedEpoch") or 0) >= cursor
    }
    saved["revision"] = str(feed.get("revision") or "")
    if not (first_run or renew or new_ids):
        _save(state, saved)
        return "no-new-purchase"

    screen = site_exam_purchases_screen(feed, new_ids, now=current)
    # State is saved only after a successful send, so a failed send is retried.
    result = api.send(chat_id, screen.text, screen.keyboard, silent=not new_ids)
    message_id = int(result.get("message_id") or 0)
    if message_id <= 0:
        raise ValueError("No message receipt for the site exam purchase list")
    old = [int(value) for value in saved.get("oldMessageIds", [])]
    if saved.get("messageId"):
        old.append(int(saved["messageId"]))
    saved.update({
        "messageId": message_id,
        "sentAt": int(current),
        "seenOrderIds": [int(item.get("orderId") or 0) for item in items],
        "cursorEpoch": max([cursor, *(int(item.get("verifiedEpoch") or 0) for item in items)]),
        "oldMessageIds": old,
    })
    _save(state, saved)
    _remove_old_messages(api=api, state=state, chat_id=chat_id, saved=saved)
    return "sent" if new_ids else "refreshed"

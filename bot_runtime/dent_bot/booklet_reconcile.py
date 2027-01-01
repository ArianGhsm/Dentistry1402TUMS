from __future__ import annotations

import hashlib
import json
from typing import Mapping, Sequence


# An unrouted source is a post whose caption matches no catalog course. It is
# retried only so that a later catalog change can pick it up; retrying it every
# minute made the reconciler re-forward the same files to the owner forever.
RETRY_UNROUTED_SECONDS = 15 * 60
RETRY_FAILED_SECONDS = 60


def source_fingerprint(
    *,
    message_id: int,
    date: str,
    edit_date: str,
    text: str,
    file_name: str,
    file_size: int,
    mime_type: str,
    grouped_id: str = "",
) -> str:
    payload = {
        "messageId": int(message_id),
        "date": str(date or ""),
        "editDate": str(edit_date or ""),
        "text": str(text or ""),
        "fileName": str(file_name or ""),
        "fileSize": int(file_size or 0),
        "mimeType": str(mime_type or ""),
        "groupedId": str(grouped_id or ""),
    }
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def album_caption_overrides(
    rows: Sequence[Mapping[str, object]],
) -> dict[int, str]:
    """Return safe shared captions for captionless media-album members.

    Telegram commonly attaches an album caption to only one message. Reuse it
    only when the album has exactly one distinct non-empty caption; ambiguous
    albums deliberately fail closed.
    """
    captions: dict[str, set[str]] = {}
    for row in rows:
        grouped_id = str(row.get("groupedId") or "").strip()
        text = str(row.get("text") or "").strip()
        if grouped_id and text:
            captions.setdefault(grouped_id, set()).add(text)

    unique = {
        grouped_id: next(iter(values))
        for grouped_id, values in captions.items()
        if len(values) == 1
    }
    overrides: dict[int, str] = {}
    for row in rows:
        grouped_id = str(row.get("groupedId") or "").strip()
        text = str(row.get("text") or "").strip()
        message_id = int(row.get("messageId") or 0)
        if message_id > 0 and not text and grouped_id in unique:
            overrides[message_id] = unique[grouped_id]
    return overrides


def should_reconcile(
    previous: Mapping[str, object] | None,
    fingerprint: str,
    *,
    now: int,
) -> bool:
    if not previous:
        return True
    if str(previous.get("fingerprint") or "") != str(fingerprint):
        return True
    status = str(previous.get("status") or "")
    if status == "routed":
        return False
    return int(previous.get("nextRetryAt") or 0) <= int(now)


def reconciliation_record(
    fingerprint: str,
    *,
    status: str,
    now: int,
) -> dict[str, object]:
    if status not in {"routed", "unrouted", "failed"}:
        raise ValueError("Unsupported booklet reconciliation status")
    retry = 0
    if status == "unrouted":
        retry = int(now) + RETRY_UNROUTED_SECONDS
    elif status == "failed":
        retry = int(now) + RETRY_FAILED_SECONDS
    return {
        "fingerprint": str(fingerprint),
        "status": status,
        "checkedAt": int(now),
        "nextRetryAt": retry,
    }


def source_media_field(message: object) -> str:
    """Return only media kinds the protected source pipeline can deliver."""
    if getattr(message, "voice", None) is not None:
        return "voice"
    if getattr(message, "audio", None) is not None:
        return "audio"
    if getattr(message, "document", None) is not None:
        return "document"
    return ""


def source_requires_bot_api_hydration(
    role: str,
    *,
    file_name: str = "",
    mime_type: str = "",
) -> bool:
    """Only private PDFs need a genuine Bot API file_id (original PDF delivery uses it)."""
    if str(role or "").strip() != "private":
        return False
    return (
        str(mime_type or "").strip().lower() == "application/pdf"
        or str(file_name or "").strip().lower().endswith(".pdf")
    )


def source_history_complete(scanned_messages: int, limit: int) -> bool:
    """A short MTProto page means the scan reached the channel beginning."""
    return int(limit) > 0 and 0 <= int(scanned_messages) < int(limit)


def should_prune_missing_sources(role: str, scanned_messages: int, limit: int) -> bool:
    """Only the dedicated private source may prune, and only after a full history scan."""
    return (
        str(role or "").strip() == "private"
        and source_history_complete(scanned_messages, limit)
    )


def blocking_private_unrouted(source_summaries: Sequence[Mapping[str, object]]) -> int:
    """Count private-source routing failures that must make reconciliation unhealthy."""
    return sum(
        max(0, int(item.get("unrouted") or 0))
        for item in source_summaries
        if str(item.get("role") or "").strip() == "private"
    )


def trim_reconciliation_state(
    messages: Mapping[str, object],
    *,
    live_keys: Sequence[str] | set[str] | frozenset[str],
    max_entries: int,
) -> dict[str, object]:
    """Bound the reconciler state without forgetting messages still in the channel.

    Routed records keep their original ``checkedAt`` forever, so trimming
    purely by age dropped live, already-routed posts first and made the next
    run process (and forward) them again. Records for messages seen in the
    current scan are always kept; only records for messages outside the scan
    window are trimmed, newest first.
    """
    live = {str(key) for key in live_keys}

    def checked_at(item: tuple[str, object]) -> int:
        value = item[1]
        if isinstance(value, Mapping):
            try:
                return int(value.get("checkedAt") or 0)
            except (TypeError, ValueError):
                return 0
        return 0

    kept = {key: value for key, value in messages.items() if str(key) in live}
    room = max(0, int(max_entries) - len(kept))
    others = sorted(
        ((key, value) for key, value in messages.items() if str(key) not in live),
        key=checked_at,
        reverse=True,
    )[:room]
    kept.update(others)
    return kept

from __future__ import annotations

import hashlib
import html
import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .api import BotApiError
from .site_api import SiteApiError
from .state import MAX_DELIVERY_ATTEMPTS, BotState


def _error(message: str) -> str:
    return f"<b>⚠️ انجام نشد</b>\n\n{html.escape(message)}"


def _protected_delivery_failure_text(source_type: str, error: Exception) -> str:
    if isinstance(error, PermissionCheckUnavailable):
        return (
            "ارتباط با سایت قطع شد و دسترسی‌ات بررسی نشد. "
            "ربات خودش دوباره تلاش می‌کند و فایل را می‌فرستد."
        )
    if source_type == "paid_file":
        return "ارسال فایل انجام نشد؛ کمی بعد دوباره دریافت را بزن."
    if isinstance(error, BotApiError) and error.transient:
        return (
            "ارتباط با تلگرام هنگام ارسال فایل قطع شد. "
            "ربات پس از بازیابی ارتباط، به‌صورت خودکار دوباره تلاش می‌کند؛ "
            "نیازی به ثبت‌نام مجدد یا ویرایش مشخصات حساب نیست."
        )
    return "ارسال فایل انجام نشد؛ کمی بعد دوباره تلاش کن."


_BOOKLET_CAPTION_KINDS = frozenset({"booklet", "ai_booklet", "paid_file"})
_TELEGRAM_CAPTION_SOURCE_BUDGET = 900


def _protected_delivery_caption(source: dict) -> str:
    kind = str(source.get("contentKind") or "").strip()
    protected = "🔐 فایل محافظت‌شده"
    if kind not in _BOOKLET_CAPTION_KINDS:
        return protected
    source_caption = str(source.get("caption") or "").strip()
    if not source_caption:
        return protected
    if len(source_caption) > _TELEGRAM_CAPTION_SOURCE_BUDGET:
        source_caption = source_caption[: _TELEGRAM_CAPTION_SOURCE_BUDGET - 1].rstrip() + "…"
    return f"{html.escape(source_caption)}\n\n{protected}"


class PermissionCheckUnavailable(RuntimeError):
    """The website or Telegram did not answer; the file stays due for a retry."""


@dataclass(frozen=True)
class DeliveryJob:
    user_id: int
    source_id: int
    document_id: str
    enqueued_monotonic: float
    source_type: str = "booklet"


class ProtectedMediaDispatcher:
    """Bounded Telegram delivery queue for booklets and paid files.

    Media is never downloaded or modified on the server. Telegram copies the
    canonical source message (forward-protected), or sends the original PDF
    for study booklets / active DentNotes when that policy is enabled.
    """

    def __init__(
        self,
        *,
        api,
        state: BotState,
        authorize: Callable[[int, dict], bool],
        original_booklet_delivery: bool = False,
        original_booklet_source_chat_id: int = 0,
        workers: int = 1,
        max_queue: int = 24,
        rate_window_seconds: int = 60,
        rate_max_requests: int = 12,
        same_document_cooldown_seconds: int = 3,
    ) -> None:
        self.api = api
        self.state = state
        self.authorize = authorize
        self.original_booklet_delivery = bool(original_booklet_delivery)
        self.original_booklet_source_chat_id = int(original_booklet_source_chat_id)
        self.rate_window_seconds = max(30, min(int(rate_window_seconds), 3600))
        self.rate_max_requests = max(3, min(int(rate_max_requests), 100))
        self.same_document_cooldown_seconds = max(1, min(int(same_document_cooldown_seconds), 60))
        self.queue: queue.Queue[DeliveryJob | None] = queue.Queue(maxsize=max(20, min(max_queue, 500)))
        self._pending: set[tuple[int, str]] = set()
        self._lock = threading.Lock()
        self._threads = [
            threading.Thread(target=self._run, name=f"dent-protected-media-{index + 1}", daemon=True)
            for index in range(max(1, min(workers, 8)))
        ]
        for thread in self._threads:
            thread.start()

    def retry_failed_deliveries(self, *, limit: int = 20) -> dict[str, int]:
        """Replay failed protected-media requests after a bounded backoff.

        enqueue() revalidates canonical entitlement and deduplicates active work.
        A previous confirmed delivery is excluded by the state query.
        """
        counts = {"queued": 0, "skipped": 0, "errors": 0}
        for user_id, source_id, source_type in self.state.failed_protected_media_candidates(limit=limit):
            try:
                status = (
                    self.enqueue_paid_file(user_id, source_id)
                    if source_type == "paid_file"
                    else self.enqueue(user_id, source_id)
                )
            except Exception as error:
                counts["errors"] += 1
                logging.warning(
                    "booklet delivery recovery error source=%s type=%s",
                    source_id, type(error).__name__,
                )
                continue
            if status == "queued":
                counts["queued"] += 1
                logging.info("booklet recovery queued source=%s", source_id)
            else:
                counts["skipped"] += 1
                if status in {"denied", "missing"}:
                    # Settled: it must not hold the place of files that can go out.
                    self.state.record_protected_media_delivery(
                        user_id, source_id, "denied", source_type=source_type
                    )
        return counts

    def enqueue(self, user_id: int, source_id: int) -> str:
        source = self.state.protected_media_source(int(source_id))
        return self._enqueue_source(user_id, source_id, source, source_type="booklet")

    def enqueue_paid_file(self, user_id: int, asset_id: int) -> str:
        source = self.state.paid_file_asset_by_id(int(asset_id))
        return self._enqueue_source(user_id, asset_id, source, source_type="paid_file")

    def enqueue_batch(self, user_id: int, requests: list[tuple[str, int]]) -> list[str]:
        """Queue a verified purchase batch in stable order using the existing bounded queue.

        This path keeps the same authorization, deduplication and cooldown checks, but raises
        the per-window request ceiling only for this already-paid internal batch so a cart
        containing many files is not truncated by the interactive tap limiter.
        """
        user_id = int(user_id)
        statuses = ["missing"] * len(requests)
        candidates: list[tuple[int, int, str, dict, str]] = []
        seen_documents: set[str] = set()

        for index, raw in enumerate(requests[:100]):
            source_type = str(raw[0] or "")
            source_id = int(raw[1])
            source = (
                self.state.paid_file_asset_by_id(source_id)
                if source_type == "paid_file"
                else self.state.protected_media_source(source_id)
            )
            if source is None:
                statuses[index] = "missing"
                continue
            allowed = self._authorized_now(user_id, source)
            if allowed is not True:
                statuses[index] = "denied" if allowed is False else "unavailable"
                continue
            document_id = self._document_id(source)
            if document_id in seen_documents:
                statuses[index] = "duplicate"
                continue
            seen_documents.add(document_id)
            candidates.append((index, source_id, source_type, source, document_id))

        with self._lock:
            available = max(0, self.queue.maxsize - self.queue.qsize())
            batch_limit = max(self.rate_max_requests, min(100, len(candidates) + 20))
            enqueued = 0
            for index, source_id, source_type, source, document_id in candidates:
                key = (user_id, document_id)
                if key in self._pending:
                    statuses[index] = "duplicate"
                    continue
                if enqueued >= available:
                    statuses[index] = "full"
                    continue
                claim = self.state.claim_booklet_request(
                    user_id,
                    document_id,
                    now_epoch=int(time.time()),
                    window_seconds=self.rate_window_seconds,
                    max_requests=batch_limit,
                    cooldown_seconds=self.same_document_cooldown_seconds,
                )
                if claim != "claimed":
                    statuses[index] = claim
                    continue
                try:
                    self.queue.put_nowait(
                        DeliveryJob(
                            user_id,
                            source_id,
                            document_id,
                            time.monotonic(),
                            source_type=source_type,
                        )
                    )
                except queue.Full:
                    statuses[index] = "full"
                    continue
                self._pending.add(key)
                statuses[index] = "queued"
                enqueued += 1

        for (source_type, source_id), status in zip(requests, statuses):
            if status in {"full", "unavailable"}:
                # Bought or requested but not queued: the retry loop picks it up.
                self.state.record_protected_media_delivery(
                    user_id, int(source_id), "failed", source_type=str(source_type or "booklet")
                )

        if any(status == "queued" for status in statuses):
            logging.info(
                "protected media batch queued user=%s requested=%s queued=%s queue_depth=%s",
                user_id,
                len(requests),
                sum(status == "queued" for status in statuses),
                self.queue.qsize(),
            )
        return statuses

    def _enqueue_source(
        self,
        user_id: int,
        source_id: int,
        source: dict | None,
        *,
        source_type: str,
    ) -> str:
        user_id = int(user_id)
        source_id = int(source_id)
        if source is None:
            return "missing"
        allowed = self._authorized_now(user_id, source)
        if allowed is not True:
            return "denied" if allowed is False else "unavailable"
        document_id = self._document_id(source)
        key = (user_id, document_id)
        with self._lock:
            if key in self._pending:
                return "duplicate"
            if self.queue.full():
                return "full"
            claim = self.state.claim_booklet_request(
                user_id,
                document_id,
                now_epoch=int(time.time()),
                window_seconds=self.rate_window_seconds,
                max_requests=self.rate_max_requests,
                cooldown_seconds=self.same_document_cooldown_seconds,
            )
            if claim != "claimed":
                return claim
            try:
                self.queue.put_nowait(
                    DeliveryJob(
                        user_id,
                        source_id,
                        document_id,
                        time.monotonic(),
                        source_type=source_type,
                    )
                )
            except queue.Full:
                return "full"
            self._pending.add(key)
        logging.info("protected media request queued source=%s queue_depth=%s", source_type, self.queue.qsize())
        return "queued"

    def _authorized_now(self, user_id: int, source: dict) -> bool | None:
        """True/False from the live check; None when nobody could answer it."""
        try:
            return bool(self.authorize(user_id, source))
        except (SiteApiError, BotApiError) as error:
            logging.warning("file permission could not be checked type=%s", type(error).__name__)
            return None

    def _source_for_job(self, job: DeliveryJob) -> dict | None:
        if job.source_type == "paid_file":
            return self.state.paid_file_asset_by_id(job.source_id)
        return self.state.protected_media_source(job.source_id)

    def _authorize_queued_job(self, job: DeliveryJob, source: dict) -> bool:
        # The request passed authorization at enqueue time. A fresh check can
        # still briefly fail on an API timeout or payment activation race.
        # Retry only; NEVER send without a successful fresh authorization.
        allowed: bool | None = False
        for attempt in range(3):
            allowed = self._authorized_now(job.user_id, source)
            if allowed:
                if attempt:
                    logging.info("protected media authorization recovered after retry source=%s", job.source_type)
                return True
            if attempt < 2:
                time.sleep(0.35 * (attempt + 1))
        if allowed is None:
            raise PermissionCheckUnavailable("file permission could not be checked")
        return False

    def _finish(self, job: DeliveryJob) -> None:
        with self._lock:
            self._pending.discard((job.user_id, job.document_id))
        self.queue.task_done()

    @staticmethod
    def _is_pdf(source: dict) -> bool:
        return (
            str(source.get("telegramMethod") or "") == "sendDocument"
            and (
                str(source.get("mimeType") or "").lower() == "application/pdf"
                or str(source.get("fileName") or "").lower().endswith(".pdf")
            )
        )

    @staticmethod
    def _document_id(source: dict) -> str:
        stable = str(source.get("fileUniqueId") or "").strip()
        if not stable:
            stable = f"{int(source.get('sourceChatId') or 0)}:{int(source.get('sourceMessageId') or 0)}"
        return "tgdoc_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32]

    def _run(self) -> None:
        while True:
            job = self.queue.get()
            if job is None:
                self.queue.task_done()
                return
            try:
                self._deliver(job)
            except Exception:
                # A locked database or a second error must not stop this worker:
                # every later file would silently stay in the queue.
                logging.exception("protected media job failed source=%s", job.source_type)
            finally:
                self._finish(job)

    def _record(self, job: DeliveryJob, status: str, *, message_id: int = 0) -> None:
        self.state.record_protected_media_delivery(
            job.user_id, job.source_id, status, message_id=message_id, source_type=job.source_type
        )

    def _tell_failure(self, job: DeliveryJob, error: Exception) -> None:
        """First and final failure only; the retries in between stay silent."""
        failures = self.state.protected_media_failure_count(
            job.user_id, job.source_id, source_type=job.source_type
        )
        if failures not in {1, MAX_DELIVERY_ATTEMPTS}:
            return
        rows = [[{"text": "🏠 خانه", "callback_data": "v1:home"}]]
        source = self._source_for_job(job) or {}
        if job.source_type == "paid_file":
            action = f"paid-file-get:{source.get('assetRef') or ''}"
        else:
            action = (
                f"booklet-resource:{source.get('courseCode') or ''}:"
                f"{int(source.get('sessionNo') or 0)}:{source.get('contentKind') or ''}"
            )
        if source and len(action) <= 61:
            rows.insert(0, [{"text": "📥 دریافت دوباره", "callback_data": f"v1:{action}"}])
        self.api.send(
            job.user_id,
            _error(_protected_delivery_failure_text(job.source_type, error)),
            {"inline_keyboard": rows},
        )

    def _deliver(self, job: DeliveryJob) -> None:
        try:
            source = self._source_for_job(job)
            if source is None or not self._authorize_queued_job(job, source):
                self._record(job, "denied")
                self._tell_denied(job, source)
                return
            result = self._send_file(job, source)
            message_id = int(result.get("message_id") or 0)
            if message_id <= 0:
                raise BotApiError("Protected media delivery returned no message identifier")
            self._record(job, "sent", message_id=message_id)
        except Exception as error:
            self._record(job, "failed")
            logging.warning(
                "protected media delivery failed source=%s type=%s source_id=%s detail=%s",
                job.source_type,
                type(error).__name__,
                job.source_id,
                str(error)[:300],
            )
            try:
                self._tell_failure(job, error)
            except BotApiError:
                pass

    def _send_file(self, job: DeliveryJob, source: dict) -> dict:
        kind = str(source.get("contentKind") or "").strip()
        if kind == "paid_file":
            if self._is_pdf(source) and self.state.is_active_dentnote_asset(
                source, expected_source_chat_id=self.original_booklet_source_chat_id
            ):
                # Only a currently indexed DentNote matching the paid asset's
                # original Telegram message is sent without forward protection.
                return self.api.send_original_booklet_pdf(
                    job.user_id, source,
                    expected_source_chat_id=self.original_booklet_source_chat_id,
                    allowed_content_kind="paid_file",
                )
            return self.api.send_protected_media(
                job.user_id,
                source,
                personalized_file_id=str(source.get("fileId") or ""),
                caption=_protected_delivery_caption(source),
            )
        if kind in {"booklet", "ai_booklet"} and self._is_pdf(source) and (
            kind == "ai_booklet" or self.original_booklet_delivery
        ):
            return self.api.send_original_booklet_pdf(
                job.user_id, source,
                expected_source_chat_id=self.original_booklet_source_chat_id,
                allowed_content_kind=kind,
            )
        if kind in _BOOKLET_CAPTION_KINDS:
            return self.api.send_protected_media(
                job.user_id, source, caption=_protected_delivery_caption(source)
            )
        return self.api.send_protected_media(job.user_id, source)

    def _tell_denied(self, job: DeliveryJob, source: dict | None) -> None:
        rows = [[{"text": "🏠 خانه", "callback_data": "v1:home"}]]
        if job.source_type == "paid_file":
            text = "خرید این فایل برای حساب تو تأیید نشد؛ فایل ارسال نشد."
        elif source is None:
            text = "این فایل دیگر در کانال جزوات نیست."
        else:
            text = "دسترسی این درس یا ترم برای حساب تو فعال نیست؛ فایل ارسال نشد."
            rows.insert(0, [{"text": "🔒 وضعیت اشتراک", "callback_data": "v1:term-subscription:7"}])
        try:
            self.api.send(job.user_id, _error(text), {"inline_keyboard": rows})
        except BotApiError:
            pass

    def close(self) -> None:
        """Stop soon; files still waiting are written down and sent after the restart."""
        waiting = 0
        while True:
            try:
                job = self.queue.get_nowait()
            except queue.Empty:
                break
            if job is not None:
                try:
                    self._record(job, "failed")
                    waiting += 1
                except Exception:
                    logging.exception("queued file could not be kept for the restart")
                self._finish(job)
            else:
                self.queue.task_done()
        if waiting:
            logging.info("protected media queue kept for restart files=%s", waiting)
        for _thread in self._threads:
            self.queue.put(None)
        for thread in self._threads:
            thread.join(timeout=5)

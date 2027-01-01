from __future__ import annotations

import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dent_bot.api import BotApiError, TelegramBotApi
from dent_bot.protected_media import ProtectedMediaDispatcher, _protected_delivery_failure_text
from dent_bot.state import BotState


class BookletDeliveryRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.state = BotState(Path(self.temp.name) / "state.sqlite3")
        with self.state._lock:
            self.state.connection.execute(
                "INSERT INTO protected_media_sources (source_chat_id,source_message_id,"
                "course_code,course_name,course_tag,term,session_no,content_kind,telegram_method,file_id)"
                " VALUES (-100,1,'endo','اندو','اندو',7,7,'ai_booklet','sendDocument','test-file')"
            )
            self.source_id = int(
                self.state.connection.execute(
                    "SELECT id FROM protected_media_sources WHERE source_message_id=1"
                ).fetchone()[0]
            )
            self.state.connection.commit()

    def tearDown(self) -> None:
        self.state.close()
        self.temp.cleanup()

    def _record_old(self, user: int, status: str) -> None:
        self.state.record_protected_media_delivery(user, self.source_id, status)
        with self.state._lock:
            self.state.connection.execute(
                "UPDATE protected_media_deliveries SET created_at=datetime('now','-10 minutes')"
                " WHERE id=(SELECT max(id) FROM protected_media_deliveries)"
            )
            self.state.connection.commit()

    def test_failed_entitled_delivery_eligible_after_backoff(self) -> None:
        self._record_old(101, "failed")
        self.assertEqual(
            self.state.failed_protected_media_candidates(),
            [(101, self.source_id, "booklet")],
        )

    def test_recent_failure_is_not_replayed_immediately(self) -> None:
        self.state.record_protected_media_delivery(102, self.source_id, "failed")
        self.assertEqual(self.state.failed_protected_media_candidates(), [])

    def test_prior_success_prevents_duplicate_delivery(self) -> None:
        self._record_old(103, "sent")
        self._record_old(103, "failed")
        self.assertEqual(self.state.failed_protected_media_candidates(), [])

    def test_recovery_attempts_are_bounded(self) -> None:
        for _ in range(12):
            self._record_old(104, "failed")
        self.assertEqual(self.state.failed_protected_media_candidates(), [])

    def test_recovery_queues_only_due_requests(self) -> None:
        self._record_old(105, "failed")
        dispatcher = object.__new__(ProtectedMediaDispatcher)
        dispatcher.state = self.state
        queued = []
        dispatcher.enqueue = lambda uid, sid: queued.append((uid, sid)) or "queued"
        result = dispatcher.retry_failed_deliveries()
        self.assertEqual(result["queued"], 1)
        self.assertEqual(queued, [(105, self.source_id)])


class ProtectedDeliveryErrorCopyTests(unittest.TestCase):
    def test_transient_telegram_upload_failure_does_not_blame_canonical_account(self) -> None:
        failure = BotApiError("Telegram HTTP/2 stream reset", transient=True)
        text = _protected_delivery_failure_text("booklet", failure)
        self.assertIn("ارتباط با تلگرام", text)
        self.assertIn("خودکار", text)
        self.assertNotIn("مشخصات کامل حساب", text)
        self.assertNotIn("HTTP/2", text)

    def test_nontransient_booklet_failure_asks_to_retry(self) -> None:
        text = _protected_delivery_failure_text("booklet", BotApiError("invalid source"))
        self.assertIn("ارسال فایل انجام نشد", text)
        self.assertNotIn("نسخهٔ شخصی", text)

    def test_paid_file_failure_retains_purchase_specific_wording(self) -> None:
        text = _protected_delivery_failure_text("paid_file", BotApiError("down", transient=True))
        self.assertIn("دوباره دریافت", text)


if __name__ == "__main__":
    unittest.main()

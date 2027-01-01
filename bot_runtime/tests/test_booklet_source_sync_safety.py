from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dent_bot.booklet_source_admin import (
    SOURCE_SYNC_FORWARD_TIMEOUT_SECONDS,
    message_needs_bot_file_id,
    register_source_metadata,
    source_sync_chat_id,
    sync_existing_source_message,
)
from dent_bot.booklet_sources import PRIVATE_SOURCE_CONTENT_KINDS
from dent_bot.state import BotState
from test_booklet_delivery import BOOKLET_CATALOG, SOURCE_CAPTION, SOURCE_CHAT_ID


class FlakyDeleteApi:
    def __init__(self, delete_failures: int) -> None:
        self.calls: list[tuple[str, dict, int]] = []
        self.delete_failures = delete_failures

    def call(self, method, payload=None, *, timeout=8):
        self.calls.append((method, dict(payload or {}), timeout))
        if method == "forwardMessage":
            return {
                "message_id": 77,
                "caption": SOURCE_CAPTION,
                "document": {
                    "file_id": "real-bot-file-id",
                    "file_unique_id": "u",
                    "file_name": "ent.pdf",
                    "mime_type": "application/pdf",
                },
            }
        if method == "deleteMessage":
            if self.delete_failures > 0:
                self.delete_failures -= 1
                raise RuntimeError("temporary delete failure")
            return True
        raise AssertionError(method)


class BookletSourceSyncSafetyTests(unittest.TestCase):
    def test_sync_chat_defaults_to_owner_and_can_be_redirected(self) -> None:
        with patch.dict(os.environ, {"DENT_BOT_SOURCE_SYNC_CHAT_ID": ""}):
            self.assertEqual(source_sync_chat_id(10), 10)
        with patch.dict(os.environ, {"DENT_BOT_SOURCE_SYNC_CHAT_ID": "-100555"}):
            self.assertEqual(source_sync_chat_id(10), -100555)
        with patch.dict(os.environ, {"DENT_BOT_SOURCE_SYNC_CHAT_ID": "not-a-number"}):
            self.assertEqual(source_sync_chat_id(10), 10)

    def test_temporary_forward_uses_long_timeout_and_delete_is_retried(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = BotState(Path(directory) / "state.sqlite3")
            api = FlakyDeleteApi(delete_failures=2)
            try:
                with patch("dent_bot.booklet_source_admin.time.sleep"):
                    count = sync_existing_source_message(
                        api=api,
                        state=state,
                        source_channel_id=SOURCE_CHAT_ID,
                        owner_id=10,
                        message_id=4,
                        catalog=BOOKLET_CATALOG,
                        allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
                    )
                self.assertGreater(count, 0)
                methods = [method for method, _payload, _timeout in api.calls]
                self.assertEqual(methods, ["forwardMessage", "deleteMessage", "deleteMessage", "deleteMessage"])
                self.assertEqual(api.calls[0][2], SOURCE_SYNC_FORWARD_TIMEOUT_SECONDS)
            finally:
                state.close()

    def test_metadata_registration_reports_missing_bot_file_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = BotState(Path(directory) / "state.sqlite3")
            try:
                count = register_source_metadata(
                    state=state,
                    source_channel_id=SOURCE_CHAT_ID,
                    message_id=4,
                    catalog=BOOKLET_CATALOG,
                    caption=SOURCE_CAPTION,
                    media_field="document",
                    file_id="",
                    file_name="ent.pdf",
                    mime_type="application/pdf",
                    allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
                )
                self.assertGreater(count, 0)
                self.assertTrue(message_needs_bot_file_id(state, SOURCE_CHAT_ID, 4))
                # A later registration with a genuine id fills it in, and an
                # empty id afterwards keeps it, so no new forward is needed.
                register_source_metadata(
                    state=state,
                    source_channel_id=SOURCE_CHAT_ID,
                    message_id=4,
                    catalog=BOOKLET_CATALOG,
                    caption=SOURCE_CAPTION,
                    media_field="document",
                    file_id="genuine",
                    file_name="ent.pdf",
                    mime_type="application/pdf",
                    allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
                )
                register_source_metadata(
                    state=state,
                    source_channel_id=SOURCE_CHAT_ID,
                    message_id=4,
                    catalog=BOOKLET_CATALOG,
                    caption=SOURCE_CAPTION,
                    media_field="document",
                    file_id="",
                    file_name="ent.pdf",
                    mime_type="application/pdf",
                    allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
                )
                self.assertFalse(message_needs_bot_file_id(state, SOURCE_CHAT_ID, 4))
            finally:
                state.close()


class SessionCaptionParsingTests(unittest.TestCase):
    def test_session_followed_by_comma_and_part(self) -> None:
        from dent_bot.booklets import parse_session_numbers

        self.assertEqual(
            parse_session_numbers("🎤 ویس جلسه هشتم، بخش دوم روش‌شناسی تحقیق ۲ - کار گروهی"),
            (8,),
        )
        self.assertEqual(parse_session_numbers("📓 جزوه جلسه ششم، بخش اول روش‌شناسی تحقیق ۲"), (6,))
        self.assertEqual(parse_session_numbers("جلسه دوازدهم, بخش اول"), (12,))

    def test_compound_ordinal_written_with_zero_width_joiner(self) -> None:
        from dent_bot.booklets import parse_session_numbers

        self.assertEqual(parse_session_numbers("🎤 ویس جلسه بیست‌وسوم دندانپزشکی تشخیصی ۳"), (23,))
        self.assertEqual(parse_session_numbers("ویس جلسه بیست و سوم"), (23,))
        self.assertEqual(parse_session_numbers("ویس جلسه بیست وسوم"), (23,))
        self.assertEqual(parse_session_numbers("جلسات اول و دوم روش تحقیق"), (1, 2))
        self.assertEqual(parse_session_numbers("جلسه اول تا"), ())


class CourseLevelProductTests(unittest.TestCase):
    CATALOG = {
        "term": 7,
        "courses": [
            {
                "courseKey": "oral-health-practical-2",
                "courseTitle": "سلامت دهان عملی ۲",
                "bookletTag": "سلامت_دهان_عملی۲",
                "bookletTagAliases": ["سلامت_دهان_عملی۲"],
                "term": 7,
                "sessions": [{"sessionNumber": 1, "title": "الف"}, {"sessionNumber": 2, "title": "ب"}],
            },
            {
                "courseKey": "orthodontics-theory-1",
                "courseTitle": "ارتودنسی نظری ۱",
                "bookletTag": "ارتو_نظری۱",
                "bookletTagAliases": ["ارتو_نظری۱", "ارتودانتیکس_نظری۱"],
                "term": 7,
                "sessions": [{"sessionNumber": n, "title": str(n)} for n in range(1, 17)],
            },
        ],
    }

    def test_dent_note_without_session_belongs_to_the_course(self) -> None:
        from dent_bot.booklets import parse_source_caption

        parsed = parse_source_caption(
            "📦 دنت‌نوت پایان‌بخش سلامت دهان عملی ۲ - ارزیابی خطر پوسیدگی\n\n"
            "📚 سلامت دهان عملی ۲\n\n#سلامت_دهان_عملی۲ #ترم۷ #دنت‌نوت #DentNote",
            self.CATALOG,
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.kinds, ("dentnote",))
        self.assertEqual(parsed.session_nos, (1,))

    def test_fast_review_is_a_separately_sold_course_product(self) -> None:
        from dent_bot.booklets import parse_source_caption, source_records_from_channel_post

        caption = (
            "⚡ مرور سریع ارتودانتیکس نظری ۱ - مجموعه جلسات ۱ تا ۸\n\n"
            "📚 ارتودانتیکس نظری ۱\n📄 ۱۷ صفحه | شامل ۸ جلسه\n\n"
            "#ارتو_نظری۱ #ترم۷ #مرور_سریع #FastReview"
        )
        parsed = parse_source_caption(caption, self.CATALOG)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.kinds, ("fast_review",))
        records = source_records_from_channel_post(
            {"caption": caption, "document": {"file_id": "f", "file_name": "x.pdf", "mime_type": "application/pdf"}},
            self.CATALOG,
            allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
        )
        self.assertTrue(records)
        self.assertEqual({item["contentKind"] for item in records}, {"fast_review"})
        no_pdf = source_records_from_channel_post(
            {"caption": caption, "audio": {"file_id": "f", "file_name": "x.m4a"}},
            self.CATALOG,
            allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
        )
        self.assertEqual(no_pdf, [])

    def test_fast_review_routes_are_stored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = BotState(Path(directory) / "state.sqlite3")
            try:
                count = register_source_metadata(
                    state=state,
                    source_channel_id=SOURCE_CHAT_ID,
                    message_id=292,
                    catalog=self.CATALOG,
                    caption="⚡ مرور سریع ارتو\n#ارتو_نظری۱ #ترم۷ #مرور_سریع",
                    media_field="document",
                    file_id="g",
                    file_unique_id="gu",
                    file_name="x.pdf",
                    mime_type="application/pdf",
                    allowed_kinds=PRIVATE_SOURCE_CONTENT_KINDS,
                )
                self.assertEqual(count, 1)
            finally:
                state.close()


if __name__ == "__main__":
    unittest.main()

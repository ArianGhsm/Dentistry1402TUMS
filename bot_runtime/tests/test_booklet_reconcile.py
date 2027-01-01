from __future__ import annotations

import unittest

from dent_bot.booklet_reconcile import (
    RETRY_UNROUTED_SECONDS,
    album_caption_overrides,
    blocking_private_unrouted,
    reconciliation_record,
    should_prune_missing_sources,
    should_reconcile,
    source_fingerprint,
    source_history_complete,
    source_media_field,
    source_requires_bot_api_hydration,
    trim_reconciliation_state,
)


class BookletReconcileTests(unittest.TestCase):
    def test_new_or_edited_media_is_reconciled_independent_of_writer(self) -> None:
        initial = source_fingerprint(
            message_id=21,
            date="2026-09-22T13:36:55+00:00",
            edit_date="",
            text="",
            file_name="voice.m4a",
            file_size=100,
            mime_type="audio/m4a",
        )
        self.assertTrue(should_reconcile(None, initial, now=1000))

        unrouted = reconciliation_record(initial, status="unrouted", now=1000)
        self.assertFalse(
            should_reconcile(unrouted, initial, now=1000 + RETRY_UNROUTED_SECONDS - 1)
        )

        edited = source_fingerprint(
            message_id=21,
            date="2026-09-22T13:36:55+00:00",
            edit_date="2026-09-22T13:41:46+00:00",
            text="#مبانی_اندودانتیکس۲ #ترم۷ ویس جلسه دوم",
            file_name="voice.m4a",
            file_size=100,
            mime_type="audio/m4a",
        )
        self.assertTrue(
            should_reconcile(unrouted, edited, now=1001)
        )

    def test_captionless_album_member_inherits_only_unique_album_caption(self) -> None:
        caption = "🎤 ویس جلسه اول روش تحقیق ۲\n#روش_تحقیق۲ #ترم۷"
        rows = [
            {"messageId": 6, "groupedId": "album-1", "text": ""},
            {"messageId": 7, "groupedId": "album-1", "text": caption},
        ]
        self.assertEqual(album_caption_overrides(rows), {6: caption})

        ambiguous = rows + [
            {"messageId": 8, "groupedId": "album-1", "text": "کپشن متفاوت"},
        ]
        self.assertEqual(album_caption_overrides(ambiguous), {})


    def test_unrouted_private_source_is_not_retried_every_minute(self) -> None:
        # Retrying unrouted posts every minute re-forwarded the same files to
        # the owner forever. They now wait 15 minutes unless the post changes.
        self.assertEqual(RETRY_UNROUTED_SECONDS, 15 * 60)
        record = reconciliation_record("fingerprint", status="unrouted", now=1000)
        self.assertEqual(record["nextRetryAt"], 1000 + 15 * 60)
        self.assertFalse(should_reconcile(record, "fingerprint", now=1060))
        self.assertFalse(should_reconcile(record, "fingerprint", now=1000 + 15 * 60 - 1))
        self.assertTrue(should_reconcile(record, "fingerprint", now=1000 + 15 * 60))
        self.assertTrue(should_reconcile(record, "edited-fingerprint", now=1001))

    def test_state_trim_keeps_every_message_still_in_the_channel(self) -> None:
        messages = {
            "c:1": {"status": "routed", "checkedAt": 10},
            "c:2": {"status": "routed", "checkedAt": 20},
            "c:3": {"status": "failed", "checkedAt": 900},
            "c:4": {"status": "failed", "checkedAt": 800},
            "c:5": {"status": "failed", "checkedAt": 700},
        }
        trimmed = trim_reconciliation_state(messages, live_keys={"c:1", "c:2"}, max_entries=3)
        self.assertEqual(set(trimmed), {"c:1", "c:2", "c:3"})
        everything_live = trim_reconciliation_state(
            messages, live_keys=set(messages), max_entries=2
        )
        self.assertEqual(set(everything_live), set(messages))

    def test_missing_source_pruning_requires_complete_private_history(self) -> None:
        self.assertTrue(source_history_complete(76, 200))
        self.assertFalse(source_history_complete(200, 200))
        self.assertTrue(should_prune_missing_sources("private", 76, 200))
        self.assertFalse(should_prune_missing_sources("private", 200, 200))
        self.assertFalse(should_prune_missing_sources("power", 76, 200))

    def test_private_unrouted_is_operationally_blocking(self) -> None:
        self.assertEqual(blocking_private_unrouted([
            {"role": "private", "unrouted": 2},
            {"role": "power", "unrouted": 9},
        ]), 2)
        self.assertEqual(blocking_private_unrouted([
            {"role": "private", "unrouted": 0},
            {"role": "power", "unrouted": 9},
        ]), 0)

    def test_source_media_filter_rejects_photo_false_positive(self) -> None:
        class PhotoMessage:
            voice = None
            audio = None
            document = None
            photo = object()

        class DocumentMessage:
            voice = None
            audio = None
            document = object()
            photo = None

        self.assertEqual(source_media_field(PhotoMessage()), "")
        self.assertEqual(source_media_field(DocumentMessage()), "document")
        self.assertFalse(source_requires_bot_api_hydration(
            "power", file_name="power.pdf", mime_type="application/pdf"
        ))
        self.assertTrue(source_requires_bot_api_hydration(
            "private", file_name="booklet.pdf", mime_type="application/pdf"
        ))
        self.assertTrue(source_requires_bot_api_hydration(
            "private", file_name="booklet.PDF", mime_type=""
        ))
        self.assertFalse(source_requires_bot_api_hydration(
            "private", file_name="voice.m4a", mime_type="audio/m4a"
        ))

    def test_reconciler_never_uses_user_facing_sync_forward(self) -> None:
        root = __import__("pathlib").Path(__file__).resolve().parents[1]
        worker = (root / "scripts" / "reconcile-booklet-source-channel.py").read_text(encoding="utf-8")
        hook = (root / "scripts" / "dent1402-booklet-post-write-hook.sh").read_text(encoding="utf-8")
        self.assertIn("register-metadata", worker)
        self.assertIn("hydrate-existing", worker)
        self.assertIn("deactivate-missing", worker)
        self.assertIn("privateUnrouted", worker)
        self.assertNotIn("pack_bot_file_id", worker)
        self.assertIn("DENT_BOT_POWER_SOURCE_CHANNEL_ID", worker)
        self.assertIn("--source-channel-id", worker)
        self.assertNotIn("sync-existing", worker)
        self.assertNotIn("forwardMessage", worker)
        self.assertIn("integrated-dent-booklet-source-reconcile.service", hook)
        self.assertIn("DENT_BOT_POWER_SOURCE_CHANNEL_ID", hook)
        self.assertNotIn("sync-existing", hook)

    def test_routed_media_is_stable_until_source_changes(self) -> None:
        fingerprint = source_fingerprint(
            message_id=20,
            date="2026-09-22T12:38:53+00:00",
            edit_date="2026-09-22T13:41:46+00:00",
            text="#سلامت_دهان_نظری۲ #ترم۷ ویس جلسه اول",
            file_name="voice.m4a",
            file_size=200,
            mime_type="audio/m4a",
        )
        routed = reconciliation_record(fingerprint, status="routed", now=2000)
        self.assertFalse(should_reconcile(routed, fingerprint, now=999999))


if __name__ == "__main__":
    unittest.main()

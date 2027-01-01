from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from dent_bot.state import BotState

CHANNEL = -100123


def record(unique_id: str, *, kind: str = "dentnote") -> dict:
    return {
        "courseCode": "pathology-practical-1", "courseName": "آسیب‌شناسی عملی ۱",
        "courseTag": "آسیب_شناسی_عملی۱", "term": 7, "sessionNo": 1, "contentKind": kind,
        "telegramMethod": "sendDocument", "fileId": f"file-{unique_id}" if unique_id else "",
        "fileUniqueId": unique_id, "fileName": f"{unique_id}.pdf",
        "mimeType": "application/pdf", "caption": "",
    }


def asset(unique_id: str, *, chat: int = CHANNEL, message: int = 172) -> dict:
    return {
        "sourcePlatform": "telegram", "sourceChatId": chat, "sourceMessageId": message,
        "telegramMethod": "sendDocument", "fileId": f"file-{unique_id}", "fileUniqueId": unique_id,
        "fileName": "note.pdf", "mimeType": "application/pdf", "fileSize": 10,
        "caption": "", "mediaLabel": "دنت‌نوت", "isPdf": True,
    }


class PaidFileFollowsReplacementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.state = BotState(root / "state.sqlite3", payment_offers_path=root / "offers.sqlite3")

    def tearDown(self):
        self.state.close()
        self.temporary.cleanup()

    def sell(self, source: dict) -> str:
        offer = self.state.create_payment_offer(
            title="دنت‌نوت", description="", amount_rials=390000, status="active", paid_file_asset=source,
        )
        return str(offer["fulfillment"]["assetRef"])

    def current(self) -> dict | None:
        source = self.state.protected_media_for_tag(
            course_tag="آسیب_شناسی_عملی۱", term=7, session_no=1, content_kind="dentnote",
        )[0]
        return self.state.paid_file_asset_for_source(source)

    def test_replaced_channel_file_keeps_its_sale(self):
        self.state.replace_protected_media_message(CHANNEL, 172, [record("old")])
        ref = self.sell(asset("old"))
        self.state.replace_protected_media_message(CHANNEL, 172, [record("new")])
        found = self.current()
        self.assertEqual((found["assetRef"], found["fileId"]), (ref, "file-new"))
        self.assertTrue(self.state.is_active_dentnote_asset(found, expected_source_chat_id=CHANNEL))

    def test_hydrated_file_keeps_its_sale(self):
        self.state.replace_protected_media_message(CHANNEL, 172, [record("old")])
        ref = self.sell(asset("old"))
        self.state.update_protected_media_file(CHANNEL, 172, file_id="file-new", file_unique_id="new")
        self.assertEqual(self.current()["assetRef"], ref)

    def test_sale_made_from_a_private_chat_follows_too(self):
        self.state.replace_protected_media_message(CHANNEL, 172, [record("old")])
        ref = self.sell(asset("old", chat=5, message=9))
        self.state.replace_protected_media_message(CHANNEL, 172, [record("new")])
        self.assertEqual(self.current()["assetRef"], ref)

    def test_other_sales_and_empty_file_ids_are_left_alone(self):
        self.state.replace_protected_media_message(CHANNEL, 172, [record("old")])
        self.state.replace_protected_media_message(CHANNEL, 200, [record("other")])
        ref = self.sell(asset("old"))
        other = self.sell(asset("other", message=200))
        self.state.replace_protected_media_message(CHANNEL, 172, [record("")])
        self.assertEqual(self.state.paid_file_asset(ref)["fileUniqueId"], "old")
        self.state.replace_protected_media_message(CHANNEL, 172, [record("new")])
        self.assertEqual(self.state.paid_file_asset(other)["fileUniqueId"], "other")

    def test_post_that_is_no_longer_sold_does_not_change_the_sale(self):
        self.state.replace_protected_media_message(CHANNEL, 172, [record("old")])
        ref = self.sell(asset("old"))
        self.state.replace_protected_media_message(CHANNEL, 172, [record("booklet", kind="booklet")])
        self.assertEqual(self.state.paid_file_asset(ref)["fileUniqueId"], "old")


if __name__ == "__main__":
    unittest.main()

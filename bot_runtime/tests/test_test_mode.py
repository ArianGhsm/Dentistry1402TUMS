from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from dent_bot.site_api import TEST_MODE_READ_ONLY_ACTIONS, SiteApiClient, SiteApiError

URL = "https://site.example.test/api/bot_api.php?action=service"


class TestModeSiteApiTests(unittest.TestCase):
    def test_mutating_actions_are_refused_before_any_network_call(self) -> None:
        with patch.dict(os.environ, {"DENT_BOT_TEST_MODE": "1"}), \
                patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            client = SiteApiClient(URL, bytes(32), platform="telegram")
            for action in (
                "createBotPayment", "createBotCartPayment", "claimNotificationDeliveries",
                "ackPaymentResultDeliveryV1", "claimPaymentResultDeliveriesV1", "setGrade",
                "startLink", "classopsDeliveryAck", "classopsSchedulerTick", "navidDailyStart",
            ):
                with self.subTest(action=action), self.assertRaises(SiteApiError) as raised:
                    client.request(action, 1)
                self.assertEqual(raised.exception.code, "TEST_MODE_READ_ONLY")

    def test_read_only_allowlist_has_no_mutating_verbs(self) -> None:
        for action in TEST_MODE_READ_ONLY_ACTIONS:
            lowered = action.lower()
            for verb in ("create", "claim", "ack", "set", "delete", "update", "start", "verify",
                         "request", "resolve", "perform", "mark", "complete", "tick", "normalize"):
                self.assertFalse(lowered.startswith(verb), action)

    def test_production_mode_is_not_read_only(self) -> None:
        with patch.dict(os.environ, {"DENT_BOT_TEST_MODE": ""}):
            self.assertFalse(SiteApiClient(URL, bytes(32), platform="telegram").read_only)


if __name__ == "__main__":
    unittest.main()

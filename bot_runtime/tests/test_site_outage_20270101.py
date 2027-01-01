"""The website is unreachable (Iran cut off): everything but buying goes on."""
from __future__ import annotations

import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from dent_bot import site_api as site_api_module
from dent_bot.account_cache import AccountCache
from dent_bot.app import DentBotApp
from dent_bot.site_api import SiteApiClient, SiteApiError, current_site_path
from dent_bot.site_memory import MAX_AGE_SECONDS, SiteMemory

from tests.test_reliability_20261227 import DOWN, LINKED, AppCase, Site, buttons, tap, text

CATALOG = {
    "contractVersion": "term7-booklet-catalog-v1", "term": 7,
    "courses": [{"courseKey": "endo", "courseTitle": "اندو", "bookletTag": "endo",
                 "sessions": [{"sessionNumber": 1, "title": "جلسه"}]}],
}


class FullSite(Site):
    def __init__(self) -> None:
        super().__init__()
        self.paid: dict[str, int] = {}
        self.closed = False

    def site_down(self):
        return self.closed

    def booklet_catalog(self, _user_id):
        if self.down:
            raise DOWN
        return CATALOG

    def payment_product_states(self, _user_id, refs):
        self.calls.append("states")
        if self.down:
            raise DOWN
        return {"states": {ref: {"successCount": self.paid.get(ref, 0)} for ref in refs}}

    def create_bot_payment(self, *_args, **_kwargs):
        self.calls.append("create")
        raise AssertionError("no payment may start during an outage")


class OutageCase(AppCase):
    def setUp(self) -> None:
        super().setUp()
        self.site = FullSite()
        self.app = self.new_app()

    def new_app(self) -> DentBotApp:
        """Also what a restart does: same database, empty memory."""
        return DentBotApp(
            self.api, self.state, owner_id=10, site_url="https://example.test",
            site_api=self.site, platform="telegram",
        )

    def cut(self) -> None:
        self.site.down = True
        self.app = self.new_app()


class WithoutWebsiteTests(OutageCase):
    def test_known_member_gets_the_menu_after_a_restart(self) -> None:
        self.app.handle(tap(20, "home"))
        self.cut()
        for update in (tap(20, "home", "b"), tap(20, "notes", "c"), tap(20, "account", "d")):
            self.app.handle(update)
            self.assertNotIn("ارتباط با سایت برقرار نشد", self.api.edited[-1][2])
        self.app.handle(text(20, "/start"))
        self.assertNotIn("ارتباط با سایت برقرار نشد", self.api.sent[-1][1])

    def test_unknown_person_is_asked_to_retry(self) -> None:
        self.cut()
        self.app.handle(tap(21, "home"))
        self.assertIn("ارتباط با سایت برقرار نشد", self.api.edited[-1][2])

    def test_booklet_permission_follows_the_last_answer(self) -> None:
        source = {"id": 1, "term": 7, "courseTag": "endo", "contentKind": "voice"}
        self.site.answer = dict(LINKED, bookletProfile={"freeSubscriptionEligible": True})
        self.assertTrue(self.app.booklet_access_allowed(20, source))
        self.site.answer = dict(LINKED, bookletProfile={"freeSubscriptionEligible": False})
        denied = self.app.booklet_access_allowed(22, source)
        self.cut()
        self.assertTrue(self.app.booklet_access_allowed(20, source))
        self.assertEqual(self.app.booklet_access_allowed(22, source), denied)
        self.assertFalse(self.app.booklet_access_allowed(23, source))

    def test_bought_file_is_delivered_and_an_unproved_one_is_not(self) -> None:
        self.state.paid_file_offer_refs = lambda _ref: ["offer-a"]
        self.site.paid = {"offer-a": 1}
        asset = {"assetRef": "asset-a", "contentKind": "paid_file"}
        self.assertTrue(self.app.protected_media_access_allowed(20, asset))
        self.site.paid = {}
        self.assertFalse(self.app.protected_media_access_allowed(22, asset))
        self.cut()
        self.assertTrue(self.app.protected_media_access_allowed(20, asset))
        with self.assertRaises(SiteApiError):
            self.app.protected_media_access_allowed(22, asset)

    def test_catalog_survives_a_restart(self) -> None:
        self.app._booklet_catalog(20)
        self.cut()
        self.assertEqual(self.app._booklet_catalog(20), CATALOG)

    def test_only_buying_is_closed(self) -> None:
        self.app.handle(tap(20, "home"))
        self.cut()
        self.site.closed = True
        for index, name in enumerate(("cart", "cart-checkout", "term-subscription-buy:7", "payment-create:x")):
            self.app.handle(tap(20, name, f"p{index}"))
            self.assertIn("خرید موقتاً ممکن نیست", self.api.edited[-1][2], name)
            self.assertIn("v1:notes", buttons(self.api.edited[-1][3]))
        self.assertNotIn("create", self.site.calls)

    def test_buying_is_open_again_when_the_website_answers(self) -> None:
        self.app.handle(tap(20, "home"))
        self.app.handle(tap(20, "cart", "x"))
        self.assertNotIn("خرید موقتاً ممکن نیست", self.api.edited[-1][2])

    def test_payment_account_check_never_uses_the_saved_copy(self) -> None:
        self.app.handle(tap(20, "home"))
        self.cut()
        with self.assertRaises(SiteApiError):
            self.app._account_snapshot(20, refresh=True)


class MemoryTests(OutageCase):
    def test_refusal_from_the_website_deletes_the_copy(self) -> None:
        cache = AccountCache(memory=self.app._site_memory)
        cache.get(20, lambda _u: dict(LINKED))
        cache.pop(20)
        cache.get(20, lambda _u: {"linked": False})
        self.assertIsNone(self.app._site_memory.account(20))

    def test_a_refusal_is_never_replaced_by_the_copy(self) -> None:
        cache = AccountCache(memory=self.app._site_memory)
        cache.get(20, lambda _u: dict(LINKED))
        cache.pop(20)

        def refused(_user_id):
            raise SiteApiError("نه", code="FORBIDDEN", status=403)

        with self.assertRaises(SiteApiError):
            cache.get(20, refused, offline_ok=True)

    def test_copy_expires(self) -> None:
        now = [1000.0]
        memory = SiteMemory(self.state, clock=lambda: now[0])
        memory.save_account(20, dict(LINKED))
        now[0] += MAX_AGE_SECONDS + 1
        self.assertIsNone(memory.account(20))


class SitePathTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / "path"
        patcher = mock.patch.object(site_api_module, "SITE_PATH_FILE", str(self.file))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_only_clear_and_recent_values(self) -> None:
        self.assertEqual(current_site_path(), "direct")
        for value, expected in (("18423", "18423"), ("closed", "closed"), ("direct", "direct"), ("x;1", "direct"), ("80", "direct")):
            self.file.write_text(value + "\n")
            self.assertEqual(current_site_path(), expected)
        self.file.write_text("closed")
        os.utime(self.file, (time.time() - 600,) * 2)
        self.assertEqual(current_site_path(), "direct")

    def test_closed_path_fails_at_once_as_unavailable(self) -> None:
        self.file.write_text("closed")
        client = SiteApiClient("https://example.test/api", b"x" * 32, platform="telegram", keep_alive=True)
        began = time.monotonic()
        with self.assertRaises(SiteApiError) as caught:
            client.account(1)
        self.assertEqual(caught.exception.code, "SITE_UNAVAILABLE")
        self.assertLess(time.monotonic() - began, 1)
        self.assertTrue(client.site_down())

    def test_tunnel_port_is_used_with_the_website_name(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            self.file.write_text(str(port))
            pool = site_api_module._KeepAlivePool("https://example.test/api")
            connection = pool._new_connection(3)
            with mock.patch.object(pool._context, "wrap_socket", side_effect=lambda raw, **kw: (raw, kw)) as wrap:
                connection.connect()
            self.assertEqual(wrap.call_args.kwargs["server_hostname"], "example.test")
            connection.sock[0].close()
            self.assertEqual(connection.site_path, str(port))


if __name__ == "__main__":
    unittest.main()

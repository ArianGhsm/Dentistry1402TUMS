"""Regressions found in the full review of 2026-12-27 (each was reproduced first)."""
from __future__ import annotations

import logging
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from dent_bot import runtime
from dent_bot.account_cache import AccountCache
from dent_bot.api import BotApiError
from dent_bot.app import DentBotApp
from dent_bot.booklet_app_workflows import _upcoming_exam_lines
from dent_bot.cart import cart_item_key
from dent_bot.classops_runtime import dispatch_classops_delivery_batch
from dent_bot.classops_ui import _back_action, filtered_screen
from dent_bot.daily_content_digest import split_long_message
from dent_bot.protected_media import ProtectedMediaDispatcher
from dent_bot.site_api import SiteApiError
from dent_bot.state import MAX_DELIVERY_ATTEMPTS, BotState
from dent_bot.subscriptions import billing_period_label, owner_moment_iso, parse_jalali_date

LINKED = {
    "success": True, "linked": True, "authComplete": True,
    "user": {"studentNumber": "40211272010", "name": "دانشجوی تست", "cohortKey": "dentistry-1402"},
    "identity": {}, "onboardingProfile": {},
}
DOWN = SiteApiError("ارتباط برقرار نشد.", code="SITE_UNAVAILABLE", status=0)


class Api:
    def __init__(self) -> None:
        self.sent: list[tuple] = []
        self.edited: list[tuple] = []
        self.files: list[tuple] = []
        self.fail: Exception | None = None

    def send(self, chat_id, text, keyboard=None):
        if self.fail is not None:
            raise self.fail
        self.sent.append((chat_id, str(text), keyboard))
        return {"message_id": len(self.sent)}

    def edit(self, chat_id, message_id, text, keyboard=None):
        self.edited.append((chat_id, message_id, str(text), keyboard))
        return {"message_id": message_id}

    def answer_callback(self, *_args, **_kwargs):
        return True

    def remove_reply_keyboard(self, *_args, **_kwargs):
        return {}

    def send_protected_media(self, user_id, source, **_kwargs):
        self.files.append((user_id, int(source["id"]), source.get("contentKind")))
        return {"message_id": 700 + len(self.files)}


class Site:
    def __init__(self) -> None:
        self.down = False
        self.calls: list[str] = []
        self.answer = dict(LINKED)

    def account(self, _user_id):
        self.calls.append("account")
        if self.down:
            raise DOWN
        return dict(self.answer)

    def request(self, action, _user_id, **_fields):
        self.calls.append(action)
        raise DOWN


def tap(user_id: int, data: str, update_id: str = "cb") -> dict:
    return {"callback_query": {
        "id": update_id, "from": {"id": user_id}, "data": f"v1:{data}",
        "message": {"message_id": 5, "chat": {"id": user_id, "type": "private"}},
    }}


def text(user_id: int, value: str) -> dict:
    return {"message": {
        "message_id": 6, "from": {"id": user_id}, "text": value,
        "chat": {"id": user_id, "type": "private"},
    }}


def buttons(markup: dict | None) -> list[str]:
    return [
        str(item.get("callback_data") or item.get("url") or "")
        for row in dict(markup or {}).get("inline_keyboard", []) for item in row
    ]


class AppCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.state = BotState(root / "state.sqlite3", payment_offers_path=root / "pay.sqlite3")
        self.addCleanup(self.state.close)
        self.api, self.site = Api(), Site()
        self.app = DentBotApp(
            self.api, self.state, owner_id=10, site_url="https://example.test",
            site_api=self.site, platform="telegram",
        )
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)


class AccountCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1000.0
        self.cache = AccountCache(clock=lambda: self.now)
        self.calls = 0

    def load(self, _user_id):
        self.calls += 1
        return dict(LINKED, n=self.calls)

    def test_fresh_answer_is_reused_and_an_older_one_is_renewed_behind_the_tap(self) -> None:
        self.assertEqual(self.cache.get(1, self.load)["n"], 1)
        self.now += 10
        self.assertEqual(self.cache.get(1, self.load)["n"], 1)
        self.now += 60
        self.assertEqual(self.cache.get(1, self.load)["n"], 1)
        for _ in range(200):
            if self.calls == 2 and self.cache.get(1, self.load)["n"] == 2:
                break
            time.sleep(0.01)
        self.assertEqual(self.cache.get(1, self.load)["n"], 2)

    def test_incomplete_accounts_are_not_kept(self) -> None:
        self.cache.get(1, lambda _u: {"linked": False})
        self.now += 6
        self.assertTrue(self.cache.get(1, self.load)["linked"])

    def test_outage_keeps_known_members_in_but_never_a_refresh(self) -> None:
        self.cache.get(1, self.load)
        self.now += 600

        def down(_user_id):
            raise DOWN

        self.assertEqual(self.cache.get(1, down)["n"], 1)
        with self.assertRaises(SiteApiError):
            self.cache.get(1, down, refresh=True)
        with self.assertRaises(SiteApiError):
            self.cache.get(1, down, max_age=30)
        self.now += 600
        with self.assertRaises(SiteApiError):
            self.cache.get(1, down)

    def test_answer_that_predates_a_change_is_dropped(self) -> None:
        def load_while_account_changes(_user_id):
            self.cache.pop(1)
            return {"linked": False}

        self.cache.get(1, load_while_account_changes)
        self.assertTrue(self.cache.get(1, self.load)["linked"])

    def test_simultaneous_readers_share_one_request(self) -> None:
        release = threading.Event()

        def slow(_user_id):
            self.calls += 1
            release.wait(2)
            return dict(LINKED)

        threads = [threading.Thread(target=self.cache.get, args=(1, slow)) for _ in range(4)]
        for thread in threads:
            thread.start()
        time.sleep(0.05)
        release.set()
        for thread in threads:
            thread.join(2)
        self.assertEqual(self.calls, 1)


class DialogTests(AppCase):
    def _policy_price(self) -> int:
        return int(self.state.term_access_policy(7)["monthlyPriceRials"])

    def test_cancel_really_ends_a_price_prompt(self) -> None:
        before = self._policy_price()
        self.app.handle(tap(10, "term-subscription-price:7"))
        self.assertEqual(self.state.dialog(10)["kind"], "term-subscription-price")
        self.app.handle(tap(10, "term-subscription-settings:7"))
        self.assertIsNone(self.state.dialog(10))
        self.app.handle(text(10, "200000"))
        self.assertEqual(self._policy_price(), before)

    def test_a_sentence_is_never_a_price(self) -> None:
        before = self._policy_price()
        self.app.handle(tap(10, "term-subscription-price:7"))
        self.app.handle(text(10, "جلسه فردا ساعت 1200"))
        self.assertEqual(self._policy_price(), before)
        self.app.handle(text(10, "۱۶۰٬۰۰۰ تومان"))
        self.assertEqual(self._policy_price(), 1_600_000)

    def test_a_step_button_keeps_its_own_flow(self) -> None:
        self.app.handle(tap(10, "payment-offer-new"))
        self.app.handle(text(10, "کلاس رفع اشکال"))
        self.app.handle(tap(10, "payment-offer-amount:50000"))
        dialog = self.state.dialog(10)
        self.assertEqual((dialog["kind"], dialog["step"]), ("payment-offer", "audience"))

    def test_sign_up_progress_survives_buttons_and_commands(self) -> None:
        self.site.answer = {"linked": False}
        self.state.start_dialog(20, "class-auth-v1", "student-number", {})
        self.app.handle(tap(20, "home"))
        self.app.handle(text(20, "/menu"))
        self.assertEqual(self.state.dialog(20)["kind"], "class-auth-v1")

    def test_account_linked_on_the_website_leaves_the_login_screen(self) -> None:
        self.state.start_dialog(20, "class-auth-v1", "method", {})
        self.app.handle(tap(20, "home"))
        self.assertIsNone(self.state.dialog(20))
        self.assertIn("v1:notes", buttons(self.api.edited[-1][3]))


class NoSilentTapTests(AppCase):
    def test_outage_offers_a_retry_and_not_the_sign_up_menu(self) -> None:
        self.site.down = True
        self.app.handle(tap(20, "home"))
        shown = self.api.edited[-1]
        self.assertIn("ارتباط با سایت برقرار نشد", shown[2])
        self.assertIn("v1:home", buttons(shown[3]))

    def test_a_failing_screen_answers_with_the_same_button(self) -> None:
        self.app.handle(tap(20, "home"))
        self.app._dynamic_screen_core = lambda *_a, **_k: (_ for _ in ()).throw(DOWN)
        self.app.handle(tap(20, "grades"))
        self.assertIn("v1:grades", buttons(self.api.edited[-1][3]))
        # A retry button must not repeat something that changes data.
        self.app.handle(tap(20, "term-subscription-buy:7"))
        self.assertNotIn("v1:term-subscription-buy:7", buttons(self.api.edited[-1][3]))

    def test_unexpected_error_still_gets_an_answer(self) -> None:
        self.app._message_core = lambda _message: (_ for _ in ()).throw(ValueError("x"))
        self.app.handle(text(20, "سلام"))
        self.assertIn("یک بار دیگر امتحان کن", self.api.sent[-1][1])

    def test_a_quick_second_tap_does_not_cancel_a_change(self) -> None:
        done: list[str] = []
        self.app._dynamic_screen = lambda name, *_a, **_k: done.append(name) or self.app._screen("home", 20)
        old = self.app._claim_interaction(20)
        self.app._claim_interaction(20)
        self.app._callback_core(tap(20, "cart-clear:1")["callback_query"], interaction_version=old)
        self.app._callback_core(tap(20, "grades")["callback_query"], interaction_version=old)
        self.assertEqual(done, ["cart-clear:1"])


    def test_double_tap_on_one_button_is_one_order(self) -> None:
        done: list[str] = []
        self.app._dynamic_screen = lambda name, *_a, **_k: done.append(name) or self.app._screen("home", 20)
        self.app.handle(tap(20, "payment-create:offer_x", "a"))
        self.app.handle(tap(20, "payment-create:offer_x", "b"))
        self.app.handle(tap(20, "payment-create:offer_y", "c"))
        self.assertEqual(done, ["payment-create:offer_x", "payment-create:offer_y"])
        self.app._taps.clear()
        self.app.handle(tap(20, "payment-create:offer_x", "d"))
        self.assertEqual(len(done), 3)


def booklet_source(state: BotState, message_id: int = 1, kind: str = "power") -> int:
    with state._lock:
        cursor = state.connection.execute(
            "INSERT INTO protected_media_sources (source_chat_id,source_message_id,course_code,course_name,"
            "course_tag,term,session_no,content_kind,telegram_method,file_id,file_unique_id)"
            " VALUES (-100,?,'endo','اندو','اندو',7,7,?,'sendDocument','file',?)",
            (message_id, kind, f"unique-{message_id}"),
        )
        state.connection.commit()
    return int(cursor.lastrowid)


class DeliveryTests(AppCase):
    def dispatcher(self, authorize) -> ProtectedMediaDispatcher:
        dispatcher = ProtectedMediaDispatcher(
            api=self.api, state=self.state, authorize=authorize, same_document_cooldown_seconds=1
        )
        self.addCleanup(dispatcher.close)
        return dispatcher

    def rows(self) -> list[tuple]:
        return self.state.connection.execute(
            "SELECT source_id,status,source_type FROM protected_media_deliveries ORDER BY id"
        ).fetchall()

    def test_website_timeout_is_not_a_refusal(self) -> None:
        source = booklet_source(self.state)

        def unanswered(_user, _source):
            raise DOWN

        self.assertEqual(self.dispatcher(unanswered).enqueue(20, source), "unavailable")

    def test_unanswered_check_in_the_queue_stays_due(self) -> None:
        source = booklet_source(self.state)
        answers = iter([True])

        def once(_user, _source):
            try:
                return next(answers)
            except StopIteration:
                raise DOWN from None

        dispatcher = self.dispatcher(once)
        self.assertEqual(dispatcher.enqueue(20, source), "queued")
        dispatcher.queue.join()
        self.assertEqual(self.rows(), [(source, "failed", "booklet")])
        self.assertIn("خودش دوباره تلاش می‌کند", self.api.sent[-1][1])

    def test_only_first_and_last_failure_are_told(self) -> None:
        source = booklet_source(self.state)
        self.api.send_protected_media = lambda *_a, **_k: (_ for _ in ()).throw(BotApiError("bad file"))
        dispatcher = self.dispatcher(lambda *_a: True)
        for _ in range(MAX_DELIVERY_ATTEMPTS):
            with self.state._lock:
                self.state.connection.execute("DELETE FROM booklet_request_events")
                self.state.connection.commit()
            self.assertEqual(dispatcher.enqueue(20, source), "queued")
            dispatcher.queue.join()
        self.assertEqual(len(self.rows()), MAX_DELIVERY_ATTEMPTS)
        self.assertEqual(len(self.api.sent), 2)
        self.assertIn("v1:booklet-resource:endo:7:power", buttons(self.api.sent[0][2]))

    def test_locked_database_does_not_stop_the_worker(self) -> None:
        first, second = booklet_source(self.state, 1), booklet_source(self.state, 2)
        dispatcher = self.dispatcher(lambda *_a: True)
        record = self.state.record_protected_media_delivery
        broken = iter([1, 1])

        def flaky(*args, **kwargs):
            if next(broken, None):
                raise sqlite3.OperationalError("database is locked")
            return record(*args, **kwargs)

        self.state.record_protected_media_delivery = flaky
        dispatcher.enqueue(20, first)
        dispatcher.queue.join()
        dispatcher.enqueue(20, second)
        dispatcher.queue.join()
        self.assertEqual([item[1] for item in self.api.files], [first, second])
        self.assertFalse(dispatcher._pending)

    def test_files_waiting_at_a_restart_are_kept(self) -> None:
        gate = threading.Event()
        first, second = booklet_source(self.state, 1), booklet_source(self.state, 2)
        send = self.api.send_protected_media

        def slow(*args, **kwargs):
            gate.wait(3)
            return send(*args, **kwargs)

        self.api.send_protected_media = slow
        dispatcher = ProtectedMediaDispatcher(api=self.api, state=self.state, authorize=lambda *_a: True)
        dispatcher.enqueue(20, first)
        time.sleep(0.05)
        dispatcher.enqueue(20, second)
        threading.Timer(0.1, gate.set).start()
        dispatcher.close()
        self.assertEqual(sorted(self.rows()), sorted([(second, "failed", "booklet"), (first, "sent", "booklet")]))

    def test_retry_uses_the_table_the_file_came_from(self) -> None:
        source = booklet_source(self.state)
        with self.state._lock:
            self.state.connection.executemany(
                "INSERT INTO protected_media_deliveries(user_id,source_id,status,source_type,created_at) "
                "VALUES(?,?,'failed',?,datetime('now','-1 hour'))",
                [(20, source, "paid_file"), (21, source, "booklet"), (22, source, "unknown")],
            )
            self.state.connection.commit()
        self.assertEqual(
            sorted(self.state.failed_protected_media_candidates()),
            [(20, source, "paid_file"), (21, source, "booklet")],
        )

    def test_expired_permissions_do_not_block_the_retry_queue(self) -> None:
        source = booklet_source(self.state)
        with self.state._lock:
            self.state.connection.executemany(
                "INSERT INTO protected_media_deliveries(user_id,source_id,status,source_type,created_at) "
                "VALUES(?,?,'failed','booklet',datetime('now','-2 hours'))",
                [(user, source) for user in range(1, 22)],
            )
            self.state.connection.commit()
        dispatcher = self.dispatcher(lambda user, _source: user == 21)
        self.assertEqual(dispatcher.retry_failed_deliveries()["queued"], 0)
        self.assertEqual(dispatcher.retry_failed_deliveries()["queued"], 1)

    def test_one_live_check_serves_a_whole_package(self) -> None:
        sources = [booklet_source(self.state, number, "booklet") for number in range(1, 13)]
        self.site.answer = dict(LINKED, bookletProfile={"freeSubscriptionEligible": True})
        dispatcher = self.dispatcher(self.app.protected_media_access_allowed)
        self.assertEqual(
            dispatcher.enqueue_batch(20, [("booklet", source) for source in sources]), ["queued"] * 12
        )
        dispatcher.queue.join()
        self.assertEqual(len(self.api.files), 12)
        self.assertEqual(self.site.calls.count("account"), 1)
        # A single later request still asks the website again.
        self.app._account_cache._entries[20] = (time.monotonic() - 40, dict(LINKED))
        self.assertTrue(self.app.booklet_access_allowed(20, self.state.protected_media_source(sources[0])))
        self.assertEqual(self.site.calls.count("account"), 2)


class MigrationTests(unittest.TestCase):
    def test_old_delivery_table_is_extended_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.sqlite3"
            old = sqlite3.connect(path)
            old.execute(
                "CREATE TABLE protected_media_deliveries (id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,"
                "source_id INTEGER NOT NULL,status TEXT NOT NULL,message_id INTEGER NOT NULL DEFAULT 0,"
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            old.execute("INSERT INTO protected_media_deliveries(user_id,source_id,status) VALUES(1,2,'sent')")
            old.commit()
            old.close()
            for _ in range(2):
                state = BotState(path)
                self.assertEqual(
                    state.connection.execute(
                        "SELECT user_id,source_id,status,source_type FROM protected_media_deliveries"
                    ).fetchall(),
                    [(1, 2, "sent", "booklet")],
                )
                # The previous release (after a rollback) still writes its own way.
                state.connection.execute(
                    "INSERT INTO protected_media_deliveries(user_id,source_id,status,message_id) VALUES(9,9,'sent',1)"
                )
                state.connection.rollback()
                state.close()


class PaymentTests(AppCase):
    TOKEN = "q" * 24

    def test_gateway_button_returns_while_the_order_is_open(self) -> None:
        self.app._payment_ready_screen(
            20, {"orderToken": self.TOKEN, "redirectUrl": "https://pay.example/start", "amountRials": 390000}
        )
        self.site.payment_status = lambda _u, _t: {"status": "pending", "amountRials": 390000}
        self.app.handle(tap(20, f"payment-status:{self.TOKEN}"))
        self.assertIn("https://pay.example/start", buttons(self.api.edited[-1][3]))
        self.assertEqual(self.state.payment_link(self.TOKEN, 21), "")
        with self.state._lock:
            self.state.connection.execute("UPDATE payment_links SET created_at=created_at-1000")
            self.state.connection.commit()
        self.assertEqual(self.state.payment_link(self.TOKEN, 20), "")

    def _checkout(self, platform: str, age_minutes: int) -> None:
        item = {"kind": "offer", "offerRef": "offer_pending_abcdefghijklmnop"}
        self.state.record_commerce_cart_checkout(
            request_id="p" * 64, order_token=self.TOKEN, platform=platform, platform_user_id=20,
            subject_key="s1", student_number="40211272010", display_name="تست",
            items=[{"itemKey": cart_item_key(item), **item, "title": "محصول", "amountRials": 500000, "fulfillment": {}}],
            subtotal_rials=500000, discount_code="", discount_amount_rials=0, amount_rials=500000,
        )
        created = (datetime.now(timezone.utc) - timedelta(minutes=age_minutes)).strftime("%Y-%m-%d %H:%M:%S")
        with self.state._lock:
            self.state.payment_connection.execute("UPDATE commerce_cart_checkouts SET created_at=?", (created,))
            self.state.payment_connection.commit()

    def test_cart_is_locked_for_an_hour_and_not_forever(self) -> None:
        def unanswered(_user, _token):
            raise SiteApiError("پیدا نشد", code="PAYMENT_ORDER_NOT_FOUND", status=404)

        self.site.payment_status = unanswered
        self._checkout("telegram", 5)
        self.assertIsNotNone(self.app._cart_mutation_blocker(20, "s1"))
        with self.state._lock:
            self.state.payment_connection.execute(
                "UPDATE commerce_cart_checkouts SET created_at=datetime('now','-2 hours')"
            )
            self.state.payment_connection.commit()
        self.assertIsNone(self.app._cart_mutation_blocker(20, "s1"))

    def test_order_of_the_other_messenger_is_named_not_queried(self) -> None:
        self.site.payment_status = lambda *_a: self.fail("only its own bot may ask")
        self._checkout("bale", 5)
        self.assertIn("ربات بله", self.app._cart_mutation_blocker(20, "s1").text)

    def test_expiry_dates_are_accepted_the_way_people_type_them(self) -> None:
        for value in ("۱۴۰۵/۰۸/۳۰", "1405/8/30", "1405-08-30", "۱۴۰۵.۸.۳۰"):
            self.assertEqual(parse_jalali_date(value), (1405, 8, 30))
        self.assertEqual(billing_period_label("term7-1405-10"), "دی ۱۴۰۵")


class PaidCartReplayTests(unittest.TestCase):
    def test_result_offered_again_does_not_queue_the_files_again(self) -> None:
        queued: list = []

        class State:
            marks: dict = {}

            def commerce_cart_checkout_by_order(self, _token):
                return {"platform": "telegram", "platformUserId": 20, "amountRials": 5}

            def ai_booklet_checkout_by_order(self, _token):
                return None

            def term_subscription_checkout_by_order(self, _token):
                return None

            def activate_commerce_cart_checkout(self, **_kwargs):
                return {"items": [{"itemKey": "k", "kind": "ai_booklet", "courseTag": "t", "term": 7, "sessionNo": 1}]}

            def protected_media_for_tag(self, **_kwargs):
                return [{"id": 1}, {"id": 2}]

            def commerce_cart_fulfillments(self, _token):
                return self.marks

            def mark_commerce_cart_fulfillment(self, _token, key, *, kind, status, detail=None):
                self.marks[key] = {"kind": kind, "status": status}

            def has_notification_delivery(self, _receipt):
                return False

            def mark_notification_delivery(self, _receipt):
                pass

        class PaidSite:
            def claim_payment_result_deliveries(self, _owner, limit):
                return {"deliveries": [{"deliveryId": "d", "chatId": "20", "platform": "telegram", "order": {
                    "orderToken": "q" * 24, "status": "success", "verifiedAt": "x", "amountRials": 5,
                }}]}

            def ack_payment_result_deliveries(self, *_args):
                return {}

        dispatcher = SimpleNamespace(enqueue_batch=lambda _u, jobs: queued.extend(jobs) or ["queued"] * len(jobs))
        api, state = Api(), State()
        for _ in range(2):
            runtime.dispatch_payment_result_batch(
                settings=SimpleNamespace(platform="telegram", owner_id=10, payment_result_push_enabled=True),
                api=api, state=state, site_api=PaidSite(), media_dispatcher=dispatcher,
            )
        self.assertEqual(queued, [("booklet", 1), ("booklet", 2)])
        self.assertIn("v1:cart-deliver:" + "q" * 24, buttons(api.sent[-1][2]))


class BackgroundTests(AppCase):
    settings = SimpleNamespace(platform="telegram", owner_id=10)

    def test_one_broken_job_does_not_end_the_others(self) -> None:
        stop, runs = threading.Event(), []

        def broken(**_kwargs):
            runs.append("broken")
            raise sqlite3.OperationalError("database is locked")

        def healthy(**_kwargs):
            runs.append("healthy")
            stop.set()
            return "disabled"

        originals = (runtime.dispatch_notification_batch, runtime.dispatch_theory_channel_digest)
        self.addCleanup(setattr, runtime, "dispatch_notification_batch", originals[0])
        self.addCleanup(setattr, runtime, "dispatch_theory_channel_digest", originals[1])
        runtime.dispatch_notification_batch = broken
        runtime.dispatch_theory_channel_digest = healthy
        runtime._run_background_tasks_core(
            settings=self.settings, api=self.api, state=self.state, site_api=self.site,
            platform_name="test", stop_event=stop,
        )
        self.assertEqual(runs, ["broken", "healthy"])

    def _digest(self, error: Exception | None) -> dict:
        self.site.booklet_catalog = lambda _u: {"courses": []}
        self.site.payment_directory = lambda _u, limit: self.site.calls.append("directory") or {
            "items": [{"platformUserId": "111", "cohortKey": "dentistry-1402"}]
        }
        self.api.fail = error
        return runtime.dispatch_daily_content_digest(
            settings=self.settings, api=self.api, state=self.state, site_api=self.site,
            now=datetime(2026, 9, 23, 18, 35, tzinfo=timezone.utc),
        )

    def test_blocked_recipient_is_tried_once_a_night(self) -> None:
        self.assertEqual(self._digest(BotApiError("Forbidden: bot was blocked"))["failed"], 1)
        self.assertEqual(self._digest(None)["status"], "already-done")
        self.assertEqual(self.site.calls.count("directory"), 1)

    def test_network_trouble_is_retried_three_times(self) -> None:
        for _ in range(3):
            self.assertEqual(self._digest(BotApiError("reset", transient=True))["failed"], 1)
        self.assertEqual(self._digest(None)["sent"], 0)

    def test_long_report_is_split_between_lines(self) -> None:
        parts = split_long_message("\n".join(f"<b>سطر {n}</b>" + "x" * 60 for n in range(200)))
        self.assertTrue(len(parts) > 1 and all(len(part) <= 3900 for part in parts))
        self.assertTrue(all(part.count("<b>") == part.count("</b>") for part in parts))

    def test_group_message_already_sent_is_never_reported_failed(self) -> None:
        import os
        from unittest.mock import patch

        acks: list[bool] = []

        class ClassSite:
            def request(self, action, _user, **fields):
                if action == "classopsDeliveryClaim":
                    return {"deliveries": [{
                        "intentId": "cdi_1", "message": {"title": "عنوان"},
                        "destination": {"platform": "telegram", "bindingRef": "class_group"},
                    }]}
                acks.append(fields["delivered"])
                raise DOWN

        with patch.dict(os.environ, {
            "DENT_CLASSOPS_TELEGRAM_ENABLED": "1", "DENT_CLASSOPS_TELEGRAM_CLASS_GROUP_ID": "-5",
        }):
            dispatch_classops_delivery_batch(
                settings=self.settings, api=self.api, state=self.state, site_api=ClassSite()
            )
        self.assertEqual(acks, [True])
        self.assertEqual(len(self.api.sent), 1)


class PlainScreensTests(AppCase):
    def test_sms_code_can_be_sent_again(self) -> None:
        asked: list[str] = []
        self.site.answer = {"linked": False}
        self.site.start_class_auth_otp = lambda _u, student_number, platform_profile: asked.append(student_number) or {
            "challengeRef": f"c{len(asked)}", "phoneMasked": "0912***",
        }
        self.state.start_dialog(20, "class-auth-v1", "student-number", {})
        self.app.handle(text(20, "۴۰۲۱۱۲۷۲۰۱۰"))
        self.app.handle(text(20, "ارسال مجدد کد"))
        self.assertEqual(asked, ["40211272010"] * 2)
        self.assertEqual(self.state.dialog(20)["payload"]["challengeRef"], "c2")
        self.assertIn("کد تازه ارسال شد", self.api.sent[-1][1])

    def test_button_from_an_old_message_opens_the_current_menu(self) -> None:
        self.app.handle(tap(20, "some-retired-button"))
        self.assertIn("v1:class-operations", buttons(self.api.edited[-1][3]))

    def test_owner_types_persian_dates(self) -> None:
        self.assertEqual(owner_moment_iso("۱۴۰۵/۱۰/۲۰ ۱۸:۳۰"), "2027-01-10T18:30:00+03:30")
        self.assertEqual(owner_moment_iso("1405/10/20", end_of_day=True), "2027-01-10T23:59:00+03:30")
        self.assertEqual(owner_moment_iso("2026-09-01T12:00:00+03:30"), "2026-09-01T12:00:00+03:30")
        with self.assertRaises(ValueError):
            owner_moment_iso("۱۴۰۵/۱۰/۲۰ ۲۵:۰۰")

    def test_past_exam_dates_are_not_advertised(self) -> None:
        self.assertIn("پاتولوژی", _upcoming_exam_lines(date(2026, 11, 2)))
        self.assertNotIn("اندو", _upcoming_exam_lines(date(2026, 11, 2)))
        self.assertEqual(_upcoming_exam_lines(date(2026, 12, 27)), "")

    def test_removing_a_cart_item_keeps_one_added_meanwhile(self) -> None:
        first = {"kind": "offer", "offerRef": "offer_first_abcdefghijklmnop"}
        second = {"kind": "offer", "offerRef": "offer_second_abcdefghijklmno"}
        self.state.commerce_cart_add(subject_key="s1", student_number="40211272010", display_name="", item=first)
        read = self.state.commerce_cart
        reads: list[int] = []

        def read_then_other_bot_adds(key):
            cart = read(key)
            reads.append(1)
            if len(reads) == 1:
                self.state.commerce_cart = read
                self.state.commerce_cart_add(
                    subject_key="s1", student_number="40211272010", display_name="", item=second
                )
                self.state.commerce_cart = read_then_other_bot_adds
            return cart

        self.state.commerce_cart = read_then_other_bot_adds
        self.state.commerce_cart_remove("s1", cart_item_key(first))
        self.assertEqual([item["offerRef"] for item in read("s1")["items"]], [second["offerRef"]])


class ClassListTests(unittest.TestCase):
    def test_upcoming_first_without_cancelled_and_all_day_items_have_a_date(self) -> None:
        day = lambda offset: (datetime.now(timezone.utc) + timedelta(days=offset)).isoformat()
        items = [
            {"id": "cop_old", "type": "exam", "title": "قدیمی", "timing": {"startsAt": day(-40)}},
            {"id": "cop_far", "type": "exam", "title": "دورتر", "timing": {"startsAt": day(20)}},
            {"id": "cop_day", "type": "exam", "title": "تمام‌روز", "timing": {"localDate": day(5)[:10]}},
            {"id": "cop_no", "type": "exam", "title": "لغوشده", "status": "cancelled", "timing": {"startsAt": day(1)}},
        ]
        screen = filtered_screen(items, "exams")
        order = [value.split(":")[3] for value in buttons(screen.keyboard) if "cop_" in value]
        self.assertEqual(order, ["cop_day", "cop_far", "cop_old"])
        self.assertNotIn("<code>—</code>", str(screen.text))

    def test_event_detail_goes_back_to_events(self) -> None:
        items = [{"id": "cop_e", "type": "event", "title": "رویداد", "timing": {}}]
        token = buttons(filtered_screen(items, "events").keyboard)[0].rsplit(":", 1)[-1]
        self.assertEqual(_back_action(token)[0], "c3:l:events")


if __name__ == "__main__":
    unittest.main()

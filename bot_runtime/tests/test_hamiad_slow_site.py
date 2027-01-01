"""The university needs about fifteen seconds; the bot must not wait for it."""
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dent_bot.app import DentBotApp
from dent_bot.classops_shell import hamiad_assignment_screen, hamiad_courses_screen, hamiad_tasks_screen
from dent_bot.hamiad_center import hamiad_center
from dent_bot.site_api import SiteApiClient, SiteApiError
from dent_bot.state import BotState

OWNER = 10


def dashboard(**extra):
    return {
        "connected": True, "resources": 3, "stale": False, "partial": False,
        "checkedAt": datetime.now(timezone.utc).isoformat(),
        "courses": [
            {"id": 7772, "title": "دندانپزشکی تشخیصی 3 - نازنین مهدوی - ترم14051 - کدگروه465370",
             "resourceCount": 3, "assignmentCount": 1},
            {"id": 8620, "title": "بیماریهای دهان - شیوا شیرازیان - ترم14051 - کدگروه462077",
             "resourceCount": 0, "assignmentCount": 0},
        ],
        "assignments": [{
            "id": 719486, "courseId": 7772, "title": "DDx & Tx plan", "courseTitle": "دندانپزشکی تشخیصی 3",
            "submissionStatus": "برای تصحیح تحویل داده شده است", "submissionWindowStatus": "closed",
            "deadlineAt": "2026-12-11T00:00:00+03:30", "deadlineText": "جمعه", "fields": {"a": "b"},
        }],
        **extra,
    }


class Site:
    def __init__(self):
        self.gate = threading.Event()
        self.calls = []
        self.error = None

    def account(self, uid):
        return {"linked": True, "authComplete": True, "success": True, "user": {}, "onboardingProfile": {}}

    def request(self, action, uid, **fields):
        self.calls.append(action)
        if action.startswith("hamiad"):
            self.gate.wait(10)
            if self.error:
                raise self.error
        if action == "hamiadDashboardV1":
            return {"success": True, "dashboard": dashboard()}
        if action == "hamiadAssignmentV1":
            return {"assignment": {"id": 719486, "courseId": 7772, "title": "DDx",
                                   "submissionStatus": "برای تصحیح تحویل داده شده است"}}
        return {"success": True}


class Api:
    def __init__(self):
        self.shown = []

    def answer_callback(self, *args, **kwargs):
        return True

    def edit(self, chat_id, message_id, text, keyboard=None):
        self.shown.append(str(text))
        return {"message_id": message_id}

    def send(self, chat_id, text, keyboard=None):
        self.shown.append(str(text))
        return {"message_id": 90}


def tap(name, uid=OWNER):
    return {"callback_query": {"id": "c", "from": {"id": uid}, "data": "v1:" + name,
                               "message": {"message_id": 5, "chat": {"id": uid, "type": "private"}}}}


class HamiadSlowSiteTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.state = BotState(Path(self.directory.name) / "state.sqlite3")
        self.api, self.site = Api(), Site()
        self.app = self.new_app()

    def new_app(self):
        return DentBotApp(self.api, self.state, owner_id=OWNER, site_url="https://example.test", site_api=self.site)

    def tearDown(self):
        self.site.gate.set()
        hamiad_center(self.app).wait_idle()
        self.state.close()
        self.directory.cleanup()

    def test_first_open_answers_at_once_and_the_page_fills_in_later(self):
        started = time.monotonic()
        self.app.handle(tap("hamiad-center"))
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn("در حال خواندن", self.api.shown[-1])
        self.site.gate.set()
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("درس", self.api.shown[-1])
        self.assertIn("تکلیف بازی نداری", self.api.shown[-1])
        # Every other page now opens from the saved answer.
        for name in ("hamiad:courses:0", "hamiad:tasks:0", "hamiad-center", "navid"):
            self.app.handle(tap(name))
        self.assertEqual(self.site.calls.count("hamiadDashboardV1"), 1)

    def test_a_late_answer_never_covers_another_page(self):
        self.app.handle(tap("hamiad-center"))
        self.app.handle(tap("home"))
        shown = list(self.api.shown)
        self.site.gate.set()
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertEqual(self.api.shown, shown)
        self.assertIsNotNone(hamiad_center(self.app).snapshot())

    def test_many_taps_share_one_read(self):
        for name in ("hamiad-center", "hamiad:courses:0", "hamiad:tasks:0"):
            self.app.handle(tap(name))
        self.site.gate.set()
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertEqual(self.site.calls.count("hamiadDashboardV1"), 1)
        self.assertIn("تکلیف‌های همیاد", self.api.shown[-1])

    def test_saved_answer_survives_a_restart_and_an_outage(self):
        self.site.gate.set()
        self.app.handle(tap("hamiad-center"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.app = self.new_app()
        self.site.error = SiteApiError("قطع است", code="SITE_UNAVAILABLE")
        self.app.handle(tap("hamiad:refresh:courses:0"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("به‌روزرسانی انجام نشد", self.api.shown[-1])
        self.assertIn("بیماریهای دهان", self.api.shown[-1])
        self.app.handle(tap("hamiad:assignment:7772:719486"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("آخرین اطلاعات ذخیره‌شده", self.api.shown[-1])

    def test_first_failure_offers_a_retry(self):
        self.site.gate.set()
        self.site.error = SiteApiError("ارتباط امن با سایت برقرار نشد.")
        self.app.handle(tap("hamiad-center"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("برقرار نشد", self.api.shown[-1])
        self.site.error = None
        self.app.handle(tap("hamiad:refresh:center"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("۲</b> درس", self.api.shown[-1])

    def test_assignment_keeps_the_dates_of_the_full_read(self):
        self.site.gate.set()
        self.app.handle(tap("hamiad-center"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.app.handle(tap("hamiad:assignment:7772:719486"))
        self.assertIn("۱۴۰۵/۹/۲۰", self.api.shown[-1])
        self.assertIn("تحویل داده‌ای", self.api.shown[-1])

    def test_broken_action_opens_the_center(self):
        self.site.gate.set()
        for name in ("hamiad:course:x", "hamiad:tasks:1:2:3", "hamiad:nothing"):
            self.app.handle(tap(name))
            self.assertTrue(hamiad_center(self.app).wait_idle())
            self.assertIn("🎓 همیاد", self.api.shown[-1])

    def at(self, hour, minute, day=28):
        return datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo("Asia/Tehran"))

    def daily(self, now, platform="telegram"):
        status = hamiad_center(self.app).read_daily(platform=platform, now=now)
        self.assertTrue(hamiad_center(self.app).wait_idle())
        return status

    def reads(self):
        return self.site.calls.count("hamiadDashboardV1")

    def test_daily_read_runs_once_at_its_hour(self):
        self.site.gate.set()
        center = hamiad_center(self.app)
        self.assertEqual(self.daily(self.at(1, 0)), "started", "without a copy it does not wait for the hour")
        center._snapshot = (self.at(1, 0).timestamp(), center.snapshot()[1])
        self.assertEqual(self.daily(self.at(3, 0, day=29)), "not-due")
        self.assertEqual(self.daily(self.at(4, 31, day=29), platform="bale"), "not-due")
        self.assertEqual(self.daily(self.at(4, 31, day=29)), "started")
        center._snapshot = (self.at(4, 31, day=29).timestamp(), center.snapshot()[1])
        self.assertEqual(self.daily(self.at(4, 32, day=29)), "fresh")
        self.assertEqual(self.reads(), 2)
        self.assertEqual(self.api.shown, [])

    def test_daily_read_asks_a_silent_site_three_times_only(self):
        self.site.gate.set()
        self.site.error = SiteApiError("قطع است", code="SITE_UNAVAILABLE")
        self.assertEqual(self.daily(self.at(4, 30)), "started")
        self.assertEqual(self.daily(self.at(4, 40)), "waiting")
        self.assertEqual(self.daily(self.at(5, 1)), "started")
        self.assertEqual(self.daily(self.at(5, 32)), "started")
        self.assertEqual(self.daily(self.at(9, 0)), "done")
        self.assertEqual(self.reads(), 3)

    def test_ended_session_keeps_the_copy_and_never_logs_in(self):
        self.site.gate.set()
        old = dashboard(connected=False, stale=True, checkedAt="2026-12-20T08:00:00+03:30")
        self.site.request = lambda action, uid, **fields: (
            self.site.calls.append(action) or {"success": True, "dashboard": old}
        )
        self.assertEqual(self.daily(self.at(4, 30)), "started")
        self.assertEqual(self.daily(self.at(6, 0)), "done")
        self.assertEqual(self.site.calls, ["hamiadDashboardV1"])
        self.app.handle(tap("hamiad:courses:0"))
        self.assertTrue(hamiad_center(self.app).wait_idle())
        self.assertIn("۱۴۰۵/۹/۲۹", self.api.shown[-1])
        self.assertIn("دوباره وارد شو", self.api.shown[-1])

    def test_students_never_reach_it(self):
        self.app.handle(tap("hamiad-center", uid=20))
        self.app.handle(tap("navid", uid=20))
        self.assertFalse([call for call in self.site.calls if call.startswith("hamiad")])


class HamiadTextTests(unittest.TestCase):
    def test_handed_in_work_is_not_called_overdue(self):
        text = str(hamiad_tasks_screen(dashboard()).text)
        self.assertIn("تحویل داده‌ای", text)
        self.assertNotIn("مهلت تمام شده", text)
        late = {"title": "x", "submissionStatus": "هنوز تحویل داده نشده است", "submissionWindowStatus": "closed"}
        self.assertIn("مهلت تمام شده", str(hamiad_assignment_screen(late).text))

    def test_open_work_comes_first(self):
        soon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        data = dashboard()
        data["assignments"].append({"id": 1, "courseId": 2, "title": "تکلیف باز", "deadlineAt": soon,
                                    "submissionWindowStatus": "open"})
        labels = [row[0]["text"] for row in hamiad_tasks_screen(data).keyboard["inline_keyboard"]]
        self.assertIn("تکلیف باز", labels[0])

    def test_course_buttons_carry_the_course_name(self):
        rows = hamiad_courses_screen(dashboard()).keyboard["inline_keyboard"]
        self.assertEqual(rows[0][0]["text"], "دندانپزشکی تشخیصی ۳ · ۳ فایل · ۱ تکلیف")


class SlowActionTests(unittest.TestCase):
    def test_university_actions_have_their_own_limit_and_never_open_the_breaker(self):
        seen = []

        class Connection:
            sock = None

            def __init__(self, timeout):
                seen.append(timeout)

            def request(self, *args, **kwargs):
                raise TimeoutError()

            def close(self):
                pass

        client = SiteApiClient("https://example.test/api", b"s" * 32, platform="telegram", timeout=12.0,
                               keep_alive=True, connection_factory=Connection, read_only=False)
        for _ in range(4):
            with self.assertRaises(SiteApiError) as caught:
                client.request("hamiadDashboardV1", OWNER)
            self.assertEqual(caught.exception.code, "SITE_UNAVAILABLE")
        self.assertTrue(all(value > 60 for value in seen))
        for _ in range(3):
            with self.assertRaises(SiteApiError):
                client.request("account", OWNER)
        with self.assertRaises(SiteApiError) as caught:
            client.request("account", OWNER)
        self.assertEqual(caught.exception.code, "SITE_CIRCUIT_OPEN")


if __name__ == "__main__":
    unittest.main()

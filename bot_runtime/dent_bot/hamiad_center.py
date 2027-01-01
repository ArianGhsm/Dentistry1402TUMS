"""The owner's Hamiad pages, without making the bot wait for the university.

The site reads the whole Hamiad account page by page, which takes about fifteen
seconds. An update worker must never sit through that: two waiting taps would
stop the bot for every student. So a page opens from the last saved answer, the
site is read in a background thread, and the same message is then updated,
unless the owner has already moved to another page.
"""
from __future__ import annotations

import html
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .api import BotApiError
from .classops_shell import (
    HAMIAD_COURSE_ACTION,
    hamiad_assignment_screen,
    hamiad_course_screen,
    hamiad_courses_screen,
    hamiad_overview_screen,
    hamiad_tasks_screen,
)
from .persian_datetime import parse_datetime
from .site_api import SiteApiError
from .ui import Screen, button, keyboard

FRESH_SECONDS = 600
# A single course or assignment usually answers in one or two seconds.
QUICK_WAIT_SECONDS = 2.5
_STATE_KEY = "hamiad_dashboard_v1"
_DAILY_KEY = "hamiad_daily_read_v1"
# Tehran time. The two bots keep their own copies and never read together.
DAILY_READ_AT = {"telegram": (4, 30), "bale": (4, 45)}
DAILY_TRIES = 3
DAILY_RETRY_SECONDS = 1800
_TEHRAN = ZoneInfo("Asia/Tehran")
_SETUP_LOCK = threading.Lock()

_LOADING = "⏳ در حال خواندن از همیاد…"
_UPDATING = "⏳ در حال به‌روزرسانی از همیاد…"

Show = Callable[[Screen], None]


class HamiadCenter:
    def __init__(self, app) -> None:
        self.app = app
        self._lock = threading.Lock()
        self._snapshot: tuple[float, dict] | None = None
        self._loaded = False
        self._waiting: list[Callable[[dict | None, float, str], None]] | None = None
        self._login_busy = False
        self._threads: set[threading.Thread] = set()

    # Background work -----------------------------------------------------
    def spawn(self, work: Callable[[], None]) -> None:
        def run() -> None:
            try:
                work()
            except Exception:
                logging.exception("hamiad background work failed")
            finally:
                with self._lock:
                    self._threads.discard(threading.current_thread())

        thread = threading.Thread(target=run, name="dent-hamiad", daemon=True)
        with self._lock:
            self._threads.add(thread)
        thread.start()

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """For tests and scripts: wait until no background read is left."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                threads = list(self._threads)
            if not threads:
                return True
            threads[0].join(0.05)
        return False

    def begin_login(self) -> bool:
        with self._lock:
            if self._login_busy:
                return False
            self._login_busy = True
            return True

    def end_login(self) -> None:
        with self._lock:
            self._login_busy = False

    # Saved dashboard -----------------------------------------------------
    def snapshot(self) -> tuple[float, dict] | None:
        with self._lock:
            if self._loaded:
                return self._snapshot
        saved = None
        state = getattr(self.app, "state", None)
        if state is not None:
            try:
                stored = json.loads(state.runtime_value(_STATE_KEY) or "null")
                if isinstance(stored, dict) and isinstance(stored.get("dashboard"), dict):
                    saved = (float(stored.get("savedAt") or 0), stored["dashboard"])
            except (TypeError, ValueError):
                saved = None
        with self._lock:
            if not self._loaded:
                self._snapshot, self._loaded = saved, True
            return self._snapshot

    def remember(self, dashboard: dict) -> float:
        """Keep the answer and return when Hamiad itself was last read."""
        checked = parse_datetime(dashboard.get("checkedAt"))
        read_at = checked.timestamp() if checked is not None else time.time()
        if not dashboard.get("courses"):
            return read_at  # Nothing worth keeping; an earlier good answer stays.
        dashboard = _slim(dashboard)
        with self._lock:
            self._snapshot, self._loaded = (read_at, dashboard), True
        state = getattr(self.app, "state", None)
        if state is not None:
            state.set_runtime_value(
                _STATE_KEY, json.dumps({"savedAt": read_at, "dashboard": dashboard}, ensure_ascii=False),
            )
        return read_at

    def refresh(self, finished: Callable[[dict | None, float, str], None]) -> None:
        """Read the dashboard once, however many taps ask for it."""
        with self._lock:
            if self._waiting is not None:
                self._waiting.append(finished)
                return
            self._waiting = [finished]
        self.spawn(self._read_dashboard)

    def _read_dashboard(self) -> None:
        dashboard: dict | None = None
        read_at, problem = 0.0, ""
        try:
            result = self.app.site_api.request("hamiadDashboardV1", self.app.owner_id)
            dashboard = dict(result.get("dashboard") or {})
            read_at = self.remember(dashboard)
        except SiteApiError as error:
            problem = str(error)
        except Exception:
            logging.exception("hamiad dashboard failed")
            problem = "خواندن همیاد ناموفق بود."
        finally:
            with self._lock:
                waiting, self._waiting = self._waiting or [], None
        for finished in waiting:
            try:
                finished(dashboard, read_at, problem)
            except Exception:
                logging.exception("hamiad page update failed")

    # Once a day ----------------------------------------------------------
    def read_daily(self, *, platform: str = "telegram", now: datetime | None = None) -> str:
        """Read Hamiad at a quiet hour, so the pages always open from a fresh copy.

        Only the saved university session is used and a login is never tried: if
        the session has ended, the last copy stays and the pages say so. A site
        that does not answer is asked again half an hour later, three times.
        """
        local = (now or datetime.now(timezone.utc)).astimezone(_TEHRAN)
        hour, minute = DAILY_READ_AT.get(platform, DAILY_READ_AT["telegram"])
        due_at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        saved = self.snapshot()
        if saved is not None and local < due_at:
            return "not-due"
        if saved is not None and saved[0] >= due_at.timestamp():
            return "fresh"
        state = self.app.state
        today = local.date().isoformat()
        try:
            record = json.loads(state.runtime_value(_DAILY_KEY) or "{}")
        except ValueError:
            record = {}
        if not isinstance(record, dict) or record.get("day") != today:
            record = {"day": today, "tries": 0, "last": 0.0, "done": False}
        if record["done"] or record["tries"] >= DAILY_TRIES:
            return "done"
        if local.timestamp() - float(record["last"]) < DAILY_RETRY_SECONDS:
            return "waiting"
        record = {**record, "tries": record["tries"] + 1, "last": local.timestamp()}
        state.set_runtime_value(_DAILY_KEY, json.dumps(record))

        def finished(dashboard: dict | None, read_at: float, problem: str) -> None:
            if dashboard is None:
                logging.warning("hamiad daily read failed try=%s detail=%s", record["tries"], problem)
                return
            state.set_runtime_value(_DAILY_KEY, json.dumps({**record, "done": True}))
            complete = bool(dashboard.get("connected")) and not dashboard.get("stale")
            logging.info(
                "hamiad daily read %s courses=%s",
                "saved" if complete else "kept the last copy", len(dashboard.get("courses") or []),
            )

        self.refresh(finished)
        return "started"

    def task(self, course_id: int, activity_id: int) -> dict:
        saved = self.snapshot()
        for item in (saved[1].get("assignments") or []) if saved else []:
            if (isinstance(item, dict) and int(item.get("courseId") or 0) == course_id
                    and int(item.get("id") or 0) == activity_id):
                return dict(item)
        return {}


def _slim(dashboard: dict) -> dict:
    """The raw table of each assignment is large and never shown from here."""
    return {
        **dashboard,
        "assignments": [
            {key: value for key, value in item.items() if key != "fields"}
            for item in dashboard.get("assignments") or [] if isinstance(item, dict)
        ],
    }


def hamiad_center(app) -> HamiadCenter:
    center = getattr(app, "_hamiad_center", None)
    if center is None:
        with _SETUP_LOCK:
            center = getattr(app, "_hamiad_center", None)
            if center is None:
                center = HamiadCenter(app)
                app._hamiad_center = center
    return center


def _error_screen(message: str, retry: str) -> Screen:
    return Screen(
        "<b>🎓 همیاد | ترم ۷</b>\n\n⚠️ " + html.escape(message[:190]),
        keyboard(
            [button("🔄 تلاش دوباره", action=retry, style="primary")],
            [button("🔐 ورود دوباره به همیاد", action="hamiad:login")],
            [button("↩️ مرکز همیاد", action="hamiad-center"), button("🏠 خانه", action="home")],
        ),
    )


def _loading_screen(text: str = _LOADING) -> Screen:
    return Screen(
        f"<b>🎓 همیاد | ترم ۷</b>\n\n{text}\n"
        "حدود ۱۵ ثانیه طول می‌کشد و همین پیام به‌روز می‌شود.",
        keyboard([button("🏠 خانه", action="home")]),
    )


def _dashboard_view(app, name: str, page: int) -> Callable[..., Screen]:
    def render(dashboard: dict, *, saved_at: float, note: str = "") -> Screen:
        if name == "courses":
            return hamiad_courses_screen(dashboard, page=page, saved_at=saved_at, note=note)
        if name == "tasks":
            return hamiad_tasks_screen(dashboard, page=page, saved_at=saved_at, note=note)
        return hamiad_overview_screen(dashboard, site_url=app.site_url, saved_at=saved_at, note=note)

    return render


def _parse(data: str) -> tuple[str, bool, list[int]]:
    parts = data.split(":")
    refresh = parts[:2] == ["hamiad", "refresh"]
    rest = parts[2:] if refresh else parts[1:]
    if not rest:
        return "center", refresh, [0]
    name, numbers = rest[0], rest[1:]
    if len(numbers) > 2 or not all(value.isascii() and value.isdigit() and len(value) <= 12 for value in numbers):
        raise ValueError("hamiad action")
    values = [int(value) for value in numbers]
    expected = {"center": 0, "courses": 1, "tasks": 1, "course": 1, "assignment": 2}
    if expected.get(name) != len(values):
        raise ValueError("hamiad action")
    return name, refresh, values or [0]


def open_hamiad(app, data: str, *, show: Show, is_current: Callable[[], bool]) -> None:
    """Answer one tap. ``show`` paints the page on the tapped message."""
    center = hamiad_center(app)

    def later(screen: Screen) -> None:
        if not is_current():
            return
        try:
            show(screen)
        except BotApiError as error:
            logging.warning("hamiad page not updated detail=%s", error)

    try:
        name, refresh, values = _parse(data)
    except ValueError:
        name, refresh, values = "center", False, [0]
    if name in {"course", "assignment"}:
        _open_detail(center, name, values, show=show, later=later)
        return

    render = _dashboard_view(app, name, values[0])
    saved = center.snapshot()
    if saved is not None and not refresh and 0 <= time.time() - saved[0] < FRESH_SECONDS:
        show(render(saved[1], saved_at=saved[0]))
        return
    show(render(saved[1], saved_at=saved[0], note=_UPDATING) if saved else _loading_screen())

    def finished(dashboard: dict | None, read_at: float, problem: str) -> None:
        if dashboard is not None:
            later(render(dashboard, saved_at=read_at))
        elif saved is not None:
            later(render(saved[1], saved_at=saved[0], note="⚠️ به‌روزرسانی انجام نشد؛ اطلاعات قبلی است."))
        else:
            later(_error_screen(problem, "hamiad:refresh:" + name + ("" if name == "center" else f":{values[0]}")))

    center.refresh(finished)


def _open_detail(center: HamiadCenter, name: str, values: list[int], *, show: Show, later: Show) -> None:
    def read() -> Screen:
        app = center.app
        if name == "course":
            retry = HAMIAD_COURSE_ACTION.format(values[0])
            try:
                result = app.site_api.request("hamiadCourseV1", app.owner_id, courseId=values[0])
                return hamiad_course_screen(dict(result.get("detail") or {}))
            except SiteApiError as error:
                return _error_screen(str(error), retry)
        saved = center.task(*values)
        try:
            result = app.site_api.request(
                "hamiadAssignmentV1", app.owner_id, courseId=values[0], activityId=values[1],
            )
            return hamiad_assignment_screen(_with_known_dates(dict(result.get("assignment") or {}), saved))
        except SiteApiError as error:
            if saved:
                return hamiad_assignment_screen({**saved, "detailStale": True})
            return _error_screen(str(error), f"hamiad:assignment:{values[0]}:{values[1]}")

    answered = threading.Event()
    turn = threading.Lock()
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            screen = read()
        except Exception:
            logging.exception("hamiad page failed")
            screen = _error_screen("این صفحه باز نشد.", "hamiad-center")
        with turn:
            box["screen"] = screen
            answered.set()
            moved = box.get("moved", False)
        if moved:
            later(screen)

    center.spawn(work)
    answered.wait(QUICK_WAIT_SECONDS)
    with turn:
        screen = box.get("screen")
        if screen is None:
            box["moved"] = True
            # Painted inside the lock, so it can never cover the real page.
            show(Screen(f"<b>🎓 همیاد | ترم ۷</b>\n\n{_LOADING}", keyboard(
                [button("↩️ مرکز همیاد", action="hamiad-center"), button("🏠 خانه", action="home")],
            )))
    if screen is not None:
        show(screen)


def _with_known_dates(detail: dict, saved: dict) -> dict:
    """One assignment page often has no dates; the full read takes them from the calendar."""
    if not saved or detail.get("deadlineAt") or detail.get("deadlineText"):
        return detail
    dates = (
        "opensAt", "opensText", "deadlineAt", "deadlineText", "dueStatus", "submissionWindowStatus",
    )
    return {**detail, **{key: saved[key] for key in dates if saved.get(key)}}


def send_hamiad_overview(app, chat_id: int) -> None:
    """For commands: a new message that is updated in place."""
    message: dict[str, int] = {}

    def show(screen: Screen) -> None:
        if message.get("id"):
            app.api.edit(chat_id, message["id"], screen.text, screen.keyboard)
            return
        sent = app.api.send(chat_id, screen.text, screen.keyboard)
        message["id"] = int(dict(sent or {}).get("message_id") or 0)

    open_hamiad(app, "hamiad-center", show=show, is_current=lambda: True)

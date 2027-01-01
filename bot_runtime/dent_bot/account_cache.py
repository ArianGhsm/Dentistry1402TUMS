"""Per-user snapshot of the website account, shared by every menu screen.

The website stays the source of truth. Showing a menu may use a snapshot that
is a few seconds old; anything that delivers a file, starts a payment or edits
data asks for ``refresh=True``. While the website cannot be reached, menus and
file deliveries (``offline_ok=True``) go on with the last answer it gave;
payments and edits never do.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future
from typing import Callable

from .site_api import SiteApiError

# A complete account changes rarely: serve it at once and renew it behind the tap.
FRESH_SECONDS = 20.0
STALE_SECONDS = 180.0
# Website down: keep the menus of known members open instead of showing sign-up.
OUTAGE_SECONDS = 900.0
# Someone who is still signing up must see the new state quickly.
INCOMPLETE_SECONDS = 5.0
MAX_ENTRIES = 2000


def account_is_linked(account: dict | None) -> bool:
    value = dict(account or {})
    return value.get("linked") is True and value.get("authComplete") is True


def account_entry_allowed(account: dict | None) -> bool:
    """Linked class member, or a verified student from another class/university."""
    if account_is_linked(account):
        return True
    profile = dict(account or {}).get("onboardingProfile")
    return (
        isinstance(profile, dict)
        and bool(str(profile.get("verifiedAt") or "").strip())
        and not profile.get("isClassMember")
    )


def site_is_unreachable(error: SiteApiError) -> bool:
    return error.status == 0 or error.status >= 500


class AccountCache:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic, memory=None) -> None:
        self._clock = clock
        self._memory = memory
        self._lock = threading.Lock()
        self._entries: dict[int, tuple[float, dict]] = {}
        self._inflight: dict[int, Future] = {}

    def pop(self, user_id: int, default=None):
        """Forget one user, including an answer that is still on its way."""
        with self._lock:
            self._inflight.pop(int(user_id), None)
            entry = self._entries.pop(int(user_id), None)
        return entry if entry is not None else default

    def get(
        self,
        user_id: int,
        load: Callable[[int], dict],
        *,
        refresh: bool = False,
        max_age: float | None = None,
        offline_ok: bool = False,
    ) -> dict:
        """``max_age`` asks for an answer at most that old, or a new one.

        ``offline_ok`` accepts the last known answer when, and only when, the
        website cannot be reached.
        """
        user_id = int(user_id)
        with self._lock:
            entry = self._entries.get(user_id)
        if max_age is not None:
            if entry is not None and self._clock() - entry[0] < max_age:
                return dict(entry[1])
            refresh = True
        if entry is not None and not refresh:
            age = self._clock() - entry[0]
            allowed = account_entry_allowed(entry[1])
            if age < (FRESH_SECONDS if allowed else INCOMPLETE_SECONDS):
                return dict(entry[1])
            if allowed and age < STALE_SECONDS:
                self.prefetch(user_id, load)
                return dict(entry[1])
        try:
            return self._load(user_id, load)
        except SiteApiError as error:
            if (refresh and not offline_ok) or not site_is_unreachable(error):
                raise
            known = None
            if (
                entry is not None
                and account_entry_allowed(entry[1])
                and self._clock() - entry[0] < OUTAGE_SECONDS
            ):
                known = entry[1]
            elif self._memory is not None:
                known = self._memory.account(user_id)
            if known is None or not account_entry_allowed(known):
                raise
            logging.warning("account snapshot served from memory code=%s", error.code)
            return dict(known)

    def prefetch(self, user_id: int, load: Callable[[int], dict]) -> None:
        """Start one background read unless a recent answer or a read exists."""
        user_id = int(user_id)
        with self._lock:
            if user_id in self._inflight:
                return
            entry = self._entries.get(user_id)
            if entry is not None and self._clock() - entry[0] < (
                FRESH_SECONDS if account_entry_allowed(entry[1]) else INCOMPLETE_SECONDS
            ):
                return
            future: Future = Future()
            self._inflight[user_id] = future

        def run() -> None:
            try:
                self._resolve(user_id, load, future)
            except Exception as error:
                logging.info("account prefetch skipped type=%s", type(error).__name__)

        threading.Thread(target=run, name="dent-account-refresh", daemon=True).start()

    def _load(self, user_id: int, load: Callable[[int], dict]) -> dict:
        with self._lock:
            future = self._inflight.get(user_id)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[user_id] = future
        if owner:
            return self._resolve(user_id, load, future)
        return dict(future.result(timeout=30))

    def _resolve(self, user_id: int, load: Callable[[int], dict], future: Future) -> dict:
        started = self._clock()
        try:
            account = dict(load(user_id))
        except BaseException as error:
            with self._lock:
                if self._inflight.get(user_id) is future:
                    self._inflight.pop(user_id, None)
            future.set_exception(error)
            raise
        kept = False
        with self._lock:
            # pop() during the read means the answer may predate a change.
            if self._inflight.get(user_id) is future:
                self._inflight.pop(user_id, None)
                if len(self._entries) >= MAX_ENTRIES:
                    self._entries.clear()
                self._entries[user_id] = (started, account)
                kept = True
        if kept and self._memory is not None:
            try:
                if account_entry_allowed(account):
                    self._memory.save_account(user_id, account)
                else:
                    self._memory.forget_account(user_id)
            except Exception:
                logging.exception("account memory was not saved")
        future.set_result(account)
        return dict(account)

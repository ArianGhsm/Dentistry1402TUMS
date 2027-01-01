"""The last good answers of the website, kept in the bot's own database.

The bot runs abroad and the website in Iran. When the link between them is cut
the bot must go on delivering booklets, voices and bought files; only buying
stops. These copies make that possible, also after a restart.

They are used ONLY while the website cannot be reached, never to start, price
or confirm a payment.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Callable

MAX_AGE_SECONDS = 30 * 86400
# An unchanged answer is written again only this often.
REWRITE_SECONDS = 6 * 3600
PREFIX = "site-memory:"


class SiteMemory:
    def __init__(self, state, *, clock: Callable[[], float] = time.time) -> None:
        self._state = state
        self._clock = clock
        self._lock = threading.Lock()

    def _read(self, key: str) -> tuple[float, dict] | None:
        try:
            saved = json.loads(self._state.runtime_value(PREFIX + key) or "null")
            return float(saved["at"]), dict(saved["value"])
        except (TypeError, ValueError, KeyError):
            return None

    def _write(self, key: str, value: dict) -> None:
        now = self._clock()
        saved = self._read(key)
        if saved is not None and saved[1] == value and 0 <= now - saved[0] < REWRITE_SECONDS:
            return
        self._state.set_runtime_value(
            PREFIX + key, json.dumps({"at": now, "value": value}, ensure_ascii=False, separators=(",", ":"))
        )

    def _recent(self, key: str) -> dict | None:
        saved = self._read(key)
        if saved is None or self._clock() - saved[0] > MAX_AGE_SECONDS:
            return None
        return saved[1]

    def account(self, user_id: int) -> dict | None:
        return self._recent(f"account:{int(user_id)}")

    def account_age(self, user_id: int) -> float | None:
        saved = self._read(f"account:{int(user_id)}")
        return None if saved is None else self._clock() - saved[0]

    def save_account(self, user_id: int, account: dict) -> None:
        with self._lock:
            self._write(f"account:{int(user_id)}", json.loads(json.dumps(account)))

    def forget_account(self, user_id: int) -> None:
        """The website said this person has no access any more."""
        with self._lock:
            if self._state.runtime_value(PREFIX + f"account:{int(user_id)}"):
                self._state.set_runtime_value(PREFIX + f"account:{int(user_id)}", "")

    def product_states(self, user_id: int) -> dict[str, dict]:
        return self._recent(f"products:{int(user_id)}") or {}

    def save_product_states(self, user_id: int, states: dict) -> None:
        """Merge: one screen asks for a few products only."""
        fresh = {str(ref): dict(value) for ref, value in states.items() if isinstance(value, dict)}
        if not fresh:
            return
        with self._lock:
            merged = self.product_states(user_id)
            merged.update(json.loads(json.dumps(fresh)))
            self._write(f"products:{int(user_id)}", merged)

    def catalog(self) -> dict | None:
        return self._recent("booklet-catalog")

    def save_catalog(self, catalog: dict) -> None:
        with self._lock:
            self._write("booklet-catalog", json.loads(json.dumps(catalog)))

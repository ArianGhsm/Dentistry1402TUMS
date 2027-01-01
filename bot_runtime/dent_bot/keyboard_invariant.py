from __future__ import annotations

import threading
from urllib.parse import urlsplit

from .api import _persianize_plain_visible_text
from .persian_datetime import to_persian_digits
from .navigation import home_guarantee_allowed_for
from .state import BotState


HOME_MENU_ACTIONS = {"v1:notes", "v1:class-operations", "v1:ui-settings", "v1:help"}
KEYBOARD_CLEANUP_VERSION = "reply-keyboard-v3"


class KeyboardInvariantApi:
    """Persist and enforce reply-keyboard cleanup across bot releases."""

    def __init__(self, delegate, state: BotState) -> None:
        self._delegate = delegate
        self._state = state
        self._interaction = threading.local()

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)

    def begin_interaction(self, user_id: int, *, authenticated: bool, home_allowed: bool | None = None) -> None:
        self._interaction.user_id = int(user_id)
        self._interaction.authenticated = bool(authenticated)
        # `authenticated` gates reply-keyboard mode; the main-menu guarantee
        # only needs "not inside an auth/onboarding dialog".
        self._interaction.home_allowed = bool(authenticated) if home_allowed is None else bool(home_allowed)
        self._interaction.reply_choice = False

    def end_interaction(self) -> None:
        self._interaction.user_id = 0
        self._interaction.authenticated = False
        self._interaction.home_allowed = False
        self._interaction.reply_choice = False

    def mark_reply_choice(self) -> None:
        self._interaction.reply_choice = True

    def answer_callback(self, callback_id: str, *args, **kwargs):
        if str(callback_id).startswith("reply-choice:"):
            return True
        # Text/alert ACKs remain synchronous: callers use their real success
        # status for membership denial and recovery. Synthetic IDs stay local.
        if not args and not kwargs:
            defer = getattr(self._delegate, "try_defer_callback_ack", None)
            if callable(defer) and defer(callback_id) is True:
                return True
        return self._delegate.answer_callback(callback_id, *args, **kwargs)

    def _reply_mode(self, chat_id: int) -> bool:
        return (
            int(getattr(self._interaction, "user_id", 0)) == int(chat_id)
            and bool(getattr(self._interaction, "authenticated", False))
            and self._state.button_mode(chat_id) == "reply"
        )

    @staticmethod
    def _reply_presentation(reply_markup: dict) -> tuple[dict, dict] | None:
        rows = reply_markup.get("inline_keyboard")
        if not isinstance(rows, list) or not rows:
            return None
        rendered: list[list[dict]] = []
        choices: dict[str, dict] = {}
        for original_row in rows:
            if not isinstance(original_row, list):
                return None
            display_row: list[dict] = []
            for item in original_row:
                if not isinstance(item, dict):
                    return None
                label = _persianize_plain_visible_text(" ".join(str(item.get("text") or "").split()))
                if not label:
                    return None
                if isinstance(item.get("callback_data"), str):
                    action = {"kind": "callback", "data": item["callback_data"]}
                elif isinstance(item.get("url"), str):
                    url = item["url"]
                    parsed = urlsplit(url)
                    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
                        return None
                    action = {"kind": "url", "url": url}
                elif isinstance(item.get("switch_inline_query"), str):
                    action = {"kind": "inline-search", "query": item["switch_inline_query"]}
                else:
                    # Unsupported buttons stay native rather than silently losing
                    # a payment/security action.
                    return None
                label = label[:55]
                if label in choices:
                    suffix = 2
                    while f"{label[:48]} ({to_persian_digits(suffix)})" in choices:
                        suffix += 1
                    label = f"{label[:48]} ({to_persian_digits(suffix)})"
                choices[label] = action
                display_row.append({"text": label})
            if display_row:
                rendered.append(display_row)
        if not choices or len(choices) > 98:
            return None
        for label, action in (("🏠 خانه", "v1:home"), ("⚙️ تنظیمات ربات", "v1:ui-settings")):
            if not any(value.get("data") == action for value in choices.values()):
                if label in choices:
                    label = "🏠 منوی اصلی" if action == "v1:home" else "⚙️ تنظیمات دنت‌یار"
                rendered.append([{"text": label}])
                choices[label] = {"kind": "callback", "data": action}
        return ({
            "keyboard": rendered,
            "resize_keyboard": True,
            "one_time_keyboard": False,
            "input_field_placeholder": "یکی از دکمه‌های زیر را بزن",
        }, choices)

    @staticmethod
    def _has_reply_keyboard(reply_markup: dict | None) -> bool:
        return isinstance(reply_markup, dict) and isinstance(reply_markup.get("keyboard"), list)

    def _ensure_removed(self, chat_id: int) -> None:
        if not self._state.reply_keyboard_needs_removal(chat_id, KEYBOARD_CLEANUP_VERSION):
            return
        remove = getattr(self._delegate, "remove_reply_keyboard", None)
        if callable(remove):
            remove(chat_id)
        # Minimal unit-test doubles may omit the transport method. Production
        # adapters both implement it and have an explicit transport test.
        self._state.mark_reply_keyboard_removed(chat_id, KEYBOARD_CLEANUP_VERSION)

    def _home_guarantee_allowed(self, chat_id: int) -> bool:
        """Private chats only, and never inside a pre-auth interaction where
        home is gated (onboarding/login keep their own back/cancel steps)."""
        if int(chat_id) <= 0:
            return False
        active_user = int(getattr(self._interaction, "user_id", 0) or 0)
        if active_user == int(chat_id) and not bool(getattr(self._interaction, "home_allowed", False)):
            return False
        # Re-read the dialog at send time: a flow may enter an auth dialog
        # (e.g. phone enrolment) during this very interaction.
        return home_guarantee_allowed_for(self._state, int(chat_id))

    @staticmethod
    def _with_home_row(reply_markup: dict) -> dict:
        """Owner rule 2026-11-12: no inline screen may be a dead end. Append a
        main-menu row when a non-empty inline keyboard has no v1:home button."""
        if not isinstance(reply_markup, dict):
            return reply_markup
        rows = reply_markup.get("inline_keyboard")
        if not isinstance(rows, list) or not rows:
            return reply_markup
        actions = set()
        for row in rows:
            if not isinstance(row, list):
                return reply_markup
            actions.update(item.get("callback_data") for item in row if isinstance(item, dict))
        # The home menu itself needs no way home.
        if "v1:home" in actions or HOME_MENU_ACTIONS <= actions:
            return reply_markup
        markup = dict(reply_markup)
        markup["inline_keyboard"] = [list(row) for row in rows] + [[{"text": "🏠 خانه", "callback_data": "v1:home"}]]
        return markup

    def send(self, chat_id: int, text: str, reply_markup: dict) -> dict:
        if self._has_reply_keyboard(reply_markup):
            # Authentication input and contact sharing keep their existing
            # reply keyboards; no menu action may hijack those dialogs.
            result = dict(self._delegate.send(chat_id, text, reply_markup) or {})
            self._state.mark_reply_keyboard_active(chat_id)
            self._state.clear_reply_navigation(chat_id)
            return result
        if self._reply_mode(chat_id):
            presentation = self._reply_presentation(reply_markup)
            if presentation:
                keyboard, choices = presentation
                result = dict(self._delegate.send(chat_id, text, keyboard) or {})
                self._state.remember_reply_navigation(chat_id, choices)
                self._state.mark_reply_keyboard_active(chat_id)
                return result
            if reply_markup.get("inline_keyboard") == []:
                # A text-only notification must not erase the user's active
                # bottom navigation or replace its action-to-label mapping.
                return dict(self._delegate.send(chat_id, text, reply_markup) or {})
        self._ensure_removed(chat_id)
        self._state.clear_reply_navigation(chat_id)
        if self._home_guarantee_allowed(chat_id):
            reply_markup = self._with_home_row(reply_markup)
        return dict(self._delegate.send(chat_id, text, reply_markup) or {})

    def edit(self, chat_id: int, message_id: int, text: str, reply_markup: dict) -> dict:
        if (
            self._has_reply_keyboard(reply_markup)
            or bool(getattr(self._interaction, "reply_choice", False))
            or (self._reply_mode(chat_id) and self._reply_presentation(reply_markup) is not None)
        ):
            # A reply keyboard cannot be applied with editMessageText. A choice
            # originating from typed button text must not edit that user message.
            return self.send(chat_id, text, reply_markup)
        if self._reply_mode(chat_id) and reply_markup.get("inline_keyboard") == []:
            return dict(self._delegate.edit(chat_id, message_id, text, reply_markup) or {})
        self._ensure_removed(chat_id)
        self._state.clear_reply_navigation(chat_id)
        if self._home_guarantee_allowed(chat_id):
            reply_markup = self._with_home_row(reply_markup)
        return dict(self._delegate.edit(chat_id, message_id, text, reply_markup) or {})

    def remove_reply_keyboard(self, chat_id: int, text: str = "") -> dict:
        # Callers may defensively request cleanup on every /start or /menu.
        # Once this cleanup version is durably recorded, repeating the transport
        # call would only create another misleading "authentication completed"
        # message. Keep the operation truly idempotent across restarts.
        if self._reply_mode(chat_id):
            return {}
        if not self._state.reply_keyboard_needs_removal(chat_id, KEYBOARD_CLEANUP_VERSION):
            return {}
        remove = getattr(self._delegate, "remove_reply_keyboard", None)
        if not callable(remove):
            result = {}
        elif text:
            result = dict(remove(chat_id, text=text) or {})
        else:
            result = dict(remove(chat_id) or {})
        self._state.mark_reply_keyboard_removed(chat_id, KEYBOARD_CLEANUP_VERSION)
        self._state.clear_reply_navigation(chat_id)
        return result

"""Shared navigation rules (owner rule 2026-11-12: no dead ends)."""
from __future__ import annotations

from .state import BotState

# Sign-up and login keep their progress: every button is gated until they finish.
AUTH_GATED_DIALOG_KINDS = frozenset({"onboarding-v1", "class-auth-v1"})

# These flows bring their own way out, so no extra main-menu button is injected.
HOME_PRESERVED_DIALOG_KINDS = AUTH_GATED_DIALOG_KINDS | {"phone-enroll-v1"}

# Cleared elsewhere together with a leftover reply keyboard.
_LEGACY_DIALOG_KINDS = frozenset({"booklets-v1"})

# Buttons that are a step of a typed flow. Any other button means the user left
# the flow: without this, a price prompt abandoned with «انصراف» stayed open for
# 30 minutes and took the next chat message as the new price.
_DIALOG_OWN_BUTTONS: dict[str, tuple[str, ...]] = {
    "payment-offer": (
        "payment-offer-audience:", "payment-offer-mode:", "payment-offer-publish",
        "payment-offer-no-description", "payment-offer-custom-amount", "payment-offer-amount:",
        "payment-offer-description", "payment-offer-cancel",
    ),
    "payment-audience-search": (
        "payment-audience-select:", "payment-audience-selection-save",
        "payment-audience-search", "payment-audience-search-more",
    ),
    "term-subscription-grant-search": ("term-subscription-grant-select:",),
    "identity-mapping-remove": ("identity-mapping-remove-confirm",),
    "commerce-discount-new": ("discount-new-kind:",),
    "ai-booklet-bulk": ("ai-", "booklet-", "cart"),
    "phone-enroll-v1": ("phone-enroll-cancel",),
}


def _dialog_kind(state: BotState, user_id: int) -> str:
    dialog = state.dialog(user_id)
    return str(dialog.get("kind") or "") if dialog else ""


def home_guarantee_allowed_for(state: BotState, user_id: int) -> bool:
    """True unless the user is inside an authentication/onboarding dialog."""
    return _dialog_kind(state, user_id) not in HOME_PRESERVED_DIALOG_KINDS


def close_abandoned_dialog(state: BotState, user_id: int, action: str) -> None:
    """Drop a typed flow once the user presses a button that is not part of it."""
    kind = _dialog_kind(state, user_id)
    if not kind or kind in AUTH_GATED_DIALOG_KINDS or kind in _LEGACY_DIALOG_KINDS:
        return
    if action.startswith(_DIALOG_OWN_BUTTONS.get(kind, ())):
        return
    state.clear_dialog(user_id)


def close_dialog_for_command(state: BotState, user_id: int) -> None:
    """A slash command also leaves a typed flow (it is never the asked value)."""
    kind = _dialog_kind(state, user_id)
    if kind and kind not in AUTH_GATED_DIALOG_KINDS and kind not in _LEGACY_DIALOG_KINDS:
        state.clear_dialog(user_id)

from __future__ import annotations

from .classops_shell import canonical_home_screen, owner_management_screen
from .ui import Screen, section as base_section


def home(
    site_url: str,
    *,
    is_owner: bool,
    student_assistant_enabled: bool = False,
    has_products: bool = False,
    cart_count: int = 0,
) -> Screen:
    del site_url, student_assistant_enabled, has_products
    return canonical_home_screen(is_owner=is_owner, cart_count=max(0, int(cart_count)))

def section(name: str, site_url: str, *, is_owner: bool) -> Screen:
    if name == "admin" and is_owner:
        return owner_management_screen()
    if name not in {"exams", "notes", "grades", "account", "notifications", "help"}:
        # A button from an old message opens today's menu, not the retired one.
        return canonical_home_screen(is_owner=is_owner)
    return base_section(name, site_url, is_owner=is_owner)

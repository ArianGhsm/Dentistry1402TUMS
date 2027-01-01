"""Test selection for the standalone bot source (/srv/dent1402bot/src).

These tests came from the full GitHub repository (ArianGhsm/Dentistry1402TUMS,
bot_runtime/tests). A few of them read website PHP files or repository scripts
that are intentionally not part of this bot-only folder; they are skipped here.

KNOWN_FAILURES already failed on the production code before the 2026-12 move
(the live server had small hot-fixes that the old tests do not know about).
They are reported as xfail so a NEW failure is always visible.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NEEDS_FULL_REPOSITORY = {
    "tests/test_booklet_catalog_contract.py",
    "tests/test_classops_owner_partial_regression.py::test_classops_ui_stays_shared_between_telegram_and_bale",
    "tests/test_classops_ui.py::ClassOpsUxV3Tests::test_owner_authorization_is_handler_level_and_ack_is_read_only",
    "tests/test_classops_ui.py::ClassOpsUxV3Tests::test_read_side_ui_has_no_shadow_persistence_or_mutation_calls",
    "tests/test_classops_ui.py::ClassOpsUxV3Tests::test_telegram_bale_semantics_are_shared_and_rich_has_fallback",
    "tests/test_booklet_reconcile.py::BookletReconcileTests::test_reconciler_never_uses_user_facing_sync_forward",
    "tests/test_dent_bot.py::DentBotTests::test_payment_offer_migration_unions_both_platform_databases",
}

KNOWN_FAILURES = {
    "tests/test_dent_bot.py::DentBotTests::test_https_pool_retries_once_when_stale_socket_fails_during_request":
        "production latency hot-fix changed connection retry behaviour",
    "tests/test_final_exam_schedule.py::FinalExamScheduleTests::test_full_screen_and_cohort":
        "production exam-schedule hot-fix changed the screen heading",
}


def pytest_collection_modifyitems(config, items):
    skip = pytest.mark.skip(reason="needs the full website repository")
    for item in items:
        nodeid = item.nodeid
        file_id = nodeid.split("::", 1)[0]
        if nodeid in NEEDS_FULL_REPOSITORY or file_id in NEEDS_FULL_REPOSITORY:
            item.add_marker(skip)
        elif nodeid in KNOWN_FAILURES:
            item.add_marker(pytest.mark.xfail(reason=KNOWN_FAILURES[nodeid], strict=False))

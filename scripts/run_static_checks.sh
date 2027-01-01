#!/usr/bin/env bash
#
# Deterministic, offline static checks for CI and local pre-push runs.
# No live server, database, network or credentials required.
#
# Usage: bash scripts/run_static_checks.sh
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

status=0
section() { printf '\n=== %s ===\n' "$1"; }
fail() { echo "FAILED: $1"; status=1; }

PHP_BIN="${PHP_BIN:-php}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
NODE_BIN="${NODE_BIN:-node}"

if ! "$PYTHON_BIN" --version >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

section "PHP lint (public_html + scripts)"
while IFS= read -r -d '' file; do
  if ! "$PHP_BIN" -l "$file" >/dev/null; then
    fail "php -l $file"
  fi
done < <(find public_html scripts -type f -name '*.php' -print0)

section "JavaScript syntax (node --check)"
if command -v "$NODE_BIN" >/dev/null 2>&1; then
  while IFS= read -r -d '' file; do
    if ! "$NODE_BIN" --check "$file"; then
      fail "node --check $file"
    fi
  done < <(find public_html -type f -name '*.js' -not -path '*/vendor/*' -print0)
else
  echo "SKIP: node not available"
fi

section "Persian / UTF-8 text integrity"
"$PYTHON_BIN" scripts/check_text_integrity.py || fail "check_text_integrity.py"
"$PYTHON_BIN" scripts/test_product_ui_contract.py || fail "test_product_ui_contract.py"
"$PYTHON_BIN" scripts/test_endo_tools_ui_contract.py || fail "test_endo_tools_ui_contract.py"

section "Instruction contract audit"
"$PYTHON_BIN" scripts/check_instruction_contracts.py || fail "check_instruction_contracts.py"

section "Repository and shared-contract freeze"
"$PYTHON_BIN" scripts/check_repository_hygiene.py || fail "check_repository_hygiene.py"
"$PYTHON_BIN" scripts/test_shared_contracts.py || fail "test_shared_contracts.py"
"$PYTHON_BIN" scripts/test_release_source_contract.py || fail "test_release_source_contract.py"
"$PYTHON_BIN" scripts/test_github_first_workflow.py || fail "test_github_first_workflow.py"
"$PYTHON_BIN" scripts/test_vps_site_deploy_contract.py || fail "test_vps_site_deploy_contract.py"

section "Central module maintenance budget"
"$PYTHON_BIN" scripts/check_module_size_budget.py || fail "check_module_size_budget.py"

section "Auth store resilience"
"$PHP_BIN" scripts/check_auth_store_resilience.php || fail "check_auth_store_resilience.php"
"$PHP_BIN" scripts/test_json_persistence.php || fail "test_json_persistence.php"
"$PHP_BIN" scripts/test_auth_account_safety.php || fail "test_auth_account_safety.php"
"$PHP_BIN" scripts/test_account_forms_helpers.php || fail "test_account_forms_helpers.php"
"$PYTHON_BIN" scripts/test_chat_http.py || fail "test_chat_http.py"
"$NODE_BIN" scripts/test_chat_thread_window.cjs || fail "test_chat_thread_window.cjs"
"$NODE_BIN" scripts/test_admin_page.cjs || fail "test_admin_page.cjs"
"$PHP_BIN" scripts/test_classops_upcoming_days.php || fail "test_classops_upcoming_days.php"
"$PHP_BIN" scripts/test_atomic_auxiliary_stores.php || fail "test_atomic_auxiliary_stores.php"
"$PYTHON_BIN" scripts/test_auth_sessions_contracts.py || fail "test_auth_sessions_contracts.py"
"$NODE_BIN" scripts/test_auth_frontend_session_contracts.cjs || fail "test_auth_frontend_session_contracts.cjs"

section "Exam content quality"
"$PHP_BIN" scripts/check_exam_content_quality.php || fail "check_exam_content_quality.php"
"$PHP_BIN" scripts/test_exam_reliability.php || fail "test_exam_reliability.php"
"$NODE_BIN" scripts/test_exam_client_text.cjs || fail "test_exam_client_text.cjs"
"$NODE_BIN" scripts/build_browser_parts.cjs --check || fail "browser script copies are stale"
"$PHP_BIN" scripts/test_diagnostics3_midterm_practice.php || fail "test_diagnostics3_midterm_practice.php"
"$PYTHON_BIN" scripts/build_diagnostics3_midterm_sample_data.py --check || fail "build_diagnostics3_midterm_sample_data.py --check"
"$PHP_BIN" scripts/test_diagnostics3_midterm_payment_and_sample.php || fail "test_diagnostics3_midterm_payment_and_sample.php"
"$PYTHON_BIN" scripts/build_orthodontics_midterm_sample_data.py --check || fail "build_orthodontics_midterm_sample_data.py --check"
"$PYTHON_BIN" scripts/build_orthodontics_final_sample_data.py --check || fail "build_orthodontics_final_sample_data.py --check"
"$PHP_BIN" scripts/test_orthodontics_midterm_sample.php || fail "test_orthodontics_midterm_sample.php"
"$PYTHON_BIN" scripts/build_endo1_sample_data.py --check || fail "build_endo1_sample_data.py --check"
"$PHP_BIN" scripts/test_endo1_sample.php || fail "test_endo1_sample.php"
"$PYTHON_BIN" scripts/build_ent_sample_data.py --check || fail "build_ent_sample_data.py --check"
"$PYTHON_BIN" scripts/build_ent_medical_practice_data.py --check || fail "build_ent_medical_practice_data.py --check"
"$PYTHON_BIN" scripts/build_ent_pardis_prediction_data.py --check || fail "build_ent_pardis_prediction_data.py --check"
"$PYTHON_BIN" scripts/build_ent_class_group_data.py --check || fail "build_ent_class_group_data.py --check"
"$PHP_BIN" scripts/test_ent_sample.php || fail "test_ent_sample.php"
"$PYTHON_BIN" scripts/build_perio1_sample_data.py --check || fail "build_perio1_sample_data.py --check"
"$PHP_BIN" scripts/test_perio1_sample.php || fail "test_perio1_sample.php"
"$PHP_BIN" scripts/build_exam_session_pages.php --check || fail "build_exam_session_pages.php --check"
"$PHP_BIN" scripts/test_exams_by_session.php || fail "test_exams_by_session.php"

section "Exam catalog timeline and navigation consistency"
"$PHP_BIN" scripts/check_exam_catalog_timeline.php || fail "check_exam_catalog_timeline.php"
"$PHP_BIN" scripts/test_exam_catalog_navigation_sync.php || fail "test_exam_catalog_navigation_sync.php"

section "Exam home highlights index"
"$PHP_BIN" scripts/build_exam_home_highlights_index.php --check || fail "build_exam_home_highlights_index.php --check"

section "Term 6 final-exam schedule"
"$PHP_BIN" scripts/check_term6_final_exam_schedule.php || fail "check_term6_final_exam_schedule.php"

section "Upload pipeline config"
"$PHP_BIN" scripts/check_upload_pipeline_config.php || fail "check_upload_pipeline_config.php"

section "Unit tests"
"$PHP_BIN" scripts/test_hamiad_bridge.php || fail "test_hamiad_bridge.php"
"$PHP_BIN" scripts/test_hamiad_reminders.php || fail "test_hamiad_reminders.php"
"$PHP_BIN" scripts/test_hamiad_keepalive.php || fail "test_hamiad_keepalive.php"
"$PHP_BIN" scripts/test_hamiad_mobile_login.php || fail "test_hamiad_mobile_login.php"
"$PHP_BIN" scripts/test_hamiad_egress.php || fail "test_hamiad_egress.php"
"$PHP_BIN" scripts/test_hamiad_assignment_calendar.php || fail "test_hamiad_assignment_calendar.php"
"$PYTHON_BIN" scripts/test_hamiad_migration_contract.py || fail "test_hamiad_migration_contract.py"
"$PHP_BIN" scripts/test_unit.php || fail "test_unit.php"
"$PHP_BIN" scripts/test_endo_tools_catalog.php || fail "test_endo_tools_catalog.php"
"$PHP_BIN" scripts/test_exam_reminder_retirement.php || fail "test_exam_reminder_retirement.php"
"$PHP_BIN" scripts/test_term7_academic_assistant.php || fail "test_term7_academic_assistant.php"
"$PHP_BIN" scripts/test_term7_official_timetable.php || fail "test_term7_official_timetable.php"
"$PHP_BIN" scripts/test_bot_notifications_contract.php || fail "test_bot_notifications_contract.php"
"$PHP_BIN" scripts/test_bot_dual_accounts.php || fail "test_bot_dual_accounts.php"
"$PHP_BIN" scripts/test_bot_exam_purchases.php || fail "test_bot_exam_purchases.php"
"$PHP_BIN" scripts/test_bot_foreign_contact_onboarding.php || fail "test_bot_foreign_contact_onboarding.php"
"$NODE_BIN" scripts/test_bot_connection_cards.cjs || fail "test_bot_connection_cards.cjs"
"$PHP_BIN" scripts/test_term7_group_management.php || fail "test_term7_group_management.php"
"$PHP_BIN" scripts/test_term7_booklet_system.php || fail "test_term7_booklet_system.php"
"$PHP_BIN" scripts/test_classops_foundation.php || fail "test_classops_foundation.php"
"$PHP_BIN" scripts/test_classops_bot_ui.php || fail "test_classops_bot_ui.php"
"$PYTHON_BIN" scripts/test_classops_runtime_wiring.py || fail "test_classops_runtime_wiring.py"
"$PHP_BIN" scripts/test_term7_syllabus_registry.php || fail "test_term7_syllabus_registry.php"
"$PYTHON_BIN" scripts/test_classops_schedule_instructor_column.py || fail "test_classops_schedule_instructor_column.py"
"$PYTHON_BIN" scripts/test_classops_api_http.py || fail "test_classops_api_http.py"

section "ClassOps Stage 1 domain contracts"
"$PYTHON_BIN" scripts/test_classops_domain_contract_graph.py || fail "test_classops_domain_contract_graph.py"
"$PYTHON_BIN" scripts/test_classops_stage1_invariants.py || fail "test_classops_stage1_invariants.py"
"$PYTHON_BIN" scripts/test_classops_stage1_api_contract.py || fail "test_classops_stage1_api_contract.py"
"$PHP_BIN" scripts/test_classops_domain_store_adapter.php || fail "test_classops_domain_store_adapter.php"
"$PHP_BIN" scripts/test_classops_audience_policy.php || fail "test_classops_audience_policy.php"
"$PHP_BIN" scripts/test_classops_audience_snapshot_strict.php || fail "test_classops_audience_snapshot_strict.php"
"$PYTHON_BIN" scripts/test_classops_audience_contract.py || fail "test_classops_audience_contract.py"
"$PHP_BIN" scripts/test_classops_delivery_domain.php || fail "test_classops_delivery_domain.php"
"$PYTHON_BIN" scripts/test_classops_delivery_contract.py || fail "test_classops_delivery_contract.py"
"$PHP_BIN" scripts/test_classops_ai_copilot.php || fail "test_classops_ai_copilot.php"
"$PYTHON_BIN" scripts/test_classops_ai_contract.py || fail "test_classops_ai_contract.py"
"$PHP_BIN" scripts/test_classops_tasks_requirements.php || fail "test_classops_tasks_requirements.php"
"$PHP_BIN" scripts/test_classops_exam_ack_contract.php || fail "test_classops_exam_ack_contract.php"
"$PHP_BIN" scripts/test_classops_exam_ack_domain.php || fail "test_classops_exam_ack_domain.php"
"$PHP_BIN" scripts/test_classops_scheduler.php || fail "test_classops_scheduler.php"
"$PYTHON_BIN" scripts/test_classops_digest_contract.py || fail "test_classops_digest_contract.py"
"$PHP_BIN" scripts/test_classops_digest_engine.php || fail "test_classops_digest_engine.php"

section "Signed bot integration contracts"
"$PYTHON_BIN" scripts/test_bot_integration_contracts.py || fail "test_bot_integration_contracts.py"
"$PHP_BIN" scripts/test_paid_file_fulfillment.php || fail "test_paid_file_fulfillment.php"
"$PHP_BIN" scripts/test_bot_persistence.php || fail "test_bot_persistence.php"
"$PHP_BIN" scripts/test_seminar_platform_delivery.php || fail "test_seminar_platform_delivery.php"
"$PYTHON_BIN" scripts/test_bot_recovery_merge.py || fail "test_bot_recovery_merge.py"
"$PYTHON_BIN" scripts/test_bot_snapshot_safety.py || fail "test_bot_snapshot_safety.py"

section "Zibal first-party payment handoff"
"$PYTHON_BIN" scripts/test_voice_payment_transport.py || fail "test_voice_payment_transport.py"
"$PYTHON_BIN" scripts/test_payment_handoff_http.py || fail "test_payment_handoff_http.py"
"$PYTHON_BIN" scripts/test_payment_settlement_http.py || fail "test_payment_settlement_http.py"
"$PYTHON_BIN" scripts/test_shop_links_http.py || fail "test_shop_links_http.py"

section "Result"
if [ "$status" -eq 0 ]; then
  echo "All static checks passed."
else
  echo "One or more static checks failed."
fi
exit "$status"

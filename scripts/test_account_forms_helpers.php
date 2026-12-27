<?php
declare(strict_types=1);

// Offline checks for notification links and room, and for repeated form answers.

$root = sys_get_temp_dir() . '/dent-account-forms-' . bin2hex(random_bytes(6));
@mkdir($root . '/storage', 0700, true);
putenv('DENT_STORAGE_ROOT=' . $root . '/storage');
putenv('DENT_SERVER_ONLY_ROOT=' . $root . '/server-only');
putenv('DENT_SESSION_SAVE_PATH=' . $root . '/sessions');

require_once __DIR__ . '/../public_html/api/notifications_store.php';

function check(bool $ok, string $label): void
{
    if (!$ok) {
        fwrite(STDERR, "FAIL: {$label}\n");
        exit(1);
    }
    echo "PASS: {$label}\n";
}

foreach (['/forms/', '/forms/fill/?id=f_1', '/account/#notifications', '/'] as $href) {
    check(notifications_clean_cta_href($href) === $href, 'site address is kept: ' . $href);
}
foreach (['//example.com', '/\\example.com', 'https://example.com', "/a\nb", 'javascript:alert(1)'] as $href) {
    check(notifications_clean_cta_href($href) === '', 'other address is refused: ' . json_encode($href));
}

$records = [];
$start = strtotime('2026-12-01T00:00:00Z');
$make = static fn(string $id, string $source, int $at): array => [
    'id' => $id, 'kind' => 'general', 'title' => 't', 'body' => 'b', 'target' => DENT_NOTIFICATION_TARGET_COHORT, 'cohortKey' => 'dentistry-1402',
    'source' => $source, 'sourceKey' => $id, 'createdAt' => gmdate('c', $at), 'publishAt' => gmdate('c', $at), 'status' => 'published',
];
$records['ntf_payment'] = $make('ntf_payment', 'payments', $start);
for ($i = 1; $i <= DENT_NOTIFICATIONS_MAX_RECORDS + 30; $i++) {
    $records['ntf_daily' . $i] = $make('ntf_daily' . $i, 'academic-term7', $start + $i * 60);
}
$normalized = notifications_normalize_store(['notifications' => $records]);
check(isset($normalized['notifications']['ntf_payment']), 'daily reminders do not push out a payment message');
check(count($normalized['notifications']) === DENT_NOTIFICATIONS_MAX_RECORDS + 1, 'daily reminders stay within their room');

$source = (string) file_get_contents(__DIR__ . '/../public_html/api/forms_api.php');
foreach (['forms_response_for_identity', 'forms_form_has_payment_field', 'forms_recent_identical_response', 'forms_responses_for_form'] as $name) {
    if (preg_match('/^function ' . $name . '\(.*?^}/ms', $source, $match) !== 1) {
        check(false, 'missing ' . $name);
    }
    eval($match[0]);
}
$store = ['responses' => ['r1' => ['id' => 'r1', 'formId' => 'f', 'updatedAt' => time() - 60, 'submittedAt' => time() - 60, 'identity' => ['key' => 'u1'], 'answers' => ['q' => 'a']]]];
check((forms_recent_identical_response($store, 'f', 'u1', ['q' => 'a'])['id'] ?? '') === 'r1', 'the same answers sent again update the first response');
check(forms_recent_identical_response($store, 'f', 'u1', ['q' => 'b']) === null, 'different answers become a new response');
$store['responses']['r1']['answers'] = ['q' => '1234'];
check(forms_recent_identical_response($store, 'f', 'u1', ['q' => '001234']) === null, 'numbers written differently are different answers');
$store['responses']['r1']['answers'] = ['q' => 'a'];
check(forms_recent_identical_response($store, 'f', 'u2', ['q' => 'a']) === null, 'another person gets their own response');
check(forms_form_has_payment_field(['fields' => [['type' => 'payment']]]) && !forms_form_has_payment_field(['fields' => [['type' => 'short_text']]]), 'payment forms are recognised');
echo "Account and form helper checks passed.\n";

<?php
declare(strict_types=1);

$testRoot = sys_get_temp_dir() . '/dent-bot-exam-purchases-' . bin2hex(random_bytes(5));
putenv('DENT_STORAGE_ROOT=' . $testRoot);
putenv('DENT_SERVER_ONLY_ROOT=' . $testRoot . '/server-only');
putenv('DENT_AUTH_SECRET_KEY=' . base64_encode(str_repeat('e', 32)));
require_once __DIR__ . '/../public_html/api/bot_store.php';
restore_error_handler();
restore_exception_handler();

function exam_purchase_assert(bool $value, string $label): void
{
    if (!$value) throw new RuntimeException('FAIL: ' . $label);
    echo 'PASS: ' . $label . PHP_EOL;
}
function exam_purchase_cleanup(string $path): void
{
    if (!is_dir($path)) return;
    $iterator = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($path, FilesystemIterator::SKIP_DOTS),
        RecursiveIteratorIterator::CHILD_FIRST
    );
    foreach ($iterator as $item) {
        $item->isDir() ? @rmdir($item->getPathname()) : @unlink($item->getPathname());
    }
    @rmdir($path);
}

try {
    $order = static fn(int $id, string $status, string $at, array $extra, int $amount = 450000): array => [
        'id' => $id, 'status' => $status, 'amount' => $amount, 'payer_name' => 'خریدار ' . $id,
        'payer_student_number' => '40211272991', 'ref_id' => 'ref-' . $id,
        'created_at' => $at, 'paid_at' => $at, 'verified_at' => $at, 'extra_form_data' => $extra,
    ];
    $exam = ['_source' => 'collection', 'collection_id' => '7', 'collection_title' => 'دسترسی به نمونه سؤالات اندو نظری ۱',
        '_return_path' => '/exams/pay/?course=endo&cohort=dentistry-1402'];
    $now = date('c');
    payments_with_store_lock(static function (array &$store) use ($order, $exam, $now): void {
        $store['orders'] = [
            // A lower order ID may be verified last; ordering follows verification.
            $order(1, 'success', $now, $exam),
            $order(2, 'success', '2026-12-01T10:00:00+03:30', $exam, 300000),
            $order(3, 'pending', $now, $exam),
            $order(4, 'failed', $now, $exam),
            $order(5, 'success', $now, ['_source' => 'collection', '_return_path' => '/payments/pay/?token=x']),
            $order(6, 'success', $now, ['source' => 'bot-offer', '_return_path' => '/exams/pay/']),
            $order(7, 'success', $now, ['_source' => 'form_payment']),
        ];
    });
    $owner = ['studentNumber' => '40211272003', 'role' => 'owner'];
    $request = ['contractVersion' => DENT_BOT_EXAM_PURCHASES_CONTRACT];

    $feed = dent_bot_exam_purchases($owner, $request);
    exam_purchase_assert(array_column($feed['items'], 'orderId') === [1, 2], 'Only successful website exam orders, newest verification first');
    exam_purchase_assert($feed['items'][0]['title'] === 'نمونه سؤالات اندو نظری ۱', 'Exam title is shortened for the list');
    exam_purchase_assert($feed['total'] === ['count' => 2, 'amountRials' => 750000], 'Totals cover every exam purchase');
    exam_purchase_assert($feed['today'] === ['count' => 1, 'amountRials' => 450000], 'Today totals follow the Tehran day');
    exam_purchase_assert(!array_key_exists('payerPhone', $feed['items'][0]), 'Phone number is not exposed');
    exam_purchase_assert(count(dent_bot_exam_purchases($owner, $request + ['limit' => 1])['items']) === 1, 'Limit is honored');

    $idle = dent_bot_exam_purchases($owner, $request + ['knownRevision' => $feed['revision']]);
    exam_purchase_assert($idle['unchanged'] === true && !isset($idle['items']), 'Unchanged store answers without a list');
    payments_with_store_lock(static function (array &$store) use ($order, $exam, $now): void {
        $store['orders'][] = $order(8, 'success', $now, $exam);
    });
    $next = dent_bot_exam_purchases($owner, $request + ['knownRevision' => $feed['revision']]);
    exam_purchase_assert($next['unchanged'] === false && $next['total']['count'] === 3, 'A new purchase changes the revision');

    // dent_error() exits, so denial paths are checked in a child process.
    $deny = static function (string $user, string $payload): string {
        $code = 'require ' . var_export(realpath(__DIR__ . '/../public_html/api/bot_store.php'), true) . ';'
            . 'dent_bot_exam_purchases(' . $user . ',' . $payload . '); echo "ALLOWED";';
        return (string) shell_exec(escapeshellarg(PHP_BINARY) . ' -r ' . escapeshellarg($code) . ' 2>/dev/null');
    };
    exam_purchase_assert(str_contains($deny("['role'=>'student']", "['contractVersion'=>'site-exam-purchases-v1']"), 'OWNER_REQUIRED'), 'Non-owner is refused');
    exam_purchase_assert(str_contains($deny("['role'=>'owner']", '[]'), 'EXAM_PURCHASES_CONTRACT_REQUIRED'), 'Contract version is required');
} finally {
    exam_purchase_cleanup($testRoot);
}

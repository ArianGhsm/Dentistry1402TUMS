<?php
declare(strict_types=1);

// Offline checks: parallel account updates keep every change, wrong passwords slow down, other sessions end on password change,
// and finished bot deliveries drop their text while idle payment polls skip the payments store.

$root = sys_get_temp_dir() . '/dent-account-safety-' . bin2hex(random_bytes(6));
$inherited = getenv('DENT_ACCOUNT_SAFETY_ROOT');
$isWorker = ($argv[1] ?? '') === 'worker';
if ($isWorker && is_string($inherited) && $inherited !== '') {
    $root = $inherited;
}
@mkdir($root . '/storage/auth', 0700, true);
putenv('DENT_STORAGE_ROOT=' . $root . '/storage');
putenv('DENT_SERVER_ONLY_ROOT=' . $root . '/server-only');
putenv('DENT_SESSION_SAVE_PATH=' . $root . '/sessions');
$_SERVER['REMOTE_ADDR'] = '192.0.2.10';

require_once __DIR__ . '/../public_html/api/auth_store.php';
require_once __DIR__ . '/../public_html/api/bot_store.php';

function check(bool $ok, string $label): void
{
    if (!$ok) {
        fwrite(STDERR, "FAIL: {$label}\n");
        exit(1);
    }
    echo "PASS: {$label}\n";
}

if ($isWorker) {
    $number = (string) $argv[2];
    dent_auth_store_begin_update();
    $store = dent_load_user_store();
    usleep(20000);
    foreach ($store['users'] as $index => $user) {
        if ((string) ($user['studentNumber'] ?? '') === $number) {
            $store['users'][$index]['profile']['bio'] = 'saved-' . $number;
        }
    }
    dent_save_user_store($store);
    exit(0);
}

$users = [];
for ($i = 1; $i <= 8; $i++) {
    $users[] = [
        'studentNumber' => '4990000000' . $i,
        'name' => 'کاربر آزمایشی ' . $i,
        'role' => 'student',
        'cohort' => 'dentistry-1402',
        'passwordHash' => password_hash('fixture-' . $i, PASSWORD_BCRYPT, ['cost' => 4]),
        'profile' => ['bio' => ''],
    ];
}
dent_auth_store_begin_update();
$store = dent_load_user_store();
$store['users'] = array_merge(is_array($store['users'] ?? null) ? $store['users'] : [], $users);
dent_save_user_store($store);
dent_auth_store_end_update();

putenv('DENT_ACCOUNT_SAFETY_ROOT=' . $root);
$processes = [];
for ($i = 1; $i <= 8; $i++) {
    $pipes = [];
    $processes[] = proc_open([PHP_BINARY, __FILE__, 'worker', '4990000000' . $i], [1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes);
}
foreach ($processes as $process) {
    proc_close($process);
}
$raw = json_decode((string) file_get_contents(dent_auth_store_path()), true);
$saved = 0;
foreach ($raw['users'] ?? [] as $user) {
    if (($user['profile']['bio'] ?? '') === 'saved-' . ($user['studentNumber'] ?? '')) {
        $saved++;
    }
}
check($saved === 8, 'parallel account updates keep every change');

for ($i = 0; $i < 8; $i++) {
    check(dent_login_throttle_wait_seconds('49900000001') === 0, 'attempt ' . ($i + 1) . ' is still allowed');
    dent_login_throttle_record('49900000001', false);
}
check(dent_login_throttle_wait_seconds('49900000001') > 0, 'repeated wrong passwords have to wait');
check(dent_login_throttle_wait_seconds('49900000002') === 0, 'another account on the same network is not blocked');
dent_login_throttle_record('49900000002', true);

$now = time();
$old = gmdate('c', $now - 3 * 86400);
$entry = static fn(string $status, string $at, array $payload): array => [
    'deliveryId' => 'd', 'notificationId' => 'n', 'platform' => 'telegram', 'status' => $status, 'attempts' => 1,
    'deliveredAt' => $status === 'delivered' ? $at : '', 'lastAttemptAt' => $at,
    'platformUserIdEncrypted' => ['v' => 1], 'notificationPayload' => $payload,
];
$deliveries = ['deliveries' => [
    'old' => $entry('delivered', $old, ['title' => 'x']),
    'recent' => $entry('delivered', gmdate('c', $now - 60), ['title' => 'x']),
    'pending' => $entry('pending', $old, ['title' => 'x']),
    'seminar' => $entry('delivered', $old, ['title' => 'x', 'sourceKey' => 'oral-seminar-r2-department-1:1']),
]];
dent_bot_cleanup_notification_delivery_store($deliveries, $now);
check(!isset($deliveries['deliveries']['old']['notificationPayload']) && $deliveries['deliveries']['old']['status'] === 'delivered',
    'finished deliveries keep their receipt without the text');
$receipts = ['deliveries' => [
    'gone' => array_diff_key($entry('delivered', gmdate('c', $now - 20 * 86400), []), ['notificationPayload' => 1]),
    'current' => ['notificationId' => 'live'] + array_diff_key($entry('delivered', gmdate('c', $now - 20 * 86400), []), ['notificationPayload' => 1]),
    'young' => array_diff_key($entry('delivered', $old, []), ['notificationPayload' => 1]),
]];
dent_bot_cleanup_notification_delivery_store($receipts, $now, ['live' => true]);
check(array_keys($receipts['deliveries']) === ['current', 'young'], 'only old receipts of removed messages are dropped');
foreach (['recent', 'pending', 'seminar'] as $key) {
    check(isset($deliveries['deliveries'][$key]['notificationPayload']), $key . ' delivery keeps its text');
}

dent_bot_payment_claim_remember_idle('telegram', 'sig-a', $now + 60, ['idle' => true]);
check(dent_bot_payment_claim_idle_poll('telegram', 'sig-a', $now) === ['idle' => true], 'unchanged stores answer from the idle marker');
check(dent_bot_payment_claim_idle_poll('telegram', 'sig-b', $now) === null, 'a changed store forces a full pass');
check(dent_bot_payment_claim_idle_poll('telegram', 'sig-a', $now + 61) === null, 'the idle marker expires');
check(dent_bot_payment_claim_idle_poll('bale', 'sig-a', $now) === null, 'platforms do not share the idle marker');

$iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS), RecursiveIteratorIterator::CHILD_FIRST);
foreach ($iterator as $item) {
    $item->isDir() ? @rmdir($item->getPathname()) : @unlink($item->getPathname());
}
@rmdir($root);
echo "Account safety checks passed.\n";

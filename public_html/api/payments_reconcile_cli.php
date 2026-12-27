<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

// Asks the gateway about unfinished orders, so a payment whose return page never opened still arrives.
// It only reads the gateway state and confirms payments made for these exact orders; it starts none.
//   php payments_reconcile_cli.php [--limit=20] [--recheck-unclear]
// --recheck-unclear also looks at orders of the last 14 days that were closed after an unclear gateway answer.

require_once __DIR__ . '/bot_store.php';
require_once __DIR__ . '/payments_reconcile.php';

$options = getopt('', ['limit::', 'recheck-unclear']);
$lockPath = dent_storage_path('payments/reconcile.lock');
dent_ensure_directory(dirname($lockPath));
$lock = @fopen($lockPath, 'c');
if ($lock === false || !flock($lock, LOCK_EX | LOCK_NB)) {
    echo json_encode(['skipped' => 'already-running']) . PHP_EOL;
    exit(0);
}

$recheck = array_key_exists('recheck-unclear', $options);
$result = payments_api_reconcile_pending_orders([
    'limit' => max(1, min(60, (int) ($options['limit'] ?? 20))),
    'timeoutSeconds' => 10,
    'includeUnclearFailed' => $recheck,
    'maxAgeSeconds' => $recheck ? 14 * 86400 : PAYMENTS_RECONCILE_MAX_AGE_SECONDS,
]);

foreach (glob(dent_storage_path('payments/checks/*.json')) ?: [] as $path) {
    if ((int) @filemtime($path) < time() - 45 * 86400) {
        @unlink($path);
    }
}

echo json_encode($result) . PHP_EOL;
exit($result['errors'] > 0 ? 1 : 0);

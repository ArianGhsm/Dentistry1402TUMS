<?php
declare(strict_types=1);

// Settling an order with its gateway: used by the payment API, the bot checkout and the reconcile job.

require_once __DIR__ . '/payments_gateway.php';

const PAYMENTS_RECONCILE_MAX_AGE_SECONDS = 259200;

function payments_api_status_label(string $status): string
{
    if ($status === PAYMENTS_ORDER_STATUS_SUCCESS) {
        return 'موفق';
    }
    if ($status === PAYMENTS_ORDER_STATUS_FAILED) {
        return 'ناموفق';
    }
    if ($status === PAYMENTS_ORDER_STATUS_CANCELED) {
        return 'لغو شده';
    }
    if ($status === PAYMENTS_ORDER_STATUS_EXPIRED) {
        return 'منقضی شده';
    }

    return 'در انتظار';
}

function payments_api_order_extra(array $order): array
{
    return is_array($order['extra_form_data'] ?? null) ? $order['extra_form_data'] : [];
}

function payments_api_order_source_key(array $order): string
{
    $extra = payments_api_order_extra($order);
    $source = trim((string) ($extra['_source'] ?? ''));
    if ($source === 'form_receipt_payment') {
        return 'form_receipt';
    }
    if ($source === 'form_payment') {
        return 'form_online';
    }
    if ($source === 'collection') {
        return 'collection';
    }
    if ($source === 'cart') {
        return 'cart';
    }
    if (trim((string) ($extra['form_id'] ?? '')) !== '') {
        return (string) ($order['gateway'] ?? '') === 'receipt' ? 'form_receipt' : 'form_online';
    }
    if ((int) ($extra['collection_id'] ?? 0) > 0) {
        return 'collection';
    }
    if ((int) ($order['item_id'] ?? 0) > 0 || payments_normalize_cart_order_items($order['cart_items'] ?? []) !== []) {
        return 'catalog';
    }
    return 'other';
}

function payments_api_order_source_label(string $source): string
{
    if ($source === 'form_receipt') {
        return 'فرم - رسید';
    }
    if ($source === 'form_online') {
        return 'فرم - درگاه';
    }
    if ($source === 'collection') {
        return 'جمع‌آوری هزینه';
    }
    if ($source === 'cart') {
        return 'سبد خرید';
    }
    if ($source === 'catalog') {
        return 'آیتم خرید';
    }
    return 'سایر';
}

function payments_api_order_method_key(array $order): string
{
    if ((string) ($order['gateway'] ?? '') === 'receipt' || payments_api_order_source_key($order) === 'form_receipt') {
        return 'receipt';
    }
    return 'online';
}

function payments_api_order_method_label(string $method): string
{
    return $method === 'receipt' ? 'آپلود رسید' : 'درگاه آنلاین';
}

function payments_api_append_order_notification(
    array &$store,
    array $order,
    ?array $item,
    bool $success
): array {
    if ($success && dent_bot_payment_is_offer_order($order)) {
        try {
            dent_bot_queue_payment_success_deliveries($order);
        } catch (Throwable $error) {
            // Payment verification is authoritative and must never be rolled
            // back because an auxiliary bot-delivery store is temporarily
            // unavailable. The claim action idempotently backfills this intent.
            error_log('Bot payment success delivery deferred: ' . get_class($error));
        }
    }
    $orderId = (int) ($order['id'] ?? 0);
    $type = $success ? PAYMENTS_NOTIFICATION_TYPE_ORDER_SUCCESS : PAYMENTS_NOTIFICATION_TYPE_ORDER_FAILED;
    $title = $success ? 'پرداخت موفق جدید' : 'پرداخت ناموفق یا لغوشده';
    $cartItems = payments_normalize_cart_order_items($order['cart_items'] ?? []);
    $itemTitle = $item ? (string) ($item['title'] ?? '') : '';
    if ($itemTitle === '' && $cartItems !== []) {
        $itemTitle = 'سبد خرید (' . count($cartItems) . ' آیتم)';
    }
    if ($itemTitle === '') {
        $itemTitle = 'آیتم نامشخص';
    }
    $payerName = (string) ($order['payer_name'] ?? 'کاربر');
    $amount = number_format(intdiv(max(0, (int) ($order['amount'] ?? 0)), 10));
    $statusLabel = payments_api_status_label((string) ($order['status'] ?? ''));

    $body = sprintf(
        '%s | %s | %s تومان | وضعیت: %s',
        $itemTitle,
        $payerName,
        $amount,
        $statusLabel
    );

    return payments_append_notification($store, $type, $title, $body, $orderId);
}

function payments_api_trigger_notification_hook(array $notification, array $order, ?array $item): void
{
    $webhook = trim((string) getenv('DENT_PAYMENT_NOTIFICATION_WEBHOOK'));
    if ($webhook === '') {
        return;
    }

    $payload = [
        'event' => 'payment-notification',
        'notification' => $notification,
        'order' => payments_owner_order_payload($order, $item),
        'item' => $item ? payments_owner_item_payload($item) : null,
    ];

    payments_gateway_http_post_json($webhook, $payload, 8);
}

/** Last gateway answer per order, outside the payments store so that asking again does not rewrite it. */
function payments_order_check_path(array $order): string
{
    return dent_storage_path('payments/checks/' . max(0, (int) ($order['id'] ?? 0)) . '.json');
}

function payments_gateway_answer_closes_attempt(array $answer): bool
{
    return empty($answer['inconclusive']) && empty($answer['verified'])
        && (string) ($answer['status'] ?? '') !== PAYMENTS_ORDER_STATUS_PENDING;
}

/** $openAttempt: another launch page of this order can still be paid, so the order is asked about again. */
function payments_order_check_remember(array $order, string $authority, array $verifyResult, bool $openAttempt = false): void
{
    $path = payments_order_check_path($order);
    dent_ensure_directory(dirname($path));
    $closed = !$openAttempt && payments_gateway_answer_closes_attempt($verifyResult);
    @file_put_contents($path, json_encode(['at' => time(), 'authority' => $authority, 'closed' => $closed]), LOCK_EX);
}

/** @return array{at:int,authority:string,closed:bool} */
function payments_order_last_check(array $order): array
{
    $path = payments_order_check_path($order);
    $check = is_file($path) ? json_decode((string) @file_get_contents($path), true) : null;
    return [
        'at' => (int) ($check['at'] ?? 0),
        'authority' => (string) ($check['authority'] ?? ''),
        'closed' => (bool) ($check['closed'] ?? false),
    ];
}

/** The result page refreshes itself; a few seconds between questions is enough, and a closed attempt stays closed. */
function payments_order_checked_recently(array $order): bool
{
    $check = payments_order_last_check($order);
    if ($check['at'] <= 0 || $check['authority'] !== trim((string) ($order['authority'] ?? ''))) {
        return false;
    }
    return (time() - $check['at']) < ($check['closed'] ? 600 : 6);
}

/** The payer came back from the gateway but its answer has not been clear yet. */
function payments_order_awaits_gateway(array $order): bool
{
    return (string) ($order['status'] ?? '') === PAYMENTS_ORDER_STATUS_PENDING
        && !empty($order['gateway_response_snapshot']['awaiting_gateway']);
}

/**
 * Apply one gateway answer to an order inside the caller's store lock.
 *
 * A successful order never changes here, and an unclear answer never changes a status. "Not paid" closes
 * the order only when the caller allows it (callback, owner check) or a clear answer was still owed.
 *
 * @return array{changed:bool,order:array,item:?array,notification:?array}
 */
function payments_order_apply_verify_result(
    array &$store,
    int $orderIndex,
    string $authority,
    array $verifyResult,
    string $snapshotKey,
    array $options = []
): array {
    $current = $store['orders'][$orderIndex];
    $previousStatus = (string) ($current['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
    $itemIndex = payments_find_item_index_by_id($store, (int) ($current['item_id'] ?? 0));
    $item = $itemIndex >= 0 ? $store['items'][$itemIndex] : null;
    $unchanged = ['changed' => false, 'order' => $current, 'item' => $item, 'notification' => null];
    if ($previousStatus === PAYMENTS_ORDER_STATUS_SUCCESS || payments_callback_authority_conflicts($current, $authority)) {
        return $unchanged;
    }

    $verified = (bool) ($verifyResult['verified'] ?? false);
    $inconclusive = !$verified && !empty($verifyResult['inconclusive']);
    $currentAuthority = trim((string) ($current['authority'] ?? ''));
    $isCurrentAttempt = $currentAuthority === '' || $authority === '' || $currentAuthority === $authority;
    $mayClose = (bool) ($options['mayClose'] ?? false) || payments_order_awaits_gateway($current);
    $record = is_array($options['record'] ?? null) ? $options['record'] : [];

    $nextStatus = $previousStatus;
    if ($verified) {
        $nextStatus = PAYMENTS_ORDER_STATUS_SUCCESS;
    } elseif (!$inconclusive && $isCurrentAttempt && $mayClose && $previousStatus === PAYMENTS_ORDER_STATUS_PENDING) {
        $nextStatus = (string) ($verifyResult['status'] ?? PAYMENTS_ORDER_STATUS_FAILED);
        if ($nextStatus === PAYMENTS_ORDER_STATUS_PENDING) {
            // After the payer has returned, "still waiting for payment" means that attempt was not paid.
            $nextStatus = (string) ($options['waitingStatus']
                ?? (payments_order_awaits_gateway($current) ? PAYMENTS_ORDER_STATUS_FAILED : PAYMENTS_ORDER_STATUS_PENDING));
        }
        if (!in_array($nextStatus, [
            PAYMENTS_ORDER_STATUS_PENDING,
            PAYMENTS_ORDER_STATUS_FAILED,
            PAYMENTS_ORDER_STATUS_CANCELED,
            PAYMENTS_ORDER_STATUS_EXPIRED,
        ], true)) {
            $nextStatus = PAYMENTS_ORDER_STATUS_FAILED;
        }
    }
    if ($nextStatus === $previousStatus && $record === []) {
        return $unchanged;
    }

    $snapshot = is_array($current['gateway_response_snapshot'] ?? null) ? $current['gateway_response_snapshot'] : [];
    $compact = payments_gateway_compact_result($verifyResult);
    $snapshot = array_merge($snapshot, $record);
    $snapshot[$snapshotKey] = $snapshotKey === 'verify'
        ? $compact
        : ['authority' => $authority, 'at' => dent_iso_now(), 'result' => $compact];
    if ($inconclusive && $isCurrentAttempt && $nextStatus === PAYMENTS_ORDER_STATUS_PENDING) {
        $snapshot['awaiting_gateway'] = true;
    } elseif ($nextStatus !== PAYMENTS_ORDER_STATUS_PENDING) {
        unset($snapshot['awaiting_gateway']);
    }

    if ($verified) {
        if (!$isCurrentAttempt) {
            // Paid on an earlier launch page: that attempt is now the order's payment; the newer one stays on record.
            $history = is_array($snapshot['startHistory'] ?? null) ? $snapshot['startHistory'] : [];
            $history[] = [
                'authority' => $currentAuthority,
                'paymentStartedAt' => (string) ($current['payment_started_at'] ?? ''),
                'archivedAt' => dent_iso_now(),
                'result' => is_array($snapshot['start'] ?? null) ? $snapshot['start'] : [],
            ];
            $snapshot['startHistory'] = array_slice($history, -5);
        }
        if ($authority !== '') {
            $current['authority'] = $authority;
        }
        $current['ref_id'] = dent_clean_text((string) ($verifyResult['refId'] ?? ''), 120);
        if ((string) ($current['paid_at'] ?? '') === '') {
            $current['paid_at'] = dent_iso_now();
        }
        $current['verified_at'] = dent_iso_now();
    } elseif ($currentAuthority === '' && $authority !== '') {
        $current['authority'] = $authority;
    }
    $current['status'] = $nextStatus;
    $current['gateway_response_snapshot'] = $snapshot;
    $store['orders'][$orderIndex] = $current;

    $notification = $nextStatus !== $previousStatus
        ? payments_api_append_order_notification($store, $current, $item, $verified)
        : null;
    return ['changed' => $nextStatus !== $previousStatus, 'order' => $current, 'item' => $item, 'notification' => $notification];
}

/** Lock the store, apply the answer and run the notification hook. */
function payments_order_settle(int $orderId, string $authority, array $verifyResult, string $snapshotKey, array $options = []): array
{
    $settled = payments_with_store_lock(static function (array &$store) use ($orderId, $authority, $verifyResult, $snapshotKey, $options): array {
        $orderIndex = payments_find_order_index_by_id($store, $orderId);
        if ($orderIndex < 0) {
            return ['changed' => false, 'order' => null, 'item' => null, 'notification' => null];
        }
        return payments_order_apply_verify_result($store, $orderIndex, $authority, $verifyResult, $snapshotKey, $options);
    });
    if (is_array($settled['notification']) && is_array($settled['order'])) {
        payments_api_trigger_notification_hook($settled['notification'], $settled['order'], $settled['item']);
    }
    return $settled;
}

/**
 * Ask the gateway about every attempt of an unfinished order and settle it. Returns the current order;
 * $verifyResult receives the answer that decided (a payment, else an unclear answer, else the latest attempt's).
 */
function payments_order_ask_gateway(array $order, string $snapshotKey, array $options = [], ?array &$verifyResult = null): array
{
    $orderId = (int) ($order['id'] ?? 0);
    $authorities = payments_order_known_authorities($order); // The current attempt and the archived ones (six at most).
    if ($orderId <= 0 || $authorities === [] || (string) ($order['status'] ?? '') === PAYMENTS_ORDER_STATUS_SUCCESS) {
        return $order;
    }

    $decidingAuthority = $authorities[0];
    $verifyResult = null;
    $unclearInRow = 0;
    $openAttempt = false;
    foreach ($authorities as $position => $authority) {
        $answer = payments_gateway_verify_payment((string) ($order['gateway'] ?? ''), $order, [
            'authority' => $authority,
            'trackId' => $authority,
            'status' => (string) ($options['gatewayStatus'] ?? 'ok'),
            'timeoutSeconds' => $position === 0 ? (int) ($options['timeoutSeconds'] ?? 15) : min(6, (int) ($options['timeoutSeconds'] ?? 15)),
        ]);
        payments_log_gateway_event(str_replace('_', '-', $snapshotKey), [
            'orderId' => $orderId,
            'gateway' => (string) ($order['gateway'] ?? ''),
            'authority' => $authority,
            'result' => payments_gateway_compact_result($answer),
        ]);
        $verified = (bool) ($answer['verified'] ?? false);
        if ($verifyResult === null || $verified || (!empty($answer['inconclusive']) && empty($verifyResult['inconclusive']))) {
            $verifyResult = $answer;
            $decidingAuthority = $authority;
        }
        $openAttempt = $openAttempt || !payments_gateway_answer_closes_attempt($answer);
        $unclearInRow = !empty($answer['inconclusive']) ? $unclearInRow + 1 : 0;
        if ($verified || $unclearInRow >= 2) {
            break; // Paid, or the gateway is not answering: an unclear result closes nothing and is asked again.
        }
    }
    payments_order_check_remember($order, $decidingAuthority, $verifyResult, $openAttempt);

    if (empty($verifyResult['verified'])) {
        $mayClose = (bool) ($options['mayClose'] ?? false) || payments_order_awaits_gateway($order);
        if (!$mayClose || !empty($verifyResult['inconclusive'])) {
            return $order; // Nothing to write.
        }
    }
    $settled = payments_order_settle($orderId, $decidingAuthority, $verifyResult, $snapshotKey, $options);
    return is_array($settled['order']) ? $settled['order'] : $order;
}

/** Before the gateway answers became three-valued, a timeout or a bare "already verified" closed an order as failed. */
function payments_order_was_closed_by_unclear_answer(array $order): bool
{
    if (!in_array((string) ($order['status'] ?? ''), [PAYMENTS_ORDER_STATUS_FAILED, PAYMENTS_ORDER_STATUS_CANCELED], true)) {
        return false;
    }
    $response = $order['gateway_response_snapshot']['verify']['raw']['response'] ?? null;
    if (!is_array($response)) {
        return false;
    }
    if (!is_array($response['json'] ?? null)) {
        return true;
    }
    return in_array(abs((int) ($response['json']['result'] ?? 0)), [100, 201], true)
        && !payments_zibal_response_has_identity($response['json']);
}

function payments_api_order_reconcile_due(array $order, int $now, array $options = []): bool
{
    $pending = (string) ($order['status'] ?? '') === PAYMENTS_ORDER_STATUS_PENDING;
    if (!$pending && !((bool) ($options['includeUnclearFailed'] ?? false) && payments_order_was_closed_by_unclear_answer($order))) {
        return false;
    }
    if (payments_api_order_method_key($order) === 'receipt' || (int) ($order['amount'] ?? 0) <= 0
        || payments_order_known_authorities($order) === []) {
        return false;
    }

    $startedAt = max(
        (int) payments_timestamp_or_null((string) ($order['created_at'] ?? '')),
        (int) payments_timestamp_or_null((string) ($order['payment_started_at'] ?? ''))
    );
    $age = $now - $startedAt;
    if ($age < max(0, (int) ($options['minAgeSeconds'] ?? 45))
        || $age > max(3600, (int) ($options['maxAgeSeconds'] ?? PAYMENTS_RECONCILE_MAX_AGE_SECONDS))) {
        return false;
    }

    $check = payments_order_last_check($order);
    if ($check['closed'] && $check['authority'] === trim((string) ($order['authority'] ?? ''))) {
        return false;
    }
    // Ask often while the payer may still be on the gateway page, then less and less.
    $cooldown = isset($options['cooldownSeconds'])
        ? max(0, (int) $options['cooldownSeconds'])
        : ($age < 3600 ? 240 : ($age < 21600 ? 900 : 7200));
    return ($now - $check['at']) >= $cooldown;
}

/** Ask the gateway about unfinished orders, so a payment whose return page never opened still arrives. */
function payments_api_reconcile_pending_orders(array $options = []): array
{
    $limit = max(1, min(60, (int) ($options['limit'] ?? 12)));
    $now = time();
    $result = ['checked' => 0, 'verified' => 0, 'changed' => 0, 'stillPending' => 0, 'errors' => 0];

    foreach (payments_read_store()['orders'] as $order) {
        if ($result['checked'] >= $limit) {
            break;
        }
        if (!is_array($order) || !payments_api_order_reconcile_due($order, $now, $options)) {
            continue;
        }
        $result['checked']++;
        try {
            $settled = payments_order_ask_gateway($order, 'auto_reconcile', [
                'timeoutSeconds' => (int) ($options['timeoutSeconds'] ?? 15),
            ]);
        } catch (Throwable $error) {
            $result['errors']++;
            payments_log_gateway_event('auto-reconcile-error', [
                'orderId' => (int) ($order['id'] ?? 0),
                'gateway' => (string) ($order['gateway'] ?? ''),
                'error' => $error->getMessage(),
            ]);
            continue;
        }
        $status = (string) ($settled['status'] ?? '');
        $result['verified'] += $status === PAYMENTS_ORDER_STATUS_SUCCESS ? 1 : 0;
        $result['changed'] += $status !== (string) ($order['status'] ?? '') ? 1 : 0;
        $result['stillPending'] += $status === PAYMENTS_ORDER_STATUS_PENDING ? 1 : 0;
    }

    return $result;
}

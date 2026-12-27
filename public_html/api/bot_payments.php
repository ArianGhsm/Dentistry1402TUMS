<?php
declare(strict_types=1);

require_once __DIR__ . '/payments_gateway.php';
require_once __DIR__ . '/payments_reconcile.php';
require_once __DIR__ . '/payment_handoff.php';

/** Keep provider URLs internal and expose only the constrained browser launch URL. */
function dent_bot_payment_public_redirect(array $startResult, string $gateway): string
{
    $redirectUrl = dent_clean_text((string) ($startResult['redirectUrl'] ?? ''), 900);
    $resolved = payments_gateway_resolve_record($gateway);
    $provider = payments_gateway_provider_clean((string) ($startResult['gateway'] ?? ($resolved['provider'] ?? '')));
    $isExactZibalUrl = preg_match('#^https://gateway\.zibal\.ir/start/[1-9][0-9]{0,19}$#D', $redirectUrl) === 1;

    if ($provider === PAYMENTS_GATEWAY_ZIBAL || $isExactZibalUrl) {
        $trackId = trim((string) (($startResult['trackId'] ?? '') ?: ($startResult['authority'] ?? '')));
        try {
            return dent_zibal_handoff_url($redirectUrl, $trackId);
        } catch (InvalidArgumentException $error) {
            dent_error('پاسخ درگاه معتبر نبود.', 503, ['code' => 'PAYMENT_GATEWAY_RESPONSE_INVALID']);
        }
    }

    if (str_starts_with($redirectUrl, '/')) {
        $redirectUrl = dent_bot_site_origin() . $redirectUrl;
    }
    $redirectScheme = strtolower((string) parse_url($redirectUrl, PHP_URL_SCHEME));
    if ($redirectUrl === '' || filter_var($redirectUrl, FILTER_VALIDATE_URL) === false || $redirectScheme !== 'https') {
        dent_error('پاسخ درگاه معتبر نبود.', 503, ['code' => 'PAYMENT_GATEWAY_RESPONSE_INVALID']);
    }
    return $redirectUrl;
}

function dent_bot_payment_request_ref(string $platform, string $platformUserId, string $requestId): string
{
    $requestId = trim($requestId);
    if (preg_match('/^[A-Za-z0-9_-]{12,100}$/', $requestId) !== 1) {
        dent_error('شناسه درخواست پرداخت نامعتبر است.', 422, ['code' => 'INVALID_PAYMENT_REQUEST']);
    }
    return hash_hmac('sha256', $platform . ':' . $platformUserId . ':' . $requestId, dent_auth_secret_key());
}

/**
 * Canonical phone of a bot profile. Profiles store either an Iranian mobile
 * (+98…, proven by OTP) or a foreign number proven by a Telegram own-contact.
 * A stored foreign number must never reach dent_normalize_phone_number():
 * e.g. +961 3 123456 has ten digits starting with 9 and would be rewritten to
 * an unrelated Iranian mobile.
 */
function dent_bot_contact_phone(string $value): string
{
    $value = trim($value);
    if (preg_match('/^\+(?!98)[1-9][0-9]{8,12}$/', $value) === 1) {
        return $value;
    }
    return dent_normalize_phone_number($value);
}

/** Payer phone kept on the order: 09… for Iran, +<country>… for a foreign number. */
function dent_bot_payment_payer_phone(string $phoneNumber): string
{
    $phone = dent_bot_contact_phone($phoneNumber);
    return $phone !== '' && !str_starts_with($phone, '+98') ? $phone : payments_normalize_phone($phoneNumber);
}

/** The gateway only understands Iranian mobiles; the field is optional there. */
function dent_bot_payment_gateway_mobile(string $payerPhone): string
{
    return str_starts_with(dent_bot_payment_payer_phone($payerPhone), '+') ? '' : payments_normalize_phone($payerPhone);
}

function dent_bot_payment_profile_payer_key(string $phoneNumber): string
{
    $phone = dent_bot_contact_phone($phoneNumber);
    if ($phone === '') {
        return '';
    }
    return 'profile:' . substr(hash_hmac('sha256', 'bot-payment-profile:' . $phone, dent_auth_secret_key()), 0, 40);
}

/** @return list<string> */
function dent_bot_payment_payer_keys(array $user): array
{
    $explicit = trim((string) ($user['botPaymentPayerKey'] ?? ''));
    if (preg_match('/^profile:[a-f0-9]{40}$/', $explicit) === 1) {
        // Generic onboarding student numbers are self-declared and optional;
        // they must never grant access to another website student's orders.
        return [$explicit];
    }
    $keys = [];
    $studentNumber = dent_normalize_student_number((string) ($user['studentNumber'] ?? ''));
    if ($studentNumber !== '') {
        $keys[] = $studentNumber;
    }
    $profileKey = dent_bot_payment_profile_payer_key((string) ($user['phoneNumber'] ?? ''));
    if ($profileKey !== '') {
        $keys[] = $profileKey;
    }
    return array_values(array_unique($keys));
}

function dent_bot_payment_result_url(string $orderToken): string
{
    return dent_bot_site_origin() . '/buy/result/?orderToken=' . rawurlencode($orderToken);
}

function dent_bot_payment_require_v2(array $payload): void
{
    if ((string) ($payload['contractVersion'] ?? '') !== 'bot-commerce-v2') {
        dent_error('نسخه قرارداد محصول معتبر نیست.', 409, ['code' => 'BOT_COMMERCE_CONTRACT_REQUIRED']);
    }
}

function dent_bot_payment_iso(string $value): string
{
    $value = trim($value);
    if ($value === '') {
        return '';
    }
    $timestamp = strtotime($value);
    if ($timestamp === false) {
        dent_error('زمان‌بندی محصول معتبر نیست.', 422, ['code' => 'PRODUCT_WINDOW_INVALID']);
    }
    return gmdate('Y-m-d\TH:i:s\Z', $timestamp);
}

function dent_bot_payment_extra(array $order): array
{
    return is_array($order['extra_form_data'] ?? null) ? $order['extra_form_data'] : [];
}

/** @return list<array<string,mixed>> */
function dent_bot_payment_cart_items(array $order): array
{
    $extra = dent_bot_payment_extra($order);
    $raw = json_decode((string) ($extra['bot_cart_items_json'] ?? '[]'), true);
    if (!is_array($raw)) {
        return [];
    }
    $items = [];
    $lines = is_array($order['cart_items'] ?? null) ? array_values($order['cart_items']) : [];
    foreach (array_slice($raw, 0, 50) as $index => $value) {
        if (!is_array($value)) {
            continue;
        }
        $offerRef = trim((string) ($value['offerRef'] ?? ''));
        $itemKey = dent_clean_text((string) ($value['itemKey'] ?? ''), 180);
        $title = dent_clean_text((string) ($value['title'] ?? ''), 160);
        $amount = max(0, (int) ($value['amountRials'] ?? 0));
        if (preg_match('/^[A-Za-z0-9_-]{16,80}$/D', $offerRef) !== 1 || $itemKey === '' || $title === '' || $amount <= 0) {
            continue;
        }
        $line = is_array($lines[$index] ?? null) ? $lines[$index] : [];
        $lineDiscount = min($amount, max(0, (int) ($line['discount_amount'] ?? 0)));
        $linePaid = min(
            $amount,
            max(0, (int) ($line['amount'] ?? max(0, $amount - $lineDiscount)))
        );
        $item = [
            'itemKey' => $itemKey,
            'kind' => dent_clean_text((string) ($value['kind'] ?? 'offer'), 32),
            'offerRef' => $offerRef,
            'title' => $title,
            'amountRials' => $amount,
            'discountAmountRials' => $lineDiscount,
            'paidAmountRials' => $linePaid,
            'fulfillment' => dent_bot_payment_safe_fulfillment($value['fulfillment'] ?? []),
        ];
        foreach (['term', 'sessionNo'] as $integerKey) {
            if (isset($value[$integerKey])) {
                $item[$integerKey] = max(0, (int) $value[$integerKey]);
            }
        }
        foreach (['courseCode', 'courseTag', 'billingPeriod'] as $stringKey) {
            $clean = dent_clean_text((string) ($value[$stringKey] ?? ''), 100);
            if ($clean !== '') {
                $item[$stringKey] = $clean;
            }
        }
        $items[] = $item;
    }
    return $items;
}

/**
 * Historical name retained for callers: this now means any standalone bot
 * commerce order. When an offer ref is supplied, cart orders match only when
 * that exact product is one of their immutable checkout lines.
 */
function dent_bot_payment_is_offer_order(array $order, string $offerRef = ''): bool
{
    $extra = dent_bot_payment_extra($order);
    $source = (string) ($extra['source'] ?? '');
    if ($source === 'bot-offer') {
        return $offerRef === '' || hash_equals((string) ($extra['bot_offer_ref'] ?? ''), $offerRef);
    }
    if ($source !== 'bot-cart') {
        return false;
    }
    if ($offerRef === '') {
        return true;
    }
    foreach (dent_bot_payment_cart_items($order) as $item) {
        if (hash_equals((string) ($item['offerRef'] ?? ''), $offerRef)) {
            return true;
        }
    }
    return false;
}

/** @return list<string> */
function dent_bot_payment_order_offer_refs(array $order): array
{
    $extra = dent_bot_payment_extra($order);
    if ((string) ($extra['source'] ?? '') === 'bot-offer') {
        $ref = (string) ($extra['bot_offer_ref'] ?? '');
        return $ref !== '' ? [$ref] : [];
    }
    return array_values(array_unique(array_map(
        static fn(array $item): string => (string) ($item['offerRef'] ?? ''),
        dent_bot_payment_cart_items($order)
    )));
}

function dent_bot_payment_order_quantity_for_offer(array $order, string $offerRef): int
{
    $extra = dent_bot_payment_extra($order);
    if ((string) ($extra['source'] ?? '') === 'bot-offer') {
        return max(1, min(20, (int) ($order['quantity'] ?? 1)));
    }
    return 1;
}

function dent_bot_payment_order_amount_for_offer(array $order, string $offerRef): int
{
    $extra = dent_bot_payment_extra($order);
    if ((string) ($extra['source'] ?? '') === 'bot-offer') {
        return max(0, (int) ($order['amount'] ?? 0));
    }
    $cartItems = payments_normalize_cart_order_items($order['cart_items'] ?? []);
    foreach ($cartItems as $item) {
        if (hash_equals((string) ($item['slug'] ?? ''), $offerRef)) {
            return max(0, (int) ($item['amount'] ?? $item['subtotal'] ?? 0));
        }
    }
    foreach (dent_bot_payment_cart_items($order) as $item) {
        if (hash_equals((string) ($item['offerRef'] ?? ''), $offerRef)) {
            return max(0, (int) ($item['amountRials'] ?? 0));
        }
    }
    return 0;
}

function dent_bot_payment_status_label(string $status): string
{
    return [
        PAYMENTS_ORDER_STATUS_SUCCESS => 'موفق',
        PAYMENTS_ORDER_STATUS_PENDING => 'در انتظار',
        PAYMENTS_ORDER_STATUS_FAILED => 'ناموفق',
        PAYMENTS_ORDER_STATUS_CANCELED => 'لغوشده',
        PAYMENTS_ORDER_STATUS_EXPIRED => 'منقضی',
    ][$status] ?? 'نامشخص';
}

function dent_bot_payment_safe_fulfillment($value): array
{
    if (!is_array($value)) {
        return [];
    }
    $result = [];
    $text = dent_clean_text((string) ($value['text'] ?? ''), 600);
    if ($text !== '') {
        $result['text'] = $text;
    }
    $url = dent_clean_text((string) ($value['url'] ?? ''), 900);
    if ($url !== '' && filter_var($url, FILTER_VALIDATE_URL) !== false && strtolower((string) parse_url($url, PHP_URL_SCHEME)) === 'https') {
        $result['url'] = $url;
    }
    $kind = strtolower(trim((string) ($value['kind'] ?? '')));
    $action = dent_clean_text((string) ($value['action'] ?? ''), 120);
    if (
        $kind === 'paid_file'
        && preg_match('/^paid-file-get:[A-Za-z0-9_-]{16,80}$/D', $action) === 1
    ) {
        $result['kind'] = 'paid_file';
        $result['action'] = $action;
    }
    return $result;
}

function dent_bot_payment_order_payload(array $order, bool $owner = false): array
{
    $extra = dent_bot_payment_extra($order);
    $cartItems = dent_bot_payment_cart_items($order);
    $isCart = (string) ($extra['source'] ?? '') === 'bot-cart';
    $payload = [
        'orderId' => (int) ($order['id'] ?? 0),
        'orderToken' => (string) ($order['public_token'] ?? ''),
        'offerRef' => $isCart ? '' : (string) ($extra['bot_offer_ref'] ?? ''),
        'title' => $isCart
            ? ('سبد خرید' . (count($cartItems) > 1 ? ' (' . count($cartItems) . ' محصول)' : ''))
            : (string) ($extra['bot_offer_title'] ?? 'محصول'),
        'amountRials' => max(0, (int) ($order['amount'] ?? 0)),
        'quantity' => $isCart ? count($cartItems) : max(1, (int) ($order['quantity'] ?? 1)),
        'unitAmountRials' => max(0, (int) ($order['unit_price'] ?? 0)),
        'subtotalRials' => max(0, (int) ($order['subtotal'] ?? ($order['amount'] ?? 0))),
        'discountCode' => (string) ($order['discount_code'] ?? ''),
        'discountAmountRials' => max(0, (int) ($order['discount_amount'] ?? 0)),
        'status' => (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING),
        'statusLabel' => dent_bot_payment_status_label((string) ($order['status'] ?? '')),
        'gateway' => (string) ($order['gateway'] ?? ''),
        'trackingRef' => (string) (($order['ref_id'] ?? '') ?: ($order['authority'] ?? '')),
        'createdAt' => (string) ($order['created_at'] ?? ''),
        'paymentStartedAt' => (string) ($order['payment_started_at'] ?? ''),
        'paidAt' => (string) ($order['paid_at'] ?? ''),
        'verifiedAt' => (string) ($order['verified_at'] ?? ''),
        'updatedAt' => (string) ($order['updated_at'] ?? ''),
        'expiredAt' => (string) ($order['expires_at'] ?? ''),
        'originPlatform' => (string) ($extra['bot_origin_platform'] ?? ''),
        'fulfillment' => dent_bot_payment_safe_fulfillment(
            is_string($extra['bot_fulfillment_json'] ?? null)
                ? (json_decode((string) $extra['bot_fulfillment_json'], true) ?: [])
                : []
        ),
        'cartItems' => $cartItems,
    ];
    if ($owner) {
        $payload['payerName'] = (string) ($order['payer_name'] ?? '');
        $studentNumber = dent_normalize_student_number((string) ($order['payer_student_number'] ?? ''));
        if ($studentNumber === '') {
            $legacyUserId = dent_normalize_digits(trim((string) ($order['user_id'] ?? '')));
            if (preg_match('/^[0-9]{5,20}$/', $legacyUserId) === 1) {
                $studentNumber = $legacyUserId;
            }
        }
        $payload['studentNumber'] = $studentNumber;
        $payload['payerPhone'] = (string) ($order['payer_phone'] ?? '');
    }
    return $payload;
}

function dent_bot_payment_existing_response(array $order): ?array
{
    $snapshot = is_array($order['gateway_response_snapshot'] ?? null) ? $order['gateway_response_snapshot'] : [];
    $start = is_array($snapshot['start'] ?? null) ? $snapshot['start'] : [];
    $orderToken = (string) ($order['public_token'] ?? '');
    if (trim((string) ($start['redirectUrl'] ?? '')) === '' || $orderToken === '') {
        return null;
    }
    $start['gateway'] = (string) (($start['gateway'] ?? '') ?: ($order['gateway'] ?? ''));
    $start['authority'] = (string) (($start['authority'] ?? '') ?: ($order['authority'] ?? ''));
    $start['trackId'] = (string) (($start['trackId'] ?? '') ?: $start['authority']);
    $redirectUrl = dent_bot_payment_public_redirect($start, (string) ($order['gateway'] ?? ''));
    return [
        'success' => true,
        'alreadyCreated' => true,
        'orderToken' => $orderToken,
        'amountRials' => max(0, (int) ($order['amount'] ?? 0)),
        'quantity' => max(1, (int) ($order['quantity'] ?? 1)),
        'subtotalRials' => max(0, (int) ($order['subtotal'] ?? ($order['amount'] ?? 0))),
        'discountCode' => (string) ($order['discount_code'] ?? ''),
        'discountAmountRials' => max(0, (int) ($order['discount_amount'] ?? 0)),
        'cartItems' => dent_bot_payment_cart_items($order),
        'redirectUrl' => $redirectUrl,
        'resultUrl' => dent_bot_payment_result_url($orderToken),
        'status' => (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING),
    ];
}

/** A pending attempt reserves quota for at most one hour. */
function dent_bot_payment_pending_reserves_slot(array $order, ?int $nowEpoch = null): bool
{
    if ((string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING) !== PAYMENTS_ORDER_STATUS_PENDING) {
        return false;
    }
    $nowEpoch = $nowEpoch ?? time();
    $expiresAt = trim((string) ($order['expires_at'] ?? ''));
    if ($expiresAt !== '') {
        $expiresEpoch = strtotime($expiresAt);
        if ($expiresEpoch !== false && $expiresEpoch <= $nowEpoch) {
            return false;
        }
    }
    $startedAt = trim((string) ($order['payment_started_at'] ?? ''));
    if ($startedAt === '') {
        $startedAt = trim((string) ($order['created_at'] ?? ''));
    }
    $startedEpoch = $startedAt !== '' ? strtotime($startedAt) : false;
    if ($startedEpoch === false) {
        return true;
    }
    return ($nowEpoch - $startedEpoch) < 3600;
}

/**
 * Provider launch URLs are short-lived while bot idempotency keys can remain
 * stable for an entire product/session. Reuse fresh pending attempts to keep
 * double taps idempotent, but renew an unfinished provider authority after one
 * hour or immediately after a terminal non-success state.
 */
function dent_bot_payment_existing_needs_gateway_retry(array $order, ?int $nowEpoch = null): bool
{
    $status = (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
    if ($status === PAYMENTS_ORDER_STATUS_SUCCESS) {
        return false;
    }
    if (in_array($status, [PAYMENTS_ORDER_STATUS_FAILED, PAYMENTS_ORDER_STATUS_CANCELED, PAYMENTS_ORDER_STATUS_EXPIRED], true)) {
        return true;
    }
    if ($status !== PAYMENTS_ORDER_STATUS_PENDING) {
        return false;
    }

    // Reissue a provider authority well before the one-hour reservation
    // window ends. Users were being sent back to an expired provider link
    // even while the original checkout was still legitimately reserved.
    $nowEpoch = $nowEpoch ?? time();
    $startedAt = trim((string) ($order['payment_started_at'] ?? ''));
    if ($startedAt === '') {
        $startedAt = trim((string) ($order['created_at'] ?? ''));
    }
    $startedEpoch = $startedAt !== '' ? strtotime($startedAt) : false;
    if ($startedEpoch === false) {
        return true;
    }
    return ($nowEpoch - $startedEpoch) >= 900
        || !dent_bot_payment_pending_reserves_slot($order, $nowEpoch);
}

/**
 * Settles an unfinished order with its gateway before a new launch link is made for it. When the gateway
 * gives no clear answer about a recent attempt, no second payment page is opened.
 */
function dent_bot_payment_settle_before_reissue(array $order): array
{
    if (payments_order_known_authorities($order) === []) {
        return $order;
    }
    $verifyResult = null;
    $order = payments_order_ask_gateway($order, 'reissue_check', ['timeoutSeconds' => 8], $verifyResult);
    $startedAt = (int) payments_timestamp_or_null(
        (string) (($order['payment_started_at'] ?? '') ?: ($order['created_at'] ?? ''))
    );
    if (!empty($verifyResult['inconclusive']) && time() - $startedAt < 86400) {
        dent_error(
            'وضعیت پرداخت قبلی هنوز از درگاه مشخص نشده است. چند دقیقه دیگر دوباره امتحان کنید.',
            409,
            ['code' => 'PAYMENT_REQUEST_IN_PROGRESS']
        );
    }
    return $order;
}

function dent_bot_payment_archive_gateway_start(array $order, array $snapshot): array
{
    $previousStart = is_array($snapshot['start'] ?? null) ? $snapshot['start'] : [];
    if ($previousStart === []) {
        return $snapshot;
    }
    $history = is_array($snapshot['startHistory'] ?? null) ? $snapshot['startHistory'] : [];
    $history[] = [
        'authority' => (string) ($order['authority'] ?? ''),
        'paymentStartedAt' => (string) ($order['payment_started_at'] ?? ''),
        'archivedAt' => dent_iso_now(),
        'result' => $previousStart,
    ];
    $snapshot['startHistory'] = array_slice($history, -5);
    return $snapshot;
}

/**
 * Computes the checkout reservation state in one deterministic pass.
 *
 * The caller still holds the payments-store exclusive lock, so the returned
 * counters and any order created from them belong to the same atomic decision.
 * Expired pending attempts do not consume capacity; successful attempts do.
 *
 * @return array{existing:?array,reserved:int,userReserved:int}
 */
function dent_bot_payment_reservation_state(
    array $orders,
    string $offerRef,
    string $payerKey,
    string $requestRef,
    ?int $nowEpoch = null,
    array $payerKeys = []
): array {
    $nowEpoch = $nowEpoch ?? time();
    $identityKeys = array_values(array_unique(array_filter(array_map('strval', $payerKeys))));
    if ($identityKeys === []) {
        $identityKeys = [$payerKey];
    }
    $state = ['existing' => null, 'reserved' => 0, 'userReserved' => 0];
    foreach ($orders as $existing) {
        if (!is_array($existing)) {
            continue;
        }
        $extra = is_array($existing['extra_form_data'] ?? null) ? $existing['extra_form_data'] : [];
        if (in_array((string) ($existing['user_id'] ?? ''), $identityKeys, true)
            && (string) ($extra['bot_request_ref'] ?? '') !== ''
            && hash_equals((string) ($extra['bot_request_ref'] ?? ''), $requestRef)) {
            $state['existing'] = $existing;
        }
        if (!dent_bot_payment_is_offer_order($existing, $offerRef)) {
            continue;
        }
        $status = (string) ($existing['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
        if (!in_array($status, [PAYMENTS_ORDER_STATUS_PENDING, PAYMENTS_ORDER_STATUS_SUCCESS], true)) {
            continue;
        }
        if ($status === PAYMENTS_ORDER_STATUS_PENDING
            && !dent_bot_payment_pending_reserves_slot($existing, $nowEpoch)) {
            continue;
        }
        $orderQuantity = dent_bot_payment_order_quantity_for_offer($existing, $offerRef);
        $state['reserved'] += $orderQuantity;
        if (in_array((string) ($existing['user_id'] ?? ''), $identityKeys, true)) {
            $state['userReserved'] += $orderQuantity;
        }
    }
    return $state;
}

/**
 * Recover a pending standalone checkout when the user taps the same offer
 * again from a different Telegram message. A pending reservation is not a
 * completed purchase. Reusing its order preserves the authoritative payment
 * token and prevents overlapping provider checkouts for the same item.
 *
 * Never reuse a cart order, another account/device, a changed product price
 * or version, an expired attempt, or a previously completed transaction.
 */
function dent_bot_payment_reusable_pending_offer(
    array $orders,
    string $offerRef,
    array $payerKeys,
    string $platform,
    string $platformUserId,
    int $amount,
    int $productVersion,
    ?int $nowEpoch = null
): ?array {
    $nowEpoch = $nowEpoch ?? time();
    $identityHash = dent_bot_identity_hash($platform, $platformUserId);
    for ($index = count($orders) - 1; $index >= 0; $index--) {
        $order = $orders[$index];
        if (!is_array($order)
            || !in_array((string) ($order['user_id'] ?? ''), $payerKeys, true)
            || !dent_bot_payment_pending_reserves_slot($order, $nowEpoch)
            || (int) ($order['amount'] ?? 0) !== $amount) {
            continue;
        }
        $extra = dent_bot_payment_extra($order);
        if ((string) ($extra['source'] ?? '') !== 'bot-offer'
            || (string) ($extra['bot_offer_ref'] ?? '') !== $offerRef
            || (int) ($extra['bot_offer_version'] ?? 0) !== $productVersion
            || (string) ($extra['bot_origin_platform'] ?? '') !== $platform
            || (string) ($extra['bot_origin_identity_hash'] ?? '') !== $identityHash) {
            continue;
        }
        return $order;
    }
    return null;
}

function dent_bot_payment_reservation_error(array $state, int $capacity, int $maxPerUser, int $quantity = 1): string
{
    if ($quantity < 1 || $capacity > 0 && (int) ($state['reserved'] ?? 0) + $quantity > $capacity) {
        return 'PRODUCT_CAPACITY_REACHED';
    }
    if ($maxPerUser > 0 && (int) ($state['userReserved'] ?? 0) + $quantity > $maxPerUser) {
        return 'PRODUCT_PURCHASE_LIMIT_REACHED';
    }
    return '';
}

function dent_bot_create_offer_payment(array $user, string $platform, string $platformUserId, array $payload): array
{
    dent_bot_payment_require_v2($payload);
    $offerRef = trim((string) ($payload['offerRef'] ?? ''));
    $title = dent_clean_text((string) ($payload['title'] ?? ''), 160);
    $description = dent_clean_text((string) ($payload['description'] ?? ''), 360);
    $unitAmount = max(0, (int) dent_normalize_digits((string) ($payload['amountRials'] ?? '0')));
    $quantity = (int) dent_normalize_digits((string) ($payload['quantity'] ?? '1'));
    $allowMultiple = ($payload['allowMultiple'] ?? false) === true;
    if ($quantity < 1 || $quantity > 20 || ($quantity > 1 && !$allowMultiple)) {
        dent_error('تعداد انتخاب‌شده برای محصول معتبر نیست.', 422, ['code' => 'BOT_PAYMENT_QUANTITY_INVALID']);
    }
    $amount = $unitAmount * $quantity;
    $requestRef = dent_bot_payment_request_ref($platform, $platformUserId, (string) ($payload['requestId'] ?? ''));
    $productVersion = max(1, min(1000000, (int) ($payload['productVersion'] ?? 1)));
    $availableFrom = dent_bot_payment_iso((string) ($payload['availableFrom'] ?? ''));
    $expiresAt = dent_bot_payment_iso((string) ($payload['expiresAt'] ?? ''));
    $capacity = max(0, min(1000000, (int) ($payload['capacity'] ?? 0)));
    $maxPerUser = max(0, min(10000, (int) ($payload['maxPurchasesPerUser'] ?? 1)));
    $fulfillment = dent_bot_payment_safe_fulfillment($payload['fulfillment'] ?? []);
    if (($fulfillment['kind'] ?? '') === 'paid_file' && $quantity !== 1) {
        dent_error('فایل فروش فقط به‌صورت تکی قابل خرید است.', 422, ['code' => 'BOT_PAYMENT_QUANTITY_INVALID']);
    }
    $nowEpoch = time();
    if (($availableFrom !== '' && (int) strtotime($availableFrom) > $nowEpoch)
        || ($expiresAt !== '' && (int) strtotime($expiresAt) <= $nowEpoch)) {
        dent_error('این محصول اکنون قابل خرید نیست.', 409, ['code' => 'PRODUCT_NOT_AVAILABLE']);
    }
    if (preg_match('/^[A-Za-z0-9_-]{16,80}$/', $offerRef) !== 1 || $title === '') {
        dent_error('محصول پرداختی ربات نامعتبر است.', 422, ['code' => 'BOT_PAYMENT_OFFER_INVALID']);
    }
    if ($unitAmount < 10000 || $unitAmount > 100000000000 || $amount > 100000000000) {
        dent_error('مبلغ پرداخت نامعتبر است.', 422, ['code' => 'PAYMENT_AMOUNT_INVALID']);
    }

    $studentNumber = dent_normalize_student_number((string) ($user['studentNumber'] ?? ''));
    $payerKeys = dent_bot_payment_payer_keys($user);
    $payerKey = (string) ($payerKeys[0] ?? '');
    $payerName = dent_clean_text((string) ($user['name'] ?? ''), 120);
    $payerPhone = dent_bot_payment_payer_phone((string) ($user['phoneNumber'] ?? ''));
    if ($payerKey === '' || $payerName === '') {
        dent_error('اطلاعات پروفایل تأییدشده برای پرداخت کامل نیست.', 422, ['code' => 'PAYMENT_PROFILE_INCOMPLETE']);
    }
    if ($payerPhone === '' || strlen($payerPhone) < 10 || strlen($payerPhone) > 14) {
        dent_error('شماره موبایل تأییدشده برای پرداخت لازم است.', 422, ['code' => 'PAYMENT_PHONE_REQUIRED']);
    }

    $appEnvironment = strtolower(trim((string) dent_env_value('DENT_APP_ENV')));
    $allowMock = in_array($appEnvironment, ['development', 'test'], true);
    $enabledGateways = payments_gateway_enabled_checkout_keys($allowMock);
    $gateway = payments_gateway_default_enabled_checkout($allowMock);
    if ($gateway === '' || !in_array($gateway, $enabledGateways, true)) {
        dent_error('درگاه پرداخت فعالی وجود ندارد.', 503, ['code' => 'PAYMENT_GATEWAY_UNAVAILABLE']);
    }

    $created = payments_with_store_lock(static function (array &$store) use (
        $offerRef,
        $title,
        $description,
        $amount,
        $unitAmount,
        $quantity,
        $allowMultiple,
        $requestRef,
        $studentNumber,
        $payerKey,
        $payerKeys,
        $payerName,
        $payerPhone,
        $gateway,
        $platform,
        $platformUserId,
        $productVersion,
        $availableFrom,
        $expiresAt,
        $capacity,
        $maxPerUser,
        $fulfillment
    ): array {
        $reservation = dent_bot_payment_reservation_state(
            is_array($store['orders'] ?? null) ? $store['orders'] : [],
            $offerRef,
            $payerKey,
            $requestRef,
            null,
            $payerKeys
        );
        if (is_array($reservation['existing'] ?? null)) {
            $existing = $reservation['existing'];
            if (!dent_bot_payment_existing_needs_gateway_retry($existing)) {
                return ['existing' => $existing];
            }
            if ((string) ($existing['status'] ?? PAYMENTS_ORDER_STATUS_PENDING) !== PAYMENTS_ORDER_STATUS_PENDING) {
                $reservationError = dent_bot_payment_reservation_error($reservation, $capacity, $maxPerUser, $quantity);
                if ($reservationError === 'PRODUCT_CAPACITY_REACHED') {
                    dent_error('ظرفیت این محصول تکمیل شده است.', 409, ['code' => 'PRODUCT_CAPACITY_REACHED']);
                }
                if ($reservationError === 'PRODUCT_PURCHASE_LIMIT_REACHED') {
                    dent_error('سقف خرید این محصول برای حساب شما تکمیل شده است.', 409, ['code' => 'PRODUCT_PURCHASE_LIMIT_REACHED']);
                }
            }
            return ['retry' => $existing];
        }
        // A different callback requestId must not consume a second purchase
        // for the same user's unfinished standalone offer. Reuse only when
        // this is their sole active reservation for the product; successful
        // purchases and mixed-cart reservations keep their normal limits.
        if ((int) ($reservation['userReserved'] ?? 0) > 0) {
            $pending = dent_bot_payment_reusable_pending_offer(
                is_array($store['orders'] ?? null) ? $store['orders'] : [],
                $offerRef,
                $payerKeys,
                $platform,
                $platformUserId,
                $amount,
                $productVersion
            );
            if (is_array($pending)) {
                return dent_bot_payment_existing_needs_gateway_retry($pending)
                    ? ['retry' => $pending]
                    : ['existing' => $pending];
            }
        }
        $reservationError = dent_bot_payment_reservation_error($reservation, $capacity, $maxPerUser, $quantity);
        if ($reservationError === 'PRODUCT_CAPACITY_REACHED') {
            dent_error('ظرفیت این محصول تکمیل شده است.', 409, ['code' => 'PRODUCT_CAPACITY_REACHED']);
        }
        if ($reservationError === 'PRODUCT_PURCHASE_LIMIT_REACHED') {
            dent_error('سقف خرید این محصول برای حساب شما تکمیل شده است.', 409, ['code' => 'PRODUCT_PURCHASE_LIMIT_REACHED']);
        }

        $now = dent_iso_now();
        $order = [
            'id' => payments_next_order_id($store),
            'item_id' => 0,
            'user_id' => $payerKey,
            'payer_name' => $payerName,
            'payer_phone' => $payerPhone,
            'payer_student_number' => $studentNumber,
            'extra_form_data' => [
                'source' => 'bot-offer',
                'bot_offer_ref' => $offerRef,
                'bot_offer_title' => $title,
                'bot_offer_description' => $description,
                'bot_request_ref' => $requestRef,
                'bot_offer_version' => $productVersion,
                'bot_origin_platform' => $platform,
                'bot_origin_identity_hash' => dent_bot_identity_hash($platform, $platformUserId),
                'bot_origin_route_encrypted_json' => json_encode(
                    dent_encrypt_secret_text($platformUserId),
                    JSON_UNESCAPED_SLASHES
                ) ?: '',
                'bot_available_from' => $availableFrom,
                'bot_expires_at' => $expiresAt,
                'bot_capacity' => $capacity,
                'bot_max_purchases_per_user' => $maxPerUser,
                'bot_allow_multiple' => $allowMultiple,
                'bot_unit_amount_rials' => $unitAmount,
                'bot_fulfillment_json' => json_encode($fulfillment, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) ?: '{}',
            ],
            'quantity' => $quantity,
            'unit_price' => $unitAmount,
            'subtotal' => $amount,
            'discount_code' => '',
            'discount_amount' => 0,
            'amount' => $amount,
            'gateway' => $gateway,
            'authority' => '',
            'ref_id' => '',
            'status' => PAYMENTS_ORDER_STATUS_PENDING,
            'gateway_response_snapshot' => ['created' => ['at' => $now, 'source' => 'bot-offer']],
            'created_at' => $now,
            'payment_started_at' => '',
            'paid_at' => '',
            'verified_at' => '',
            'updated_at' => $now,
            'expires_at' => $expiresAt,
            'public_token' => payments_random_token(),
        ];
        $store['orders'][] = $order;
        return ['order' => $order];
    });

    if (is_array($created['existing'] ?? null)) {
        $response = dent_bot_payment_existing_response($created['existing']);
        if (is_array($response)) {
            return $response;
        }
        dent_error('درخواست پرداخت قبلی هنوز در حال ایجاد است.', 409, ['code' => 'PAYMENT_REQUEST_IN_PROGRESS']);
    }

    $gatewayRefreshed = is_array($created['retry'] ?? null);
    $order = $gatewayRefreshed
        ? $created['retry']
        : (is_array($created['order'] ?? null) ? $created['order'] : []);
    if ($gatewayRefreshed) {
        // Someone may have paid on the earlier launch page: never hand out a second one before asking about it.
        $settled = dent_bot_payment_settle_before_reissue($order);
        if ((string) ($settled['status'] ?? '') === PAYMENTS_ORDER_STATUS_SUCCESS) {
            $response = dent_bot_payment_existing_response($settled);
            if (is_array($response)) {
                return $response;
            }
        }
    }
    $orderExtra = dent_bot_payment_extra($order);
    $gatewayTitle = $gatewayRefreshed
        ? (string) (($orderExtra['bot_offer_title'] ?? '') ?: $title)
        : $title;
    $gatewayDescription = $gatewayRefreshed
        ? (string) (($orderExtra['bot_offer_description'] ?? '') ?: $description)
        : $description;
    $gatewayAmount = $gatewayRefreshed ? max(0, (int) ($order['amount'] ?? 0)) : $amount;
    $gatewayPhone = dent_bot_payment_gateway_mobile(
        $gatewayRefreshed ? (string) (($order['payer_phone'] ?? '') ?: $payerPhone) : $payerPhone
    );
    $syntheticItem = [
        'id' => 0,
        'title' => $gatewayTitle,
        'description' => $gatewayDescription,
        'price' => $gatewayAmount,
        'amount' => $gatewayAmount,
    ];
    $orderToken = (string) ($order['public_token'] ?? '');
    $callbackUrl = dent_bot_site_origin() . '/api/payments_api.php?action=callback&orderToken=' . rawurlencode($orderToken);
    $startResult = payments_gateway_start_payment((string) ($order['gateway'] ?? ''), $syntheticItem, $order, [
        'callbackUrl' => $callbackUrl,
        'description' => 'پرداخت ' . $gatewayTitle,
        'mobile' => $gatewayPhone,
        'orderId' => $orderToken,
    ]);

    if (!(bool) ($startResult['success'] ?? false)) {
        payments_with_store_lock(static function (array &$store) use ($order, $startResult, $gatewayRefreshed): void {
            $index = payments_find_order_index_by_id($store, (int) ($order['id'] ?? 0));
            if ($index < 0) {
                return;
            }
            if (!$gatewayRefreshed) {
                $store['orders'][$index]['status'] = PAYMENTS_ORDER_STATUS_FAILED;
                $store['orders'][$index]['gateway_response_snapshot']['start'] = $startResult;
            } else {
                $store['orders'][$index]['gateway_response_snapshot']['retryFailure'] = [
                    'at' => dent_iso_now(),
                    'result' => $startResult,
                ];
            }
            $store['orders'][$index]['updated_at'] = dent_iso_now();
        });
        dent_error('ساخت درخواست درگاه انجام نشد.', 503, ['code' => 'PAYMENT_START_FAILED']);
    }

    $redirectUrl = dent_bot_payment_public_redirect($startResult, (string) ($order['gateway'] ?? ''));
    payments_with_store_lock(static function (array &$store) use ($order, $startResult, $gatewayRefreshed): void {
        $index = payments_find_order_index_by_id($store, (int) ($order['id'] ?? 0));
        if ($index < 0 || (string) ($store['orders'][$index]['status'] ?? '') === PAYMENTS_ORDER_STATUS_SUCCESS) {
            return;
        }
        $current = $store['orders'][$index];
        $snapshot = is_array($current['gateway_response_snapshot'] ?? null)
            ? $current['gateway_response_snapshot']
            : [];
        if ($gatewayRefreshed) {
            $snapshot = dent_bot_payment_archive_gateway_start($current, $snapshot);
        }
        $snapshot['start'] = $startResult;
        unset($snapshot['retryFailure']);
        $current['gateway_response_snapshot'] = $snapshot;
        $current['authority'] = dent_clean_text((string) ($startResult['authority'] ?? ''), 120);
        $current['ref_id'] = '';
        $current['status'] = PAYMENTS_ORDER_STATUS_PENDING;
        $current['payment_started_at'] = dent_iso_now();
        $current['updated_at'] = dent_iso_now();
        $store['orders'][$index] = $current;
    });

    return [
        'success' => true,
        'alreadyCreated' => $gatewayRefreshed,
        'gatewayRefreshed' => $gatewayRefreshed,
        'orderToken' => $orderToken,
        'quantity' => max(1, (int) ($order['quantity'] ?? 1)),
        'amountRials' => $gatewayAmount,
        'redirectUrl' => $redirectUrl,
        'resultUrl' => dent_bot_payment_result_url($orderToken),
        'status' => PAYMENTS_ORDER_STATUS_PENDING,
    ];
}

function dent_bot_payment_status(array $user, string $platform, string $platformUserId, array $payload): array
{
    $orderToken = trim((string) ($payload['orderToken'] ?? ''));
    if (preg_match('/^[A-Za-z0-9_-]{20,120}$/', $orderToken) !== 1) {
        dent_error('سفارش پیدا نشد.', 404, ['code' => 'PAYMENT_ORDER_NOT_FOUND']);
    }
    $store = payments_read_store();
    $index = payments_find_order_index_by_token($store, $orderToken);
    $order = $index >= 0 && is_array($store['orders'][$index] ?? null) ? $store['orders'][$index] : null;
    $payerKeys = dent_bot_payment_payer_keys($user);
    $extra = is_array($order) ? dent_bot_payment_extra($order) : [];
    if (!is_array($order)
        || !in_array((string) ($order['user_id'] ?? ''), $payerKeys, true)
        || !hash_equals((string) ($extra['bot_origin_platform'] ?? ''), $platform)
        || !hash_equals((string) ($extra['bot_origin_identity_hash'] ?? ''), dent_bot_identity_hash($platform, $platformUserId))) {
        dent_error('سفارش پیدا نشد.', 404, ['code' => 'PAYMENT_ORDER_NOT_FOUND']);
    }
    return array_merge([
        'success' => true,
        'resultUrl' => dent_bot_payment_result_url($orderToken),
    ], dent_bot_payment_order_payload($order));
}

function dent_bot_payment_require_owner(array $user): void
{
    if ((string) ($user['role'] ?? '') !== 'owner') {
        dent_error('این بخش فقط برای مالک است.', 403, ['code' => 'OWNER_REQUIRED']);
    }
}

function dent_bot_payment_orders(string $offerRef = ''): array
{
    $orders = [];
    foreach (payments_read_store()['orders'] ?? [] as $order) {
        if (is_array($order) && dent_bot_payment_is_offer_order($order, $offerRef)) {
            $orders[] = $order;
        }
    }
    usort($orders, static fn(array $left, array $right): int => strcmp((string) ($right['created_at'] ?? ''), (string) ($left['created_at'] ?? '')));
    return $orders;
}

function dent_bot_payment_product_states(array $user, array $payload): array
{
    dent_bot_payment_require_v2($payload);
    $refs = is_array($payload['offerRefs'] ?? null) ? $payload['offerRefs'] : [];
    $allowed = [];
    foreach (array_slice($refs, 0, 200) as $ref) {
        $ref = trim((string) $ref);
        if (preg_match('/^[A-Za-z0-9_-]{16,80}$/', $ref) === 1) {
            $allowed[$ref] = true;
        }
    }
    $payerKeys = dent_bot_payment_payer_keys($user);
    $states = [];
    foreach (array_keys($allowed) as $ref) {
        $states[$ref] = ['successCount' => 0, 'pendingCount' => 0, 'reservedCount' => 0, 'latestSuccessOrderToken' => ''];
    }
    foreach (dent_bot_payment_orders() as $order) {
        $refsInOrder = array_values(array_filter(
            dent_bot_payment_order_offer_refs($order),
            static fn(string $ref): bool => isset($states[$ref])
        ));
        if ($refsInOrder === []) {
            continue;
        }
        $status = (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
        if ($status === PAYMENTS_ORDER_STATUS_PENDING
            && !dent_bot_payment_pending_reserves_slot($order)) {
            continue;
        }
        $belongsToUser = in_array((string) ($order['user_id'] ?? ''), $payerKeys, true);
        foreach ($refsInOrder as $ref) {
            if (in_array($status, [PAYMENTS_ORDER_STATUS_SUCCESS, PAYMENTS_ORDER_STATUS_PENDING], true)) {
                $states[$ref]['reservedCount'] += dent_bot_payment_order_quantity_for_offer($order, $ref);
            }
            if (!$belongsToUser) {
                continue;
            }
            if ($status === PAYMENTS_ORDER_STATUS_SUCCESS) {
                $states[$ref]['successCount'] += dent_bot_payment_order_quantity_for_offer($order, $ref);
                if ($states[$ref]['latestSuccessOrderToken'] === '') {
                    $states[$ref]['latestSuccessOrderToken'] = (string) ($order['public_token'] ?? '');
                }
            } elseif ($status === PAYMENTS_ORDER_STATUS_PENDING) {
                $states[$ref]['pendingCount'] += dent_bot_payment_order_quantity_for_offer($order, $ref);
            }
        }
    }
    return ['success' => true, 'contractVersion' => 'bot-commerce-v2', 'states' => $states];
}

function dent_bot_payment_summary_bucket(array $orders, int $since = 0): array
{
    $result = ['successCount' => 0, 'pendingCount' => 0, 'failedCount' => 0, 'receivedRials' => 0, 'pendingRials' => 0];
    foreach ($orders as $order) {
        $status = (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
        if ($status === PAYMENTS_ORDER_STATUS_PENDING
            && !dent_bot_payment_pending_reserves_slot($order)) {
            continue;
        }
        $eventAt = $status === PAYMENTS_ORDER_STATUS_SUCCESS
            ? (string) (($order['verified_at'] ?? '') ?: (($order['paid_at'] ?? '') ?: ($order['created_at'] ?? '')))
            : (string) ($order['created_at'] ?? '');
        $eventTimestamp = strtotime($eventAt) ?: 0;
        if ($since > 0 && $eventTimestamp < $since) {
            continue;
        }
        $amount = max(0, (int) ($order['amount'] ?? 0));
        if ($status === PAYMENTS_ORDER_STATUS_SUCCESS) {
            $result['successCount']++;
            $result['receivedRials'] += $amount;
        } elseif ($status === PAYMENTS_ORDER_STATUS_PENDING) {
            $result['pendingCount']++;
            $result['pendingRials'] += $amount;
        } else {
            $result['failedCount']++;
        }
    }
    return $result;
}

function dent_bot_payment_owner_dashboard(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $orders = dent_bot_payment_orders();
    $startToday = strtotime('today');
    return [
        'success' => true,
        'contractVersion' => 'bot-commerce-v2',
        'today' => dent_bot_payment_summary_bucket($orders, $startToday === false ? time() : $startToday),
        'week' => dent_bot_payment_summary_bucket($orders, time() - 7 * 86400),
        'month' => dent_bot_payment_summary_bucket($orders, time() - 30 * 86400),
        'total' => dent_bot_payment_summary_bucket($orders),
    ];
}

function dent_bot_payment_product_report(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $offerRef = trim((string) ($payload['offerRef'] ?? ''));
    if (preg_match('/^[A-Za-z0-9_-]{16,80}$/', $offerRef) !== 1) {
        dent_error('محصول پیدا نشد.', 404, ['code' => 'PRODUCT_NOT_FOUND']);
    }
    $dateFrom = strtotime((string) ($payload['dateFrom'] ?? '')) ?: 0;
    $dateTo = strtotime((string) ($payload['dateTo'] ?? '')) ?: 0;
    $orders = dent_bot_payment_orders($offerRef);
    $counts = ['success' => 0, 'pending' => 0, 'failed' => 0, 'uniquePayers' => 0, 'successUnits' => 0, 'pendingUnits' => 0];
    $payers = [];
    $unique = [];
    $received = 0;
    $pendingRials = 0;
    foreach ($orders as $order) {
        $created = strtotime((string) ($order['created_at'] ?? '')) ?: 0;
        if (($dateFrom > 0 && $created < $dateFrom) || ($dateTo > 0 && $created > $dateTo)) {
            continue;
        }
        $status = (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
        if ($status === PAYMENTS_ORDER_STATUS_PENDING) {
            $orderExpiry = trim((string) ($order['expires_at'] ?? ''));
            if ($orderExpiry !== '' && (int) strtotime($orderExpiry) <= time()) {
                continue;
            }
        }
        $amount = dent_bot_payment_order_amount_for_offer($order, $offerRef);
        $studentNumber = dent_normalize_student_number((string) ($order['payer_student_number'] ?? ''));
        if ($studentNumber === '') {
            $legacyUserId = dent_normalize_digits(trim((string) ($order['user_id'] ?? '')));
            if (preg_match('/^[0-9]{5,20}$/', $legacyUserId) === 1) {
                $studentNumber = $legacyUserId;
            }
        }
        $payerIdentity = trim((string) ($order['user_id'] ?? ''));
        if ($status === PAYMENTS_ORDER_STATUS_SUCCESS) {
            $counts['success']++;
            $counts['successUnits'] += dent_bot_payment_order_quantity_for_offer($order, $offerRef);
            $received += $amount;
            if ($payerIdentity !== '' && !isset($unique[$payerIdentity])) {
                $unique[$payerIdentity] = true;
                $payers[] = [
                    'name' => (string) ($order['payer_name'] ?? ''),
                    'studentNumber' => $studentNumber,
                    'paidAt' => (string) (($order['verified_at'] ?? '') ?: ($order['paid_at'] ?? '')),
                    'amountRials' => $amount,
                    'orderToken' => (string) ($order['public_token'] ?? ''),
                ];
            }
        } elseif ($status === PAYMENTS_ORDER_STATUS_PENDING) {
            $counts['pending']++;
            if (dent_bot_payment_pending_reserves_slot($order)) {
                $counts['pendingUnits'] += dent_bot_payment_order_quantity_for_offer($order, $offerRef);
            }
            $pendingRials += $amount;
        } else {
            $counts['failed']++;
        }
    }
    $counts['uniquePayers'] = count($unique);
    return [
        'success' => true, 'contractVersion' => 'bot-commerce-v2', 'offerRef' => $offerRef,
        'counts' => $counts, 'receivedRials' => $received, 'pendingRials' => $pendingRials,
        'reservedUnits' => dent_bot_payment_reservation_state($orders, $offerRef, '', '')['reserved'],
        'payers' => $payers,
        'dateFrom' => $dateFrom > 0 ? gmdate('Y-m-d\TH:i:s\Z', $dateFrom) : '',
        'dateTo' => $dateTo > 0 ? gmdate('Y-m-d\TH:i:s\Z', $dateTo) : '',
    ];
}

function dent_bot_payment_transactions(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $query = mb_strtolower(dent_clean_text((string) ($payload['query'] ?? ''), 120), 'UTF-8');
    $offerRef = trim((string) ($payload['offerRef'] ?? ''));
    $status = trim((string) ($payload['status'] ?? ''));
    $originPlatform = trim((string) ($payload['originPlatform'] ?? ''));
    $gateway = trim((string) ($payload['gateway'] ?? ''));
    $dateFrom = strtotime((string) ($payload['dateFrom'] ?? '')) ?: 0;
    $dateTo = strtotime((string) ($payload['dateTo'] ?? '')) ?: 0;
    $page = max(0, (int) ($payload['page'] ?? 0));
    $limit = max(1, min(100, (int) ($payload['limit'] ?? 20)));
    $filtered = [];
    foreach (dent_bot_payment_orders() as $order) {
        $extra = dent_bot_payment_extra($order);
        $created = strtotime((string) ($order['created_at'] ?? '')) ?: 0;
        if (($offerRef !== '' && !dent_bot_payment_is_offer_order($order, $offerRef))
            || ($status !== '' && (string) ($order['status'] ?? '') !== $status)
            || ($originPlatform !== '' && (string) ($extra['bot_origin_platform'] ?? '') !== $originPlatform)
            || ($gateway !== '' && (string) ($order['gateway'] ?? '') !== $gateway)
            || ($dateFrom > 0 && $created < $dateFrom)
            || ($dateTo > 0 && $created > $dateTo)) {
            continue;
        }
        if ($query !== '') {
            $haystack = mb_strtolower(implode('|', [
                (string) ($order['payer_name'] ?? ''), (string) ($order['user_id'] ?? ''),
                (string) ($order['ref_id'] ?? ''), (string) ($order['authority'] ?? ''),
                (string) ($order['id'] ?? ''), (string) ($extra['bot_offer_title'] ?? ''),
                implode('|', array_map(static fn(array $item): string => (string) ($item['title'] ?? ''), dent_bot_payment_cart_items($order))),
            ]), 'UTF-8');
            if (!str_contains($haystack, $query)) {
                continue;
            }
        }
        $filtered[] = dent_bot_payment_order_payload($order, true);
    }
    $total = count($filtered);
    return [
        'success' => true, 'contractVersion' => 'bot-commerce-v2',
        'items' => array_slice($filtered, $page * $limit, $limit),
        'page' => $page, 'limit' => $limit, 'total' => $total,
    ];
}

function dent_bot_payment_transaction(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $orderId = max(0, (int) ($payload['orderId'] ?? 0));
    if ($orderId <= 0) {
        dent_error('سفارش پیدا نشد.', 404, ['code' => 'PAYMENT_ORDER_NOT_FOUND']);
    }
    $store = payments_read_store();
    $index = payments_find_order_index_by_id($store, $orderId);
    $order = $index >= 0 && is_array($store['orders'][$index] ?? null) ? $store['orders'][$index] : null;
    if (!is_array($order) || !dent_bot_payment_is_offer_order($order)) {
        dent_error('سفارش پیدا نشد.', 404, ['code' => 'PAYMENT_ORDER_NOT_FOUND']);
    }
    return [
        'success' => true,
        'contractVersion' => 'bot-commerce-v2',
        'order' => dent_bot_payment_order_payload($order, true),
    ];
}

function dent_bot_payment_update_transaction_status(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $orderId = max(0, (int) ($payload['orderId'] ?? 0));
    $status = trim((string) ($payload['status'] ?? ''));
    $note = dent_clean_text((string) ($payload['note'] ?? ''), 240);
    if ($orderId <= 0 || !in_array($status, [
        PAYMENTS_ORDER_STATUS_PENDING,
        PAYMENTS_ORDER_STATUS_FAILED,
        PAYMENTS_ORDER_STATUS_CANCELED,
        PAYMENTS_ORDER_STATUS_EXPIRED,
    ], true)) {
        dent_error('تغییر وضعیت معتبر نیست.', 422, ['code' => 'PAYMENT_STATUS_INVALID']);
    }
    if (mb_strlen($note, 'UTF-8') < 3) {
        dent_error('دلیل تغییر وضعیت را کوتاه و روشن بنویسید.', 422, ['code' => 'PAYMENT_STATUS_NOTE_REQUIRED']);
    }
    $actor = dent_normalize_student_number((string) ($owner['studentNumber'] ?? ''));
    $result = payments_with_store_lock(static function (array &$store) use ($orderId, $status, $note, $actor): array {
        $index = payments_find_order_index_by_id($store, $orderId);
        if ($index < 0 || !is_array($store['orders'][$index] ?? null)
            || !dent_bot_payment_is_offer_order($store['orders'][$index])) {
            return ['found' => false];
        }
        $order = $store['orders'][$index];
        $previous = (string) ($order['status'] ?? PAYMENTS_ORDER_STATUS_PENDING);
        if ($previous === PAYMENTS_ORDER_STATUS_SUCCESS) {
            dent_error('پرداخت تأییدشده با تغییر دستی وضعیت دست‌کاری نمی‌شود.', 409, ['code' => 'VERIFIED_PAYMENT_IMMUTABLE']);
        }
        $changedAt = dent_iso_now();
        $snapshot = is_array($order['gateway_response_snapshot'] ?? null) ? $order['gateway_response_snapshot'] : [];
        $history = is_array($snapshot['bot_owner_status_history'] ?? null) ? $snapshot['bot_owner_status_history'] : [];
        $history[] = [
            'actor' => $actor,
            'at' => $changedAt,
            'previousStatus' => $previous,
            'newStatus' => $status,
            'note' => $note,
            'source' => 'bot-owner-manual',
        ];
        $snapshot['bot_owner_status_history'] = array_slice($history, -40);
        $order['status'] = $status;
        $order['updated_at'] = $changedAt;
        $order['gateway_response_snapshot'] = $snapshot;
        $store['orders'][$index] = $order;
        return ['found' => true, 'order' => $order, 'previousStatus' => $previous];
    });
    if (empty($result['found']) || !is_array($result['order'] ?? null)) {
        dent_error('سفارش پیدا نشد.', 404, ['code' => 'PAYMENT_ORDER_NOT_FOUND']);
    }
    return [
        'success' => true,
        'contractVersion' => 'bot-commerce-v2',
        'manual' => true,
        'previousStatus' => (string) ($result['previousStatus'] ?? ''),
        'order' => dent_bot_payment_order_payload($result['order'], true),
    ];
}

function dent_bot_payment_directory(array $owner, string $platform, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    dent_bot_payment_require_v2($payload);
    $query = mb_strtolower(dent_clean_text((string) ($payload['query'] ?? ''), 120), 'UTF-8');
    $limit = max(1, min(500, (int) ($payload['limit'] ?? 100)));
    $links = dent_bot_store_read(static fn(array $store): array => ['links' => $store['links'] ?? []]);
    $byStudent = [];
    foreach ($links['links'] ?? [] as $identityHash => $link) {
        if (!is_array($link) || (string) ($link['platform'] ?? '') !== $platform || !dent_bot_link_auth_complete($link)) {
            continue;
        }
        $student = dent_normalize_student_number((string) ($link['studentNumber'] ?? ''));
        if ($student === '') {
            continue;
        }
        $platformId = dent_decrypt_secret_text($link['platformUserIdEncrypted'] ?? null);
        if (preg_match('/^[0-9]{1,24}$/', $platformId) === 1) {
            $byStudent[$student] = $platformId;
        }
    }
    $items = [];
    foreach (dent_list_public_users() as $user) {
        $student = dent_normalize_student_number((string) ($user['studentNumber'] ?? ''));
        $name = (string) ($user['name'] ?? '');
        $cohort = (string) ($user['cohortKey'] ?? '');
        if ($query !== '' && !str_contains(mb_strtolower($name . '|' . $student, 'UTF-8'), $query)) {
            continue;
        }
        $items[] = [
            'name' => $name, 'studentNumber' => $student, 'cohortKey' => $cohort,
            'role' => (string) ($user['role'] ?? 'student'),
            'platformUserId' => (string) ($byStudent[$student] ?? ''),
        ];
        if (count($items) >= $limit) {
            break;
        }
    }
    return ['success' => true, 'contractVersion' => 'bot-commerce-v2', 'items' => $items];
}


require_once __DIR__ . '/bot_cart_payments.php';

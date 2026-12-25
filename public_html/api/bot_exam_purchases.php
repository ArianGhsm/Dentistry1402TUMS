<?php
declare(strict_types=1);

require_once __DIR__ . '/payments_store.php';

/**
 * Owner-only, read-only feed of successful website exam purchases.
 *
 * Bot orders already have their own durable owner deliveries. Exam orders are
 * paid on the website, so the bots poll this feed and keep a single, always
 * current list message in the owner's private chat.
 */
const DENT_BOT_EXAM_PURCHASES_CONTRACT = 'site-exam-purchases-v1';

/** Exam access is a payment collection opened from the `/exams/pay/` page. */
function dent_bot_exam_purchase_is_exam_order(array $order): bool
{
    $extra = is_array($order['extra_form_data'] ?? null) ? $order['extra_form_data'] : [];
    return (string) ($extra['_source'] ?? '') === 'collection'
        && str_starts_with((string) ($extra['_return_path'] ?? ''), '/exams/');
}

/** Cheap change marker: lets an idle poll skip decoding the payment store. */
function dent_bot_exam_purchases_revision(): string
{
    $path = payments_store_path();
    clearstatcache(true, $path);
    $stat = is_file($path) ? @stat($path) : false;
    return $stat === false
        ? ''
        : substr(hash('sha256', $stat['ino'] . ':' . $stat['size'] . ':' . $stat['mtime']), 0, 32);
}

function dent_bot_exam_purchase_title(array $order): string
{
    $title = dent_clean_text((string) ($order['extra_form_data']['collection_title'] ?? ''), 160);
    $title = trim((string) preg_replace('/^دسترسی\s+(?:کامل\s+)?به\s+/u', '', $title));
    return $title !== '' ? $title : 'آزمون سایت';
}

/** @return array<string,mixed> */
function dent_bot_exam_purchase_payload(array $order, int $verifiedEpoch): array
{
    $studentNumber = dent_normalize_student_number((string) ($order['payer_student_number'] ?? ''));
    if ($studentNumber === '') {
        $studentNumber = dent_normalize_student_number((string) ($order['user_id'] ?? ''));
    }
    return [
        'orderId' => (int) ($order['id'] ?? 0),
        'title' => dent_bot_exam_purchase_title($order),
        'payerName' => (string) ($order['payer_name'] ?? ''),
        'studentNumber' => $studentNumber,
        'amountRials' => max(0, (int) ($order['amount'] ?? 0)),
        'trackingRef' => (string) (($order['ref_id'] ?? '') ?: ($order['authority'] ?? '')),
        'verifiedAt' => date('c', $verifiedEpoch),
        'verifiedEpoch' => $verifiedEpoch,
    ];
}

function dent_bot_exam_purchases(array $owner, array $payload): array
{
    dent_bot_payment_require_owner($owner);
    if ((string) ($payload['contractVersion'] ?? '') !== DENT_BOT_EXAM_PURCHASES_CONTRACT) {
        dent_error('نسخه قرارداد خریدهای آزمون معتبر نیست.', 409, ['code' => 'EXAM_PURCHASES_CONTRACT_REQUIRED']);
    }

    // Read the marker before the store: a concurrent write can only make the
    // next poll look again, never hide a purchase.
    $revision = dent_bot_exam_purchases_revision();
    $response = [
        'success' => true,
        'contractVersion' => DENT_BOT_EXAM_PURCHASES_CONTRACT,
        'revision' => $revision,
    ];
    if ($revision !== '' && hash_equals($revision, trim((string) ($payload['knownRevision'] ?? '')))) {
        return $response + ['unchanged' => true];
    }

    $limit = max(1, min(50, (int) ($payload['limit'] ?? 15)));
    $todayStart = (new DateTimeImmutable('now', new DateTimeZone('Asia/Tehran')))->setTime(0, 0)->getTimestamp();
    $total = ['count' => 0, 'amountRials' => 0];
    $today = ['count' => 0, 'amountRials' => 0];
    $purchases = [];
    foreach (payments_read_store()['orders'] ?? [] as $order) {
        if (!is_array($order)
            || (string) ($order['status'] ?? '') !== PAYMENTS_ORDER_STATUS_SUCCESS
            || !dent_bot_exam_purchase_is_exam_order($order)) {
            continue;
        }
        $epoch = 0;
        foreach (['verified_at', 'paid_at', 'updated_at', 'created_at'] as $field) {
            $epoch = payments_timestamp_or_null((string) ($order[$field] ?? '')) ?? 0;
            if ($epoch > 0) {
                break;
            }
        }
        $amount = max(0, (int) ($order['amount'] ?? 0));
        $total['count']++;
        $total['amountRials'] += $amount;
        if ($epoch >= $todayStart) {
            $today['count']++;
            $today['amountRials'] += $amount;
        }
        $purchases[] = [$epoch, (int) ($order['id'] ?? 0), $order];
    }
    usort($purchases, static fn(array $left, array $right): int => [$right[0], $right[1]] <=> [$left[0], $left[1]]);

    return $response + [
        'unchanged' => false,
        'items' => array_map(
            static fn(array $entry): array => dent_bot_exam_purchase_payload($entry[2], $entry[0]),
            array_slice($purchases, 0, $limit)
        ),
        'today' => $today,
        'total' => $total,
    ];
}

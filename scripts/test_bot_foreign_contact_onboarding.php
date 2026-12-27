<?php
declare(strict_types=1);

// Telegram users with a foreign number: no SMS code, but still a payable identity.
$testRoot = sys_get_temp_dir() . '/dent-bot-foreign-contact-' . bin2hex(random_bytes(5));
putenv('DENT_STORAGE_ROOT=' . $testRoot);
putenv('DENT_SERVER_ONLY_ROOT=' . $testRoot . '/server-only');
putenv('DENT_AUTH_SECRET_KEY=' . base64_encode(str_repeat('f', 32)));
require_once __DIR__ . '/../public_html/api/bot_store.php';
restore_error_handler();
restore_exception_handler();

function foreign_contact_assert(bool $value, string $label): void
{
    if (!$value) throw new RuntimeException('FAIL: ' . $label);
    echo 'PASS: ' . $label . PHP_EOL;
}
function foreign_contact_cleanup(string $path): void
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
    foreach (['+96170123456' => '+96170123456', '9613123456' => '+9613123456', '+98 912 123 4567' => '',
        '989121234567' => '', '09121234567' => '', '' => '', '12' => ''] as $input => $expected) {
        foreign_contact_assert(dent_bot_foreign_phone_from_telegram_contact((string) $input) === $expected, 'contact "' . $input . '"');
    }
    foreign_contact_assert(dent_bot_contact_phone('+9613123456') === '+9613123456', 'a Lebanese number is not rewritten to an Iranian one');
    foreign_contact_assert(dent_bot_contact_phone('+989121234567') === '+989121234567', 'Iranian phone is unchanged');
    foreign_contact_assert(dent_bot_mask_contact_phone('+989121234567') === dent_mask_phone_number('+989121234567'), 'Iranian mask is unchanged');

    dent_bot_persistence_initialize(
        dent_bot_store_path(), dent_bot_store_default(), 'dent_bot_store_normalize', 'foreign-contact-test-init'
    );
    $result = dent_bot_onboarding_request_otp('telegram', '123460', [
        'phoneNumber' => '9613123456', 'contactVerified' => true,
        'profile' => [
            'firstName' => 'Foreign', 'lastName' => 'Student', 'major' => 'دندانپزشکی', 'province' => 'تهران',
            'institution' => 'دانشگاه علوم پزشکی تهران', 'entryYear' => '۱۴۰۲', 'entryTerm' => 'نیمسال اول',
            'courseType' => 'بین الملل', 'admissionType' => 'نیمسال اول (بین الملل)', 'studentNumber' => '',
        ],
    ]);
    foreign_contact_assert(($result['complete'] ?? false) === true && $result['otpRequired'] === false, 'foreign own contact completes without a code');
    foreign_contact_assert(dent_bot_onboarding_status('telegram', '123460')['complete'] === true, 'profile is stored');
    $raw = (string) file_get_contents($testRoot . '/integrations/bot_links.json');
    foreign_contact_assert(!str_contains($raw, '9613123456'), 'phone is encrypted at rest');

    $payer = dent_bot_verified_onboarding_payment_user('telegram', '123460');
    foreign_contact_assert(is_array($payer) && $payer['phoneNumber'] === '+9613123456', 'foreign profile is a payable identity');
    $payerPhone = dent_bot_payment_payer_phone($payer['phoneNumber']);
    foreign_contact_assert(payments_normalize_stored_payer_phone($payerPhone) === '+9613123456', 'order keeps the foreign phone');
    foreign_contact_assert(dent_bot_payment_gateway_mobile($payerPhone) === '', 'gateway never receives a foreign mobile');
    foreign_contact_assert(dent_bot_payment_gateway_mobile('09121234567') === '09121234567'
        && dent_bot_payment_payer_phone('+989121234567') === '09121234567', 'Iranian payer phone is unchanged');
    echo 'OK' . PHP_EOL;
} finally {
    foreign_contact_cleanup($testRoot);
}

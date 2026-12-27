<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli' || getenv('DENT_APP_ENV') !== 'test') {
    exit(2);
}
require_once dirname(__DIR__) . '/public_html/api/payments_store.php';
require_once dirname(__DIR__) . '/public_html/api/content_tools_store.php';
require_once dirname(__DIR__) . '/public_html/api/html_uploader_store.php';
require_once dirname(__DIR__) . '/public_html/api/endosim_catalog.php';

$owner = dent_owner_student_number();
$auth = dent_auth_store_seed_payload();
foreach ([$owner => 'owner', '40211900001' => 'student'] as $number => $role) {
    $number = (string) $number;
    $auth['users'][$number] = ['studentNumber' => $number, 'name' => 'Test ' . $role, 'role' => $role,
        'passwordHash' => password_hash('shop-test-password', PASSWORD_BCRYPT, ['cost' => 4]), 'cohortKey' => dent_primary_cohort_key(),
        'phoneNumber' => '', 'phoneVerifiedAt' => '', 'phoneLoginEnabled' => false];
}
dent_write_auth_store_payload($auth);

$slugs = array_column(array_slice(endo_tools_catalog(), 0, 3), 'slug');
payments_with_store_lock(static function (array &$store) use ($slugs): void {
    endo_tools_import_into_store($store);
    foreach ($store['items'] as &$item) {
        if ($item['slug'] === $slugs[0]) {
            $item['max_quantity_per_order'] = 3;
            $item['capacity'] = 50;
            $item['rating_count'] = 4;
            $item['rating_average'] = 4.5;
            $item['reviews'] = [['name' => 'Reviewer', 'rating' => 5, 'text' => 'review text']];
            $item['discount_codes'] = [['code' => 'KEEP10', 'type' => 'percent', 'amount' => 10, 'is_active' => true]];
            $item['price'] = 1000;
        } elseif ($item['slug'] === $slugs[1]) {
            $item['status'] = PAYMENTS_ITEM_STATUS_INACTIVE;
        } elseif ($item['slug'] === $slugs[2]) {
            $item['status'] = PAYMENTS_ITEM_STATUS_DELETED;
        }
    }
});

$now = date('c', time() - 86400);
$paste = static fn(string $token, array $more = []): array => array_merge(['id' => 'ps-' . $token, 'token' => $token, 'title' => 'SECRET-TITLE',
    'body' => 'SECRET-BODY', 'language' => 'plain', 'status' => 'active', 'createdAt' => $now, 'updatedAt' => $now], $more);
$file = static fn(string $token, array $more = []): array => array_merge(['id' => 'uf-' . $token, 'token' => $token, 'title' => 'SECRET-TITLE',
    'description' => 'SECRET-NOTE', 'originalName' => 'SECRET-NAME.pdf', 'storageDriver' => CONTENT_FILE_STORAGE_DOWNLOAD_HOST,
    'remoteUrl' => 'https://dl.example.test/SECRET-PATH.pdf', 'remotePublicUrl' => 'https://dl.example.test/SECRET-PATH.pdf',
    'remoteRelativePath' => 'x/SECRET-PATH.pdf', 'storedName' => 'x.pdf', 'extension' => 'pdf', 'sizeBytes' => 10,
    'status' => 'active', 'uploadedAt' => $now, 'updatedAt' => $now], $more);
$locked = ['passwordHash' => password_hash('open', PASSWORD_BCRYPT, ['cost' => 4])];
$past = ['expiresAt' => date('c', time() - 3600)];
content_with_store_lock(static function (array &$store) use ($paste, $file, $locked, $past): void {
    foreach (['open' => [], 'locked' => $locked, 'expired' => $past, 'hidden' => ['status' => 'hidden']] as $name => $more) {
        $store['pastes']['ps-paste' . $name . '0001'] = $paste('paste' . $name . '0001', $more);
        $store['files']['uf-file' . $name . '00001'] = $file('file' . $name . '00001', $more);
    }
});

html_uploader_with_store_lock(static function (array &$store): void {
    @mkdir(html_uploader_pages_dir(), 0770, true);
    foreach (['old' => 40, 'recent' => 5] as $name => $days) {
        $stored = str_pad($name, 32, 'a') . '.html';
        file_put_contents(html_uploader_pages_dir() . '/' . $stored, '<p>x</p>');
        $store['pages']['hp-' . $name] = ['id' => 'hp-' . $name, 'token' => 'page' . $name . '00000001', 'title' => $name, 'storedName' => $stored,
            'originalName' => 'a.html', 'sizeBytes' => 8, 'status' => 'active', 'createdAt' => date('c', time() - ($days + 1) * 86400),
            'expiresAt' => date('c', time() - $days * 86400)];
    }
});
echo json_encode(['owner' => $owner, 'student' => '40211900001', 'slugs' => $slugs]);

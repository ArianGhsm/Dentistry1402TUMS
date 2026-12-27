<?php
declare(strict_types=1);

// The site home shows seven days from today, although the weekly digest starts next Saturday.
$root = sys_get_temp_dir() . '/dent-upcoming-' . bin2hex(random_bytes(6));
mkdir($root . '/storage', 0700, true);
putenv('DENT_STORAGE_ROOT=' . $root . '/storage');
putenv('DENT_SERVER_ONLY_ROOT=' . $root . '/server-only');
putenv('DENT_SESSION_SAVE_PATH=' . $root . '/sessions');
require_once __DIR__ . '/../public_html/api/auth_store.php';
require_once __DIR__ . '/../public_html/api/classops_stage2/digests.php';

function check(bool $ok, string $label): void
{
    if (!$ok) {
        fwrite(STDERR, "FAIL: {$label}\n");
        exit(1);
    }
    echo "PASS: {$label}\n";
}

$user = ['studentNumber' => '49900000001', 'name' => 'کاربر آزمایشی', 'role' => 'student', 'cohortKey' => 'dentistry-1402', 'cohort' => 'dentistry-1402'];
foreach (['2026-12-26' => 'Saturday', '2026-12-27' => 'Sunday', '2026-12-31' => 'Thursday', '2027-01-01' => 'Friday'] as $date => $name) {
    $upcoming = classops_stage2_upcoming($user, $date . 'T08:00:00Z');
    $schedule = [];
    foreach ($upcoming['sections'] as $section) {
        if ($section['key'] === 'schedule') {
            $schedule = $section['items'];
        }
    }
    $days = array_map(static fn(array $item): string => (string) $item['timing']['localDate'], $schedule);
    $expected = [];
    for ($i = 0; $i < 7; $i++) {
        $expected[] = (new DateTimeImmutable($date))->modify("+{$i} days")->format('Y-m-d');
    }
    check($days === $expected, "{$name}: seven consecutive days starting today");
    foreach ($schedule as $index => $item) {
        check($index === 1 || !str_contains((string) $item['description'], 'برای فردا'), "{$name}: only tomorrow is called tomorrow");
    }
}
$iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS), RecursiveIteratorIterator::CHILD_FIRST);
foreach ($iterator as $item) {
    $item->isDir() ? @rmdir($item->getPathname()) : @unlink($item->getPathname());
}
@rmdir($root);

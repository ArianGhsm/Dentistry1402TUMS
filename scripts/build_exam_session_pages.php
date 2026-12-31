<?php
declare(strict_types=1);

/** Writes public_html/exams/<course>/<exam>/index.html for every exam in exams_by_session_data.php. */

require_once __DIR__ . '/../public_html/api/exams_store.php';
require_once __DIR__ . '/../public_html/api/exams_by_session_overrides.php';

$check = in_array('--check', $argv, true);
$root = __DIR__ . '/../public_html/exams/';
$templatePath = $root . 'ent-final-sample/session-01/index.html';
$template = (string) file_get_contents($templatePath);
$courses = dent_exams_catalog('shared')['courses'] ?? [];
$escape = static fn(string $text): string => htmlspecialchars($text, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
$wanted = [];

foreach (DENT_EXAMS_BY_SESSION as $courseSlug => $config) {
    foreach ($courses[$courseSlug]['exams'] ?? [] as $exam) {
        if (!isset($config['entries'][$exam['slug']])) {
            continue;
        }
        $html = $template;
        $replacements = [
            '~<title>.*?</title>~s' => '<title>' . $escape($exam['title']) . '</title>',
            '~(<meta name="description" content=")[^"]*~' => '${1}' . $escape($exam['description']),
            '~data-exams-course="[^"]*" data-exams-exam="[^"]*"~' => 'data-exams-course="' . $courseSlug . '" data-exams-exam="' . $exam['slug'] . '"',
            '~<a class="back-btn" href="[^"]*">[^<]*~' => '<a class="back-btn" href="' . $exam['backHref'] . '">' . $escape($exam['backLabel']),
        ];
        foreach ($replacements as $pattern => $replacement) {
            $html = (string) preg_replace($pattern, $replacement, $html, -1, $count);
            if ($count !== 1) {
                fwrite(STDERR, "FAIL: template {$templatePath} does not match {$pattern}\n");
                exit(1);
            }
        }
        $wanted[$root . $courseSlug . '/' . $exam['slug'] . '/index.html'] = $html;
    }
}

$stale = [];
foreach ($wanted as $path => $html) {
    if (is_file($path) && file_get_contents($path) === $html) {
        continue;
    }
    $stale[] = $path;
    if (!$check) {
        if (!is_dir(dirname($path))) {
            mkdir(dirname($path), 0755, true);
        }
        file_put_contents($path, $html, LOCK_EX);
    }
}
foreach (array_keys(DENT_EXAMS_BY_SESSION) as $courseSlug) {
    foreach (glob($root . $courseSlug . '/{session,topic}-*/index.html', GLOB_BRACE) ?: [] as $path) {
        if (!isset($wanted[$path])) {
            fwrite(STDERR, "FAIL: page without an exam: {$path}\n");
            exit(1);
        }
    }
}
if ($check && $stale !== []) {
    fwrite(STDERR, 'FAIL: ' . count($stale) . " session exam pages are stale. Run php scripts/build_exam_session_pages.php.\n");
    exit(1);
}
echo ($check ? 'PASS: ' : 'Written ' . count($stale) . ' of ') . count($wanted) . " session exam pages.\n";

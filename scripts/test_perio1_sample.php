<?php
declare(strict_types=1);

require_once __DIR__ . '/../public_html/api/exams_store.php';
require_once __DIR__ . '/../public_html/api/dentistry_curriculum.php';
require_once __DIR__ . '/../public_html/api/exams_perio1_sample_data.php';

function perio1_assert(bool $ok, string $message): void
{
    if (!$ok) {
        throw new RuntimeException($message);
    }
}

$slug = 'perio-theory-1-final-sample';
$public = __DIR__ . '/../public_html';
$counts = ['final-96' => 32, 'sample-1' => 50, 'sample-2' => 45, 'midterm-96' => 37];
foreach ([9, 9, 9, 11, 5, 14, 14, 9, 5, 13, 3, 6, 8, 9, 4] as $index => $count) {
    $counts[sprintf('session-%02d', $index + 1)] = $count;
}
$counts['other-questions'] = 36;

$course = dent_exams_catalog('shared')['courses'][$slug] ?? null;
perio1_assert(is_array($course) && array_column($course['exams'], 'questionCount', 'slug') === $counts, 'catalog');
$settings = dent_exams_course_default_setting('shared', $slug);
perio1_assert($settings['paymentMode'] === 'paid' && $settings['amount'] === 450000, 'entitlement');
$unit = dent_dentistry_curriculum_find_unit_by_exam_course_slug($slug);
perio1_assert(($unit['key'] ?? '') === 'perio-theory-1' && (int) ($unit['termNumber'] ?? 0) === 7, 'unit');

$media = 0;
foreach ($counts as $examSlug => $count) {
    $payload = dent_exams_perio1_sample_runtime_exam_payload('shared', $slug, $examSlug);
    perio1_assert(count($payload['questions'] ?? []) === $count, $examSlug . ' count');
    $isSession = str_starts_with($examSlug, 'session-') || $examSlug === 'other-questions';
    $unscored = [];
    foreach ($payload['questions'] as $index => $question) {
        $id = $examSlug . ' #' . ($index + 1);
        perio1_assert(count(array_filter($question['optionRationales'])) === 4 && $question['topic'] !== '', $id . ' content');
        $noticeLabels = array_column($question['answerSections'], 'label');
        perio1_assert(in_array('وضعیت نمره‌دهی', $noticeLabels, true) === ($question['correctIndex'] === null), $id . ' notice');
        if ($question['correctIndex'] === null) {
            $unscored[] = $index + 1;
        } else {
            $answer = ['الف', 'ب', 'ج', 'د'][$question['correctIndex']] . ') ' . $question['options'][$question['correctIndex']];
            perio1_assert($question['answerMeta'][0]['value'] === $answer, $id . ' key');
        }
        perio1_assert(($question['sourceLabel'] ?? '') !== '' || !$isSession, $id . ' source');
        foreach ($question['media'] ?? [] as $item) {
            perio1_assert($item['alt'] !== '' && is_file($public . $item['src']), $id . ' media');
            $media += $isSession ? 0 : 1;
        }
    }
    perio1_assert($unscored === (['sample-1' => [2, 49], 'other-questions' => [11, 21]][$examSlug] ?? []), $examSlug . ' unscored');
    $html = (string) file_get_contents($public . '/exams/' . $slug . '/' . $examSlug . '/index.html');
    perio1_assert(
        str_contains($html, 'data-exams-course="' . $slug . '"')
        && str_contains($html, 'data-exams-exam="' . $examSlug . '"')
        && str_contains($html, 'exam-bootstrap.js'),
        $examSlug . ' route'
    );
}
perio1_assert($media === 5, 'images');

$placed = [];
foreach (dent_exams_perio1_sample_source()['sessions'] as $session) {
    foreach ($session['questions'] as $question) {
        $placed[] = implode('#', $question);
    }
}
perio1_assert(count($placed) === 128 && count(array_unique($placed)) === 128, 'session split');
$labels = [];
foreach (array_slice(array_keys($counts), 4) as $examSlug) {
    array_push($labels, ...array_column(dent_exams_perio1_sample_questions($examSlug), 'sourceLabel'));
}
perio1_assert(count($labels) === 164 && count(array_unique($labels)) === 164, 'session and other exams hold every question once');
perio1_assert(dent_exams_perio1_sample_questions('final-96')[3]['correctIndex'] === 2, 'independent key wins over the scan mark');
perio1_assert(dent_exams_perio1_sample_runtime_exam_payload('other', $slug, 'final-96') === null, 'cohort');
perio1_assert(dent_exams_perio1_sample_runtime_exam_payload('shared', 'other', 'final-96') === null, 'course');

echo "PASS: 4 perio sets, 164 questions, 15 session exams and the rest, one paid entitlement, term 7.\n";

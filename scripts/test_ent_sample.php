<?php
declare(strict_types=1);

require_once __DIR__ . '/../public_html/api/exams_store.php';
require_once __DIR__ . '/../public_html/api/dentistry_curriculum.php';
require_once __DIR__ . '/../public_html/api/exams_ent_sample_data.php';
require_once __DIR__ . '/../public_html/api/exams_ent_by_session.php';

function ent_assert(bool $ok, string $message): void
{
    if (!$ok) {
        throw new RuntimeException($message);
    }
}

$slug = 'ent-final-sample';
$sets = [
    'class-group-52' => ['count' => 52, 'unscored' => [], 'answerMetaIndex' => 0],
    'pardis-prediction' => ['count' => 16, 'unscored' => [], 'answerMetaIndex' => 0],
    'dentistry-95' => ['count' => 27, 'unscored' => [4, 5]],
    'medicine-97' => ['count' => 26, 'unscored' => [1, 5, 21]],
    'online-20' => ['count' => 20, 'unscored' => [14, 20]],
    'medical-main-54' => ['count' => 54, 'unscored' => [27, 36, 50, 53], 'answerMetaIndex' => 0],
    'medical-practice-131' => ['count' => 131, 'unscored' => [75, 108, 118, 125], 'answerMetaIndex' => 0],
    'medical-recall-26' => ['count' => 26, 'unscored' => range(1, 26), 'recall' => true, 'rationales' => 0],
];
foreach (dent_exams_ent_session_exams() as $examSlug => $session) {
    $sets[$examSlug] = ['count' => $session['count'], 'unscored' => [], 'session' => true];
}

$course = dent_exams_catalog('shared')['courses'][$slug] ?? null;
ent_assert(is_array($course) && array_column($course['exams'], 'slug') === array_keys($sets), 'catalog');
$settings = dent_exams_course_default_setting('shared', $slug);
ent_assert($settings['paymentMode'] === 'paid' && $settings['amount'] === 450000, 'entitlement');
$unit = dent_dentistry_curriculum_find_unit_by_exam_course_slug($slug);
ent_assert(($unit['key'] ?? '') === 'ent' && (int) ($unit['termNumber'] ?? 0) === 7, 'unit');

foreach ($sets as $examSlug => $expected) {
    $payload = dent_exams_ent_sample_runtime_exam_payload('shared', $slug, $examSlug);
    ent_assert(count($payload['questions'] ?? []) === $expected['count'], $examSlug . ' count');
    ent_assert($payload['questionCount'] === $expected['count'], $examSlug . ' questionCount');
    $unscored = [];
    foreach ($payload['questions'] as $index => $question) {
        $id = $examSlug . ' #' . ($index + 1);
        $recall = $expected['recall'] ?? false;
        ent_assert($question['number'] === $index + 1 && count(array_unique($question['options'])) === ($recall ? 0 : 4), $id . ' options');
        ent_assert(count(array_filter($question['optionRationales'])) === ($expected['rationales'] ?? 4), $id . ' rationales');
        ent_assert($question['reference'] !== '' && $question['topic'] !== '', $id . ' reference');
        ent_assert(!str_contains($question['question'], 'خط کشیده شده'), $id . ' reader annotation in stem');
        if ($recall) {
            ent_assert(!empty($question['answerSummary']) && $payload['learningOnly'] === true, $id . ' recall answer');
            $unscored[] = $index + 1;
            continue;
        }
        $noticeLabels = array_column($question['answerSections'], 'label');
        ent_assert(in_array('وضعیت نمره‌دهی', $noticeLabels, true) === ($question['correctIndex'] === null), $id . ' notice');
        if ($question['correctIndex'] === null) {
            $unscored[] = $index + 1;
        } else {
            $letter = ['الف', 'ب', 'ج', 'د'][$question['correctIndex']];
            $answer = $letter . ') ' . $question['options'][$question['correctIndex']];
            if ($expected['session'] ?? false) {
                ent_assert(in_array($answer, array_column($question['answerMeta'], 'value'), true), $id . ' key');
                ent_assert($question['sourceLabel'] !== '', $id . ' source');
            } else {
                ent_assert($question['answerMeta'][$expected['answerMetaIndex'] ?? 2]['value'] === $answer, $id . ' key');
            }
        }
    }
    ent_assert($unscored === $expected['unscored'], $examSlug . ' unscored');
    $html = file_get_contents(__DIR__ . '/../public_html/exams/' . $slug . '/' . $examSlug . '/index.html');
    ent_assert(
        str_contains($html, 'data-exams-course="' . $slug . '"')
        && str_contains($html, 'data-exams-exam="' . $examSlug . '"')
        && str_contains($html, 'exam-bootstrap.js'),
        $examSlug . ' route'
    );
}

$placed = [];
foreach (DENT_EXAMS_ENT_SESSIONS as $number => $session) {
    foreach ($session['questions'] as $sourceSlug => $sourceNumbers) {
        foreach ($sourceNumbers as $sourceNumber) {
            $id = $sourceSlug . ' #' . $sourceNumber;
            ent_assert(!isset($placed[$id]), $id . ' is in two sessions');
            $placed[$id] = $number;
        }
    }
}
ent_assert(array_keys(DENT_EXAMS_ENT_SESSIONS) === range(1, 12) && count($placed) === 260, 'session split');

ent_assert(dent_exams_ent_sample_questions('dentistry-95')[0]['correctIndex'] === 1, 'independent key wins over the scan mark');
ent_assert(dent_exams_ent_sample_questions('class-group-52')[18]['correctIndex'] === 3, 'independent key wins over the photo mark');
ent_assert(dent_exams_ent_sample_runtime_exam_payload('other', $slug, 'online-20') === null, 'cohort');
ent_assert(dent_exams_ent_sample_runtime_exam_payload('shared', 'other', 'online-20') === null, 'course');

echo "PASS: 8 ENT sets, 352 questions, 12 session exams, one paid entitlement, term 7.\n";

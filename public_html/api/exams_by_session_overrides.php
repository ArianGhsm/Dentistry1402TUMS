<?php
declare(strict_types=1);

require_once __DIR__ . '/exams_by_session_data.php';

const DENT_EXAMS_BY_SESSION_CATALOG = 'shared';
const DENT_EXAMS_BY_SESSION_ADDED_AT = '2026-12-31T16:00:00+03:30';

function dent_exams_by_session_fa_number(int $number): string
{
    return strtr((string) $number, ['0' => '۰', '1' => '۱', '2' => '۲', '3' => '۳', '4' => '۴', '5' => '۵', '6' => '۶', '7' => '۷', '8' => '۸', '9' => '۹']);
}

/** @return array<string,mixed> one catalog row, without its questions */
function dent_exams_by_session_exam(array $course, string $examSlug): array
{
    $config = DENT_EXAMS_BY_SESSION[$course['slug']];
    $entry = $config['entries'][$examSlug];
    $path = (string) $course['path'];
    $review = !empty($entry['review']);
    $count = array_sum(array_map('count', $entry['questions']));
    $detail = $entry['topic'] !== '' ? $entry['topic'] : ($entry['professor'] !== '' ? 'استاد ' . $entry['professor'] : '');
    $label = $entry['label']
        . ($detail !== '' ? ' | ' . $detail : '')
        . ($review ? ' (مرور بدون گزینه)' : '')
        . ' — ' . dent_exams_by_session_fa_number($count) . ' سؤال';
    $description = ($review ? 'سؤال‌های بدون گزینهٔ ' : 'سؤال‌های مربوط به ') . $entry['label']
        . ($entry['professor'] !== '' ? ' (استاد ' . $entry['professor'] . ')' : '')
        . ' از آزمون‌های این مجموعه؛ کنار هر سؤال نوشته شده از کدام آزمون آمده است.';
    $badge = empty($config['byTopic']) ? 'جلسه به جلسه' : 'مبحث به مبحث';

    return [
        'slug' => $examSlug,
        'questionCount' => $count,
        'label' => $label,
        'title' => $label . ' | ' . $config['short'],
        'subtitle' => $description,
        'description' => $description,
        'eyebrow' => $config['short'] . ' | ' . $badge,
        'ctaLabel' => $review ? 'شروع مرور' : 'انتخاب حالت و شروع آزمون',
        'backLabel' => 'بازگشت به نمونه‌سؤالات ' . $config['short'],
        'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
        'siteSubtitle' => 'آزمون‌ها',
        'siteBadge' => $badge,
        'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
        'path' => $path . $examSlug . '/',
        'backHref' => $path,
        'autoAdvance' => !$review,
        'learningOnly' => $review,
        'attemptable' => true,
        'comingSoon' => false,
        'countsTowardStats' => true,
        'addedAt' => DENT_EXAMS_BY_SESSION_ADDED_AT,
    ];
}

function dent_exams_apply_by_session_catalog_overrides(array $bank): array
{
    foreach (DENT_EXAMS_BY_SESSION as $courseSlug => $config) {
        $course = $bank['catalogs'][DENT_EXAMS_BY_SESSION_CATALOG]['courses'][$courseSlug] ?? null;
        if (!is_array($course) || !is_array($course['exams'] ?? null)) {
            continue;
        }
        foreach (array_keys($config['entries']) as $examSlug) {
            $course['exams'][] = dent_exams_by_session_exam($course, $examSlug);
        }
        $byTopic = !empty($config['byTopic']);
        $course['badge'] .= $byTopic ? ' + مبحث به مبحث' : ' + جلسه به جلسه';
        $course['cardDescription'] .= $byTopic
            ? ' سؤال‌ها مبحث به مبحث هم جدا شده‌اند.'
            : ' سؤال‌ها جلسه به جلسه هم جدا شده‌اند.';
        $course['heroDescription'] .= $byTopic
            ? ' همین سؤال‌ها در انتهای فهرست، مبحث به مبحث هم آمده‌اند.'
            : ' سؤال‌هایی که مربوط بودنشان به یک جلسه مشخص است، در انتهای فهرست جلسه به جلسه هم آمده‌اند.';
        $bank['catalogs'][DENT_EXAMS_BY_SESSION_CATALOG]['courses'][$courseSlug] = $course;
    }

    return $bank;
}

/**
 * @param callable(string):array<string,mixed> $loadExam returns a source exam of the same course with its questions
 */
function dent_exams_by_session_runtime_exam_payload(
    string $catalogKey,
    string $courseSlug,
    string $examSlug,
    callable $loadExam
): ?array {
    $config = $catalogKey === DENT_EXAMS_BY_SESSION_CATALOG ? (DENT_EXAMS_BY_SESSION[$courseSlug] ?? null) : null;
    $entry = $config['entries'][$examSlug] ?? null;
    if ($entry === null) {
        return null;
    }

    $review = !empty($entry['review']);
    $questions = [];
    foreach ($entry['questions'] as $sourceSlug => $sourceNumbers) {
        $source = $loadExam((string) $sourceSlug);
        $sourceLabel = $config['labels'][$sourceSlug] ?? (string) ($source['label'] ?? '');
        foreach ($sourceNumbers as $sourceNumber) {
            $question = $source['questions'][$sourceNumber - 1] ?? null;
            if (!is_array($question)) {
                return null;
            }
            $key = $config['keys'][$sourceSlug][$sourceNumber] ?? ($question['correctIndex'] ?? null);
            $options = is_array($question['options'] ?? null) ? $question['options'] : [];
            if ($review ? $options !== [] : (!is_int($key) || !isset($options[$key]))) {
                return null;
            }
            $label = $sourceLabel . '، سؤال ' . dent_exams_by_session_fa_number($sourceNumber);
            $question['correctIndex'] = $key;
            $question['number'] = count($questions) + 1;
            $question['sourceLabel'] = $label;
            $question['answerMeta'][] = ['label' => 'این سؤال از کجا آمده', 'value' => $label, 'tone' => 'info'];
            $questions[] = $question;
        }
    }

    return ['questions' => $questions, 'questionCount' => count($questions)];
}

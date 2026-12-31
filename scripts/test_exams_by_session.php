<?php
declare(strict_types=1);

// exams_api.php answers the request and exits, so the checks run on shutdown with its real hydration path.
register_shutdown_function(static function (): void {
    try {
        by_session_run();
    } catch (Throwable $error) {
        fwrite(STDERR, 'FAIL exams by session: ' . $error->getMessage() . "\n");
        exit(1);
    }
});

function by_session_assert(bool $ok, string $message): void
{
    if (!$ok) {
        throw new RuntimeException($message);
    }
}

function by_session_load(string $course, string $exam): array
{
    $row = dent_exams_exam('shared', $course, $exam);
    by_session_assert(is_array($row), "{$course}/{$exam} is not in the catalog");
    return dent_exams_api_apply_runtime_exam_override($row, 'shared', $course, true);
}

function by_session_run(): void
{
    by_session_assert(count(DENT_EXAMS_BY_SESSION) === 14, 'fourteen sample courses');
    $examTotal = $questionTotal = 0;
    foreach (DENT_EXAMS_BY_SESSION as $course => $config) {
        $placed = [];
        $catalogCourse = dent_exams_course('shared', $course);
        by_session_assert(str_contains($catalogCourse['badge'], empty($config['byTopic']) ? 'جلسه به جلسه' : 'مبحث به مبحث'), "{$course} badge");
        $slugs = array_column($catalogCourse['exams'], 'slug');
        by_session_assert(count($slugs) === count(array_unique($slugs)), "{$course} exam slugs");
        foreach ($config['entries'] as $examSlug => $entry) {
            $id = "{$course}/{$examSlug}";
            $review = !empty($entry['review']);
            $expected = [];
            foreach ($entry['questions'] as $sourceSlug => $numbers) {
                by_session_assert(!isset($config['entries'][$sourceSlug]), "{$id} must use an original exam");
                foreach ($numbers as $number) {
                    by_session_assert(!isset($placed["{$sourceSlug}#{$number}"]), "{$id}: {$sourceSlug} #{$number} is in two exams");
                    $placed["{$sourceSlug}#{$number}"] = true;
                    $expected[] = [(string) $sourceSlug, $number];
                }
            }
            $listed = dent_exams_exam('shared', $course, $examSlug)['questionCount'] ?? 0;
            $exam = by_session_load($course, $examSlug);
            by_session_assert($expected !== [] && count($exam['questions'] ?? []) === count($expected) && $listed === count($expected), "{$id} count");
            by_session_assert($exam['learningOnly'] === $review, "{$id} mode");
            foreach ($exam['questions'] as $index => $question) {
                [$sourceSlug, $number] = $expected[$index];
                static $sources = [];
                $source = $sources["{$course}/{$sourceSlug}"] ??= by_session_load($course, $sourceSlug);
                $original = $source['questions'][$number - 1];
                by_session_assert($question['question'] === $original['question'] && $question['options'] === $original['options'], "{$id} text of #{$index}");
                by_session_assert($question['number'] === $index + 1, "{$id} numbering");
                by_session_assert(str_ends_with($question['sourceLabel'], 'سؤال ' . dent_exams_by_session_fa_number($number)), "{$id} source label");
                by_session_assert(end($question['answerMeta'])['value'] === $question['sourceLabel'], "{$id} source note");
                if ($review) {
                    by_session_assert($question['options'] === [], "{$id} review questions have no options");
                } else {
                    $key = $config['keys'][$sourceSlug][$number] ?? $original['correctIndex'];
                    by_session_assert($question['correctIndex'] === $key && isset($question['options'][$key]), "{$id} key of #{$index}");
                    by_session_assert(count(array_unique($question['options'])) >= 3, "{$id} options of #{$index}");
                }
            }
            $examTotal++;
            $questionTotal += count($expected);
        }
    }
    by_session_assert(!isset(by_session_load('ent-final-sample', 'session-01')['learningOnly']), 'other courses keep their own session exams');
    // The stored key of radiology question 12 contradicts its explanation, which gives the first option.
    $bitewing = by_session_load('radiology2-whitepharoah', 'session-02')['questions'][2];
    by_session_assert($bitewing['correctIndex'] === 0 && str_contains($bitewing['explanation'], 'گزینه الف - '), 'key follows the explanation');
    $loader = static fn(string $slug): array => [];
    by_session_assert(dent_exams_by_session_runtime_exam_payload('other', 'gerontology-term-6-final-sample', 'session-01', $loader) === null, 'cohort');

    echo "PASS exams by session: 14 courses, {$examTotal} exams, {$questionTotal} questions with their source.\n";
}

$_REQUEST = $_GET = [];
$_SERVER['REQUEST_METHOD'] = 'GET';
require __DIR__ . '/../public_html/api/exams_api.php';

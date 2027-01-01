<?php
declare(strict_types=1);

// Offline checks for exam storage, the question bank cache and answer alignment.

$root = sys_get_temp_dir() . '/dent-exam-reliability-' . bin2hex(random_bytes(6));
@mkdir($root . '/storage/cache', 0700, true);
putenv('DENT_STORAGE_ROOT=' . $root . '/storage');
putenv('DENT_SERVER_ONLY_ROOT=' . $root . '/server-only');

require_once __DIR__ . '/../public_html/api/exams_store.php';
require_once __DIR__ . '/../public_html/api/exams_pieces.php';

function check(bool $ok, string $label): void
{
    if (!$ok) {
        fwrite(STDERR, "FAIL: {$label}\n");
        exit(1);
    }
    echo "PASS: {$label}\n";
}

// Bank cache: one file per variant, whatever ?cohort= says, and older copies are dropped.
file_put_contents($root . '/storage/cache/exams_bank_junk.bin', 'x');
$paths = [];
foreach (['dentistry-1402', 'dentistry-1403', 'anything-else'] as $cohort) {
    $_GET['cohort'] = $cohort;
    $paths[dent_exams_bank_cache_path()] = true;
}
check(count($paths) === 1, 'unknown cohorts share the same bank cache');
unset($_GET['cohort']);

$index = dent_exams_bank_index();
$full = dent_exams_bank();
check(!is_file($root . '/storage/cache/exams_bank_junk.bin'), 'caches of earlier releases are removed');
check(count(glob($root . '/storage/cache/exams_bank_v2_*.bin') ?: []) === 2, 'full bank and light index are cached');
$indexCourses = $index['catalogs']['shared']['courses'];

// Every exam of the bank leaves the server in pieces under 24 KB that join to the same questions.
$largest = 0;
$allJoin = true;
$severalPieces = 0;
foreach ($full['catalogs']['shared']['courses'] as $course) {
    foreach ($course['exams'] as $exam) {
        $questions = array_values($exam['questions'] ?? []);
        $answer = ['success' => true, 'course' => ['title' => 'x'], 'exam' => $exam, 'viewer' => null];
        $joined = [];
        $from = 0;
        $pieces = 0;
        do {
            $piece = dent_exams_piece_of_answer($answer, $from);
            $joined = array_merge($joined, $piece['exam']['questions']);
            $largest = max($largest, dent_exams_compressed_size($piece));
            $pieces++;
            $from = $piece['exam']['questionsNext'];
        } while ($from !== null && $pieces < 100);
        $severalPieces += $pieces > 1 ? 1 : 0;
        $allJoin = $allJoin && $joined === $questions && ($exam['slug'] ?? '') !== '';
    }
}
check($severalPieces > 5 && $allJoin, 'large exams join back to exactly their questions');
check($largest <= 24000, 'no piece of an exam is larger than 24 KB');
$sameCounts = true;
$emptyQuestions = 0;
foreach ($full['catalogs']['shared']['courses'] as $slug => $course) {
    foreach ($course['exams'] as $i => $exam) {
        $light = $indexCourses[$slug]['exams'][$i];
        $sameCounts = $sameCounts && !isset($light['questions'])
            && (int) ($light['questionCount'] ?? 0) === (int) ($exam['questionCount'] ?? 0)
            && !empty($light['questionsOmitted']) === is_array($exam['questions'] ?? null);
        foreach (is_array($exam['questions'] ?? null) ? $exam['questions'] : [] as $question) {
            $emptyQuestions += trim((string) ($question['question'] ?? ($question['text'] ?? ''))) === '' ? 1 : 0;
        }
    }
}
check($sameCounts, 'the light index keeps every exam and question count');
check($emptyQuestions === 0, 'no question in the bank is without text');

// Reports: answered questions without an official key are not "unanswered".
$answers = array_fill(0, 27, 1);
$topics = [['label' => 'کل آزمون', 'total' => 25, 'correct' => 25, 'wrong' => 0, 'unanswered' => 0]];
$new = dent_exams_normalize_assessment_report(['answers' => $answers, 'totalQuestions' => 25, 'correct' => 25, 'topicBreakdown' => $topics]);
check($new['totalQuestions'] === 25 && $new['unanswered'] === 0, 'questions without a key are not counted as unanswered');
$old = dent_exams_normalize_assessment_report(['answers' => $answers, 'totalQuestions' => 27, 'correct' => 25, 'unanswered' => 2, 'topicBreakdown' => $topics]);
check($old['totalQuestions'] === 25 && $old['unanswered'] === 0, 'an earlier report shows the right totals when read');
$plain = dent_exams_normalize_assessment_report(['answers' => [0, null, 1], 'correct' => 1, 'wrong' => 1]);
check($plain['totalQuestions'] === 3 && $plain['unanswered'] === 1, 'a report without totals still counts its blank answers');

// Study state of the first question stays an object in JSON.
$study = dent_exams_normalize_study_state(['notesByQuestion' => ['0' => 'نکته'], 'struckOptionsByQuestion' => ['0' => [1]]]);
$json = json_decode((string) json_encode(dent_exams_study_state_payload($study)));
check(is_object($json->notesByQuestion) && is_object($json->struckOptionsByQuestion) && is_object($json->highlightsByQuestion),
    'per-question maps are sent as objects');

// Saves: other students' entries are written back untouched, unchanged stores are not rewritten.
$record = dent_exams_default_exam_record();
$record['reportsByUser']['40000000001'] = $new;
dent_exams_with_store_lock(static function (array &$store) use ($record): void {
    $store['examRecords']['shared:course:1'] = $record;
    $store['examRecords']['shared:course:2'] = ['flagsByUser' => ['40000000001' => ['3', 3, -1]]];
});
$before = json_decode((string) file_get_contents(dent_exams_store_path()), true);
check($before['examRecords']['shared:course:2']['flagsByUser']['40000000001'] === [3], 'a changed record is normalized');
clearstatcache();
$inode = fileinode(dent_exams_store_path());
dent_exams_with_store_lock(static function (array &$store): void {
});
clearstatcache();
check(fileinode(dent_exams_store_path()) === $inode, 'an unchanged store is not rewritten');
dent_exams_with_store_lock(static function (array &$store): void {
    $store['examRecords']['shared:course:2']['flagsByUser']['40000000002'] = [1];
});
$after = json_decode((string) file_get_contents(dent_exams_store_path()), true);
check($after['examRecords']['shared:course:1'] === $before['examRecords']['shared:course:1'], 'an untouched exam record stays the same');
check(dent_exams_flags_for_user($after, 'shared', 'course', '2', '40000000002') === [1], 'the new entry is saved');

$iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS), RecursiveIteratorIterator::CHILD_FIRST);
foreach ($iterator as $item) {
    $item->isDir() ? @rmdir($item->getPathname()) : @unlink($item->getPathname());
}
@rmdir($root);
echo "Exam reliability checks passed.\n";

<?php
declare(strict_types=1);
require_once __DIR__ . '/../public_html/api/exams_store.php';
require_once __DIR__ . '/../public_html/api/dentistry_curriculum.php';
require_once __DIR__ . '/../public_html/api/exams_endo1_sample_data.php';
function endo_assert(bool $ok, string $message): void {
    if (!$ok) throw new RuntimeException($message);
}
$slug = 'endo-theory-1-final-sample';
$course = dent_exams_catalog('shared')['courses'][$slug] ?? null;
endo_assert(is_array($course) && array_slice(array_column($course['exams'], 'slug'), 0, 4) === ['midterm-18', 'final-13', 'reconstructed-28', 'session-01-03'], 'catalog');
$settings = dent_exams_course_default_setting('shared', $slug);
endo_assert($settings['paymentMode'] === 'paid' && $settings['amount'] === 450000, 'entitlement');
$unit = dent_dentistry_curriculum_find_unit_by_exam_course_slug($slug);
endo_assert(($unit['key'] ?? '') === 'endo-theory-1' && (int)($unit['termNumber'] ?? 0) === 7, 'unit');
foreach (['midterm-18'=>18,'final-13'=>13,'reconstructed-28'=>28] as $examSlug=>$count) {
    $payload = dent_exams_endo1_sample_runtime_exam_payload('shared',$slug,$examSlug);
    endo_assert(count($payload['questions'] ?? []) === $count && $payload['questionCount'] === $count,'count');
    $review = $examSlug === 'reconstructed-28';
    $unscored = [];
    foreach ($payload['questions'] as $i=>$q) {
        endo_assert($q['number'] === $i+1 && count($q['options']) === ($review?0:4),'question');
        endo_assert(count($q['optionRationales'] ?? []) === ($review?0:4),'rationales');
        endo_assert($q['reference'] !== '' && !empty($q['answerSections']),'reference');
        if ($q['correctIndex'] === null) $unscored[] = $i+1;
        if ($review) endo_assert(str_contains($q['question'],'صورت احتمالی اول') && str_contains($q['question'],'صورت احتمالی دوم') && !empty($q['answerSummary']),'reconstruction');
    }
    endo_assert($unscored === match($examSlug) {'midterm-18'=>[1,8,13],'final-13'=>[4,5,6],default=>range(1,28)}, 'unscored');
    $html = file_get_contents(__DIR__.'/../public_html/exams/'.$slug.'/'.$examSlug.'/index.html');
    endo_assert(str_contains($html,'lang="fa" dir="rtl"') && str_contains($html,'data-exams-exam="'.$examSlug.'"') && str_contains($html,'exam-bootstrap.js'),'route');
}
$mid = dent_exams_endo1_sample_questions('midterm-18');
endo_assert($mid[6]['correctIndex'] === 2,'Q7 independent key');
$final = dent_exams_endo1_sample_questions('final-13');
endo_assert($final[2]['answerMeta'][0]['value'] === '۴','original numbering');
endo_assert(dent_exams_endo1_sample_runtime_exam_payload('other',$slug,'midterm-18') === null,'cohort');
endo_assert(dent_exams_endo1_sample_runtime_exam_payload('shared','other','midterm-18') === null,'course');
echo "PASS: 3 exams, 59 entries, 124 option rationales, one paid entitlement, term 7, original numbers and review-only flags.\n";

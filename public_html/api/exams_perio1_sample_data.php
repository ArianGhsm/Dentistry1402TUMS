<?php
declare(strict_types=1);

const DENT_EXAMS_PERIO1_SAMPLE_SLUG = 'perio-theory-1-final-sample';
const DENT_EXAMS_PERIO1_OTHER_SLUG = 'other-questions';

/**
 * Questions of every exam in the course: the four sets as printed, then the session
 * exams and one exam with every question that no session exam holds. In those, each
 * question also says which set it came from.
 *
 * @return array<string,array<int,array<string,mixed>>>
 */
function dent_exams_perio1_sample_sets(): array
{
    static $data = null;
    if ($data !== null) {
        return $data;
    }
    dent_exams_require_optional_module('exams_perio1_sample_questions.php');
    $source = dent_exams_perio1_sample_source();
    $data = $source['sets'];
    $split = [];
    $placed = [];
    foreach ($source['sessions'] as $session) {
        $split[sprintf('session-%02d', $session['session'])] = $session['questions'];
        foreach ($session['questions'] as [$setSlug, $number]) {
            $placed[$setSlug][$number] = true;
        }
    }
    foreach ($source['sets'] as $setSlug => $set) {
        foreach ($set as $question) {
            if (!isset($placed[$setSlug][$question['number']])) {
                $split[DENT_EXAMS_PERIO1_OTHER_SLUG][] = [$setSlug, $question['number']];
            }
        }
    }
    foreach ($split as $examSlug => $entries) {
        $questions = [];
        foreach ($entries as [$setSlug, $number]) {
            $question = $source['sets'][$setSlug][$number - 1];
            $label = $source['labels'][$setSlug] . '، سؤال ' . dent_exams_perio1_fa_number($number);
            $question['number'] = count($questions) + 1;
            $question['sourceLabel'] = $label;
            $question['answerMeta'][] = ['label' => 'این سؤال از کجا آمده', 'value' => $label, 'tone' => 'info'];
            $questions[] = $question;
        }
        $data[$examSlug] = $questions;
    }
    return $data;
}

function dent_exams_perio1_sample_questions(string $examSlug): array
{
    $questions = dent_exams_perio1_sample_sets()[$examSlug] ?? [];
    foreach ($questions as $index => $question) {
        $key = $question['correctIndex'] ?? null;
        if (($question['number'] ?? null) !== $index + 1
            || trim((string) ($question['question'] ?? '')) === ''
            || count($question['options'] ?? []) !== 4
            || count($question['optionRationales'] ?? []) !== 4
            || trim((string) ($question['reference'] ?? '')) === ''
            || empty($question['answerSections']) || empty($question['answerMeta'])
            || ($key !== null && (!is_int($key) || $key < 0 || $key > 3))
        ) {
            return [];
        }
    }
    return $questions;
}

function dent_exams_perio1_fa_number(int $number): string
{
    return strtr((string) $number, ['0' => '۰', '1' => '۱', '2' => '۲', '3' => '۳', '4' => '۴', '5' => '۵', '6' => '۶', '7' => '۷', '8' => '۸', '9' => '۹']);
}

function dent_exams_perio1_sample_exam(string $slug, string $label, string $description, string $badge): array
{
    $path = '/exams/' . DENT_EXAMS_PERIO1_SAMPLE_SLUG . '/';
    return [
        'slug' => $slug,
        'questionCount' => count(dent_exams_perio1_sample_questions($slug)),
        'label' => $label,
        'title' => $label . ' | پریو نظری ۱',
        'subtitle' => $description,
        'description' => $description,
        'eyebrow' => 'پریو نظری ۱ | ' . $badge,
        'ctaLabel' => 'انتخاب حالت و شروع آزمون',
        'backLabel' => 'بازگشت به نمونه‌سؤالات پریو نظری ۱',
        'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
        'siteSubtitle' => 'آزمون‌ها',
        'siteBadge' => $badge,
        'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
        'path' => $path . $slug . '/',
        'backHref' => $path,
        'autoAdvance' => true,
        'attemptable' => true,
        'comingSoon' => false,
        'countsTowardStats' => true,
        'addedAt' => '2026-12-31T12:30:00+03:30',
    ];
}

function dent_exams_perio1_sample_course(): array
{
    dent_exams_require_optional_module('exams_perio1_sample_questions.php');
    $path = '/exams/' . DENT_EXAMS_PERIO1_SAMPLE_SLUG . '/';
    $title = 'نمونه‌سؤالات پایان‌ترم پریو نظری ۱';
    $exams = [
        dent_exams_perio1_sample_exam('final-96', 'پایان‌ترم ۱۳۹۶ — ۳۲ سؤال', '۳۲ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها.', 'نمونه‌سؤالات'),
        dent_exams_perio1_sample_exam('sample-1', 'نمونه‌سؤال اول — ۵۰ سؤال', '۵۰ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۲ سؤال صرفاً برای مرور.', 'نمونه‌سؤالات'),
        dent_exams_perio1_sample_exam('sample-2', 'نمونه‌سؤال دوم — ۴۵ سؤال', '۴۵ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها.', 'نمونه‌سؤالات'),
        dent_exams_perio1_sample_exam('midterm-96', 'میان‌ترم ۱۳۹۶ — ۳۷ سؤال', '۳۷ سؤال میان‌ترم از هر دو فرم آزمون، بدون تکرار؛ با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها.', 'میان‌ترم'),
    ];
    foreach (dent_exams_perio1_sample_source()['sessions'] as $session) {
        $number = dent_exams_perio1_fa_number($session['session']);
        $count = dent_exams_perio1_fa_number(count($session['questions']));
        $exams[] = dent_exams_perio1_sample_exam(
            sprintf('session-%02d', $session['session']),
            'جلسه ' . $number . ' | ' . $session['topic'] . ' — ' . $count . ' سؤال',
            'سؤال‌های مربوط به جلسه ' . $number . ' (' . $session['professor'] . ') از همهٔ آزمون‌های این مجموعه؛ کنار هر سؤال نوشته شده از کدام آزمون آمده است.',
            'جلسه به جلسه'
        );
    }
    $exams[] = dent_exams_perio1_sample_exam(
        DENT_EXAMS_PERIO1_OTHER_SLUG,
        'سایر سؤال‌ها | خارج از تقسیم جلسه‌ها — ۳۶ سؤال',
        'سؤال‌هایی که در آزمون‌های جلسه به جلسه نیستند، چون پاسخشان در جزوه‌ها نبود یا جزوه به‌تنهایی برای پاسخ کافی نبود؛ ۲ سؤال صرفاً برای مرور. کنار هر سؤال نوشته شده از کدام آزمون آمده است.',
        'جلسه به جلسه'
    );

    return [
        'slug' => DENT_EXAMS_PERIO1_SAMPLE_SLUG,
        'addedAt' => '2026-12-31T12:30:00+03:30',
        'title' => $title,
        'shortTitle' => 'نمونه‌سؤالات پریو نظری ۱',
        'badge' => '۴ مجموعه + جلسه به جلسه',
        'cardDescription' => '۱۶۴ سؤال از چهار آزمون قبلی پریو نظری ۱، با پاسخ تشریحی، تحلیل همهٔ گزینه‌ها و منبع جزوه. سؤال‌ها جلسه به جلسه هم جدا شده‌اند.',
        'heroTitle' => $title,
        'heroDescription' => 'چهار مجموعه برای آمادگی پایان‌ترم پریو نظری ۱: ۳۲ سؤال پایان‌ترم ۱۳۹۶، دو نمونه‌سؤال ۵۰ و ۴۵ سؤالی و ۳۷ سؤال میان‌ترم ۱۳۹۶. منبع جزوه و اختلاف با علامت فایل زیر هر سؤال آمده است. کلید رسمی استاد برای این سؤال‌ها در دسترس نبود و دو سؤال مبهم نمره ندارند. سؤال‌هایی که قطعی مربوط به یک جلسه‌اند، در انتهای فهرست جلسه به جلسه (۱ تا ۱۵) هم آمده‌اند و ۳۶ سؤال باقی‌مانده در آزمون «سایر سؤال‌ها» هستند.',
        'path' => $path,
        'paymentTitle' => 'دسترسی به نمونه‌سؤالات پریو نظری ۱',
        'paymentDescription' => 'با یک بار پرداخت ۴۵ هزار تومان، هر چهار مجموعه و آزمون‌های جلسه به جلسه برای همین حساب فعال می‌شود.',
        'paymentSuccessMessage' => 'پرداخت تأیید شد و همهٔ نمونه‌سؤالات پریو نظری ۱ برای همین حساب فعال شد.',
        'paymentFailureMessage' => 'پرداخت تأیید نشد. وضعیت را دوباره بررسی کنید.',
        'defaultPaymentMode' => 'paid',
        'defaultAmount' => 450000,
        // Raise to refresh the stored payment collection after changing the payment texts above.
        'paymentGroupVersion' => 1,
        'exams' => $exams,
    ];
}

function dent_exams_perio1_sample_runtime_exam_payload(string $catalogKey, string $courseSlug, string $examSlug): ?array
{
    if ($catalogKey !== 'shared' || $courseSlug !== DENT_EXAMS_PERIO1_SAMPLE_SLUG) {
        return null;
    }
    $questions = dent_exams_perio1_sample_questions($examSlug);
    if ($questions === []) {
        return null;
    }
    foreach (dent_exams_perio1_sample_course()['exams'] as $exam) {
        if ($exam['slug'] === $examSlug) {
            return array_replace($exam, ['questions' => $questions]);
        }
    }
    return null;
}

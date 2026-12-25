<?php
declare(strict_types=1);

function dent_exams_ent_sample_questions(string $examSlug): array
{
    static $data = null;
    if ($data === null) {
        dent_exams_require_optional_module('exams_ent_sample_questions.php');
        $data = dent_exams_ent_sample_source();
    }
    $expected = ['dentistry-95' => 27, 'medicine-97' => 26, 'online-20' => 20];
    $questions = $data[$examSlug] ?? [];
    if (!isset($expected[$examSlug]) || count($questions) !== $expected[$examSlug]) {
        return [];
    }
    foreach ($questions as $index => $question) {
        if (($question['number'] ?? null) !== $index + 1
            || trim((string) ($question['question'] ?? '')) === ''
            || count($question['options'] ?? []) !== 4
            || count($question['optionRationales'] ?? []) !== 4
            || trim((string) ($question['reference'] ?? '')) === ''
            || empty($question['answerSections']) || empty($question['answerMeta'])
        ) {
            return [];
        }
        $key = $question['correctIndex'] ?? null;
        if ($key !== null && (!is_int($key) || $key < 0 || $key >= 4)) {
            return [];
        }
    }
    return $questions;
}

function dent_exams_ent_sample_course(): array
{
    $slug = 'ent-final-sample';
    $path = '/exams/' . $slug . '/';
    $title = 'نمونه‌سؤالات پایان‌ترم گوش و حلق و بینی';
    $addedAt = '2026-12-25T15:20:00+03:30';

    return [
        'slug' => $slug,
        'addedAt' => $addedAt,
        'title' => $title,
        'shortTitle' => 'نمونه‌سؤالات گوش و حلق و بینی',
        'badge' => '۳ آزمون',
        'cardDescription' => '۷۳ سؤال چهارگزینه‌ای در سه مجموعه: پایان‌ترم دندانپزشکی دی ۹۵، پایان‌ترم پزشکی شهریور ۹۷ و یک آزمون ۲۰ سؤالی؛ با پاسخ تشریحی و منابع.',
        'heroTitle' => $title,
        'heroDescription' => 'سه مجموعه برای آمادگی پایان‌ترم گوش و حلق و بینی: ۲۷ سؤال دندانپزشکی دی ۹۵، ۲۶ سؤال پزشکی شهریور ۹۷ و یک آزمون ۲۰ سؤالی. پاسخ مستقل، اختلاف با علامت یا کلید فایل، منبع جزوه و مرور هر مبحث جداگانه مشخص شده‌اند. کلید رسمی استاد در دسترس نبود و ۷ سؤال مبهم نمره ندارند.',
        'path' => $path,
        'paymentTitle' => 'دسترسی به نمونه‌سؤالات گوش و حلق و بینی',
        'paymentDescription' => 'با یک بار پرداخت ۴۵ هزار تومان، هر سه مجموعه برای همین حساب فعال می‌شود.',
        'paymentSuccessMessage' => 'پرداخت تأیید شد و هر سه مجموعه نمونه‌سؤالات گوش و حلق و بینی برای همین حساب فعال شد.',
        'paymentFailureMessage' => 'پرداخت تأیید نشد. وضعیت را دوباره بررسی کنید.',
        'defaultPaymentMode' => 'paid',
        'defaultAmount' => 450000,
        'exams' => [
            [
                'slug' => 'dentistry-95',
                'questionCount' => 27,
                'label' => 'پایان‌ترم دندانپزشکی دی ۹۵ — ۲۷ سؤال',
                'title' => 'پایان‌ترم دندانپزشکی دی ۹۵ — ۲۷ سؤال | گوش و حلق و بینی',
                'subtitle' => '۲۷ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۲ سؤال صرفاً برای مرور.',
                'description' => '۲۷ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۲ سؤال صرفاً برای مرور.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'نمونه‌سؤالات',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'dentistry-95/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
            ],
            [
                'slug' => 'medicine-97',
                'questionCount' => 26,
                'label' => 'پایان‌ترم پزشکی شهریور ۹۷ — ۲۶ سؤال',
                'title' => 'پایان‌ترم پزشکی شهریور ۹۷ — ۲۶ سؤال | گوش و حلق و بینی',
                'subtitle' => '۲۶ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۳ سؤال صرفاً برای مرور.',
                'description' => '۲۶ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۳ سؤال صرفاً برای مرور.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'نمونه‌سؤالات',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'medicine-97/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
            ],
            [
                'slug' => 'online-20',
                'questionCount' => 20,
                'label' => 'آزمون ۲۰ سؤالی',
                'title' => 'آزمون ۲۰ سؤالی | گوش و حلق و بینی',
                'subtitle' => '۲۰ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۲ سؤال صرفاً برای مرور.',
                'description' => '۲۰ سؤال با پاسخ مستقل، منبع جزوه و تحلیل گزینه‌ها؛ ۲ سؤال صرفاً برای مرور.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'نمونه‌سؤالات',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'online-20/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
            ],
        ],
    ];
}

function dent_exams_ent_sample_runtime_exam_payload(string $catalogKey, string $courseSlug, string $examSlug): ?array
{
    if ($catalogKey !== 'shared' || $courseSlug !== 'ent-final-sample') {
        return null;
    }
    $questions = dent_exams_ent_sample_questions($examSlug);
    if ($questions === []) {
        return null;
    }
    foreach (dent_exams_ent_sample_course()['exams'] as $exam) {
        if ($exam['slug'] === $examSlug) {
            return array_replace($exam, ['questions' => $questions]);
        }
    }
    return null;
}

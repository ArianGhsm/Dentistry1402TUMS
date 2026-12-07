<?php
declare(strict_types=1);

function dent_exams_endo1_sample_questions(string $examSlug): array
{
    static $data = null;
    if ($data === null) {
        dent_exams_require_optional_module('exams_endo1_sample_questions.php');
        $data = dent_exams_endo1_sample_source();
    }
    $expected = ['midterm-18' => 18, 'final-13' => 13, 'reconstructed-28' => 28];
    $questions = $data[$examSlug] ?? [];
    if (!isset($expected[$examSlug]) || count($questions) !== $expected[$examSlug]) {
        return [];
    }
    foreach ($questions as $index => $question) {
        $optionCount = $examSlug === 'reconstructed-28' ? 0 : 4;
        if (($question['number'] ?? null) !== $index + 1
            || trim((string) ($question['question'] ?? '')) === ''
            || count($question['options'] ?? []) !== $optionCount
            || count($question['optionRationales'] ?? []) !== $optionCount
            || trim((string) ($question['reference'] ?? '')) === ''
            || empty($question['answerSections']) || empty($question['answerMeta'])
        ) {
            return [];
        }
        $key = $question['correctIndex'] ?? null;
        if ($key !== null && (!is_int($key) || $key < 0 || $key >= $optionCount)) {
            return [];
        }
    }
    return $questions;
}

function dent_exams_endo1_sample_course(): array
{
    $slug = 'endo-theory-1-final-sample';
    $path = '/exams/' . $slug . '/';
    $title = 'نمونه‌سؤالات پایان‌ترم اندو نظری ۱';
    $addedAt = '2026-12-07T22:55:00+03:30';

    return [
        'slug' => $slug,
        'addedAt' => $addedAt,
        'title' => $title,
        'shortTitle' => 'نمونه‌سؤالات اندو نظری ۱',
        'badge' => '۳ آزمون',
        'cardDescription' => '۳۱ سؤال چهارگزینه‌ای میان‌ترم و پایان‌ترم و ۲۸ شماره بازسازی احتمالی از پاسخنامه سال قبل؛ با پاسخ تشریحی و منابع.',
        'heroTitle' => $title,
        'heroDescription' => 'سه مجموعه برای آمادگی پایان‌ترم اندو نظری ۱: ۱۸ سؤال میان‌ترم، ۱۳ سؤال پایان‌ترم و ۲۸ شماره بازسازی احتمالی شامل ۵۶ صورت پیشنهادی. کلید علمی مستقل، اختلاف با اسکن، منابع و نکات آموزشی جداگانه مشخص شده‌اند. بازسازی‌ها و سؤال‌های مبهم نمره ندارند. سال دقیق آزمون‌ها در فایل‌ها مشخص نشده است.',
        'path' => $path,
        'paymentTitle' => 'دسترسی به نمونه‌سؤالات اندو نظری ۱',
        'paymentDescription' => 'با یک بار پرداخت ۴۵ هزار تومان، هر سه مجموعه برای همین حساب فعال می‌شود.',
        'paymentSuccessMessage' => 'پرداخت تأیید شد و هر سه مجموعه نمونه‌سؤالات اندو نظری ۱ برای همین حساب فعال شد.',
        'paymentFailureMessage' => 'پرداخت تأیید نشد. وضعیت را دوباره بررسی کنید.',
        'defaultPaymentMode' => 'paid',
        'defaultAmount' => 450000,
        'exams' => [
            [
                'slug' => 'midterm-18',
                'questionCount' => 18,
                'label' => 'نمونه‌سؤالات میان‌ترم — ۱۸ سؤال',
                'title' => 'نمونه‌سؤالات میان‌ترم — ۱۸ سؤال | اندو نظری ۱',
                'subtitle' => '۱۸ سؤال با کلید مستقل، کلید اسکن و تحلیل گزینه‌ها؛ ۳ سؤال صرفاً برای مرور.',
                'description' => '۱۸ سؤال با کلید مستقل، کلید اسکن و تحلیل گزینه‌ها؛ ۳ سؤال صرفاً برای مرور.',
                'eyebrow' => 'اندو نظری ۱ | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات اندو نظری ۱',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'نمونه‌سؤالات',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'midterm-18/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
            ],
            [
                'slug' => 'final-13',
                'questionCount' => 13,
                'label' => 'نمونه‌سؤالات پایان‌ترم — ۱۳ سؤال',
                'title' => 'نمونه‌سؤالات پایان‌ترم — ۱۳ سؤال | اندو نظری ۱',
                'subtitle' => '۱۳ سؤال موجود در فایل؛ شمارهٔ ۳ در منبع وجود ندارد. ۳ سؤال صرفاً برای مرور.',
                'description' => '۱۳ سؤال موجود در فایل؛ شمارهٔ ۳ در منبع وجود ندارد. ۳ سؤال صرفاً برای مرور.',
                'eyebrow' => 'اندو نظری ۱ | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات اندو نظری ۱',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'نمونه‌سؤالات',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'final-13/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
            ],
            [
                'slug' => 'reconstructed-28',
                'questionCount' => 28,
                'label' => 'بازسازی احتمالی آزمون سال قبل — ۲۸ شماره',
                'title' => 'بازسازی احتمالی آزمون سال قبل — ۲۸ شماره | اندو نظری ۱',
                'subtitle' => '۲۸ شماره با ۵۶ صورت احتمالی و پاسخ ثبت‌شده، منبع و وضعیت تطبیق؛ فقط مرور تشریحی بدون نمره.',
                'description' => '۲۸ شماره با ۵۶ صورت احتمالی و پاسخ ثبت‌شده، منبع و وضعیت تطبیق؛ فقط مرور تشریحی بدون نمره.',
                'eyebrow' => 'اندو نظری ۱ | نمونه‌سؤالات',
                'ctaLabel' => 'شروع مرور تشریحی',
                'backLabel' => 'بازگشت به نمونه‌سؤالات اندو نظری ۱',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'بازسازی احتمالی',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'reconstructed-28/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $addedAt,
                'learningOnly' => true,
                'answerCardLabel' => 'پاسخ ثبت‌شده و تطبیق با جزوات',
            ],
        ],
    ];
}

function dent_exams_endo1_sample_runtime_exam_payload(string $catalogKey, string $courseSlug, string $examSlug): ?array
{
    if ($catalogKey !== 'shared' || $courseSlug !== 'endo-theory-1-final-sample') {
        return null;
    }
    $questions = dent_exams_endo1_sample_questions($examSlug);
    if ($questions === []) {
        return null;
    }
    foreach (dent_exams_endo1_sample_course()['exams'] as $exam) {
        if ($exam['slug'] === $examSlug) {
            return array_replace($exam, ['questions' => $questions]);
        }
    }
    return null;
}

<?php
declare(strict_types=1);

function dent_exams_ent_sample_questions(string $examSlug): array
{
    static $data = null;
    dent_exams_require_optional_module('exams_ent_by_session.php');
    if ($data === null) {
        dent_exams_require_optional_module('exams_ent_sample_questions.php');
        dent_exams_require_optional_module('exams_ent_medical_practice_questions.php');
        dent_exams_require_optional_module('exams_ent_pardis_prediction_questions.php');
        dent_exams_require_optional_module('exams_ent_class_group_questions.php');
        $data = dent_exams_ent_sample_source()
            + dent_exams_ent_medical_practice_source()
            + dent_exams_ent_pardis_prediction_source()
            + dent_exams_ent_class_group_source();
        $data += dent_exams_ent_by_session_source($data);
    }
    $expected = [
        'class-group-52' => ['count' => 52, 'options' => 4, 'rationales' => 4],
        'pardis-prediction' => ['count' => 12, 'options' => 4, 'rationales' => 4],
        'dentistry-95' => ['count' => 27, 'options' => 4, 'rationales' => 4],
        'medicine-97' => ['count' => 26, 'options' => 4, 'rationales' => 4],
        'online-20' => ['count' => 20, 'options' => 4, 'rationales' => 4],
        'medical-main-54' => ['count' => 54, 'options' => 4, 'rationales' => 4],
        'medical-practice-131' => ['count' => 131, 'options' => 4, 'rationales' => 4],
        'medical-recall-26' => ['count' => 26, 'options' => 0, 'rationales' => 0],
    ][$examSlug] ?? null;
    $session = dent_exams_ent_session_exams()[$examSlug] ?? null;
    if ($session !== null) {
        $expected = ['count' => $session['count'], 'options' => 4, 'rationales' => 4];
    }
    $questions = $data[$examSlug] ?? [];
    if ($expected === null || count($questions) !== $expected['count']) {
        return [];
    }
    foreach ($questions as $index => $question) {
        if (($question['number'] ?? null) !== $index + 1
            || trim((string) ($question['question'] ?? '')) === ''
            || count($question['options'] ?? []) !== $expected['options']
            || count($question['optionRationales'] ?? []) !== $expected['rationales']
            || trim((string) ($question['reference'] ?? '')) === ''
            || empty($question['answerSections']) || empty($question['answerMeta'])
        ) {
            return [];
        }
        $key = $question['correctIndex'] ?? null;
        if ($key !== null && (!is_int($key) || $key < 0 || $key >= $expected['options'])) {
            return [];
        }
    }
    return $questions;
}

function dent_exams_ent_fa_number(int $number): string
{
    return strtr((string) $number, ['0' => '۰', '1' => '۱', '2' => '۲', '3' => '۳', '4' => '۴', '5' => '۵', '6' => '۶', '7' => '۷', '8' => '۸', '9' => '۹']);
}

function dent_exams_ent_sample_course(): array
{
    dent_exams_require_optional_module('exams_ent_by_session.php');
    $slug = 'ent-final-sample';
    $path = '/exams/' . $slug . '/';
    $title = 'نمونه‌سؤالات پایان‌ترم گوش و حلق و بینی';
    $addedAt = '2026-12-25T15:20:00+03:30';
    $practiceAddedAt = '2026-12-25T18:30:00+03:30';
    $pardisAddedAt = '2026-12-27T21:45:00+03:30';
    $classGroupAddedAt = '2026-12-27T23:00:00+03:30';
    $sessionsAddedAt = '2026-12-27T23:30:00+03:30';

    $sessionExams = [];
    foreach (dent_exams_ent_session_exams() as $examSlug => $session) {
        $number = dent_exams_ent_fa_number($session['session']);
        $label = 'جلسه ' . $number . ' | ' . $session['topic'] . ' — ' . dent_exams_ent_fa_number($session['count']) . ' سؤال';
        $description = 'سؤال‌های مربوط به جلسه ' . $number . ' (' . $session['professor'] . ') از همهٔ آزمون‌های این مجموعه؛ کنار هر سؤال نوشته شده از کدام آزمون آمده است.';
        $sessionExams[] = [
            'slug' => $examSlug,
            'questionCount' => $session['count'],
            'label' => $label,
            'title' => $label . ' | گوش و حلق و بینی',
            'subtitle' => $description,
            'description' => $description,
            'eyebrow' => 'گوش و حلق و بینی | جلسه به جلسه',
            'ctaLabel' => 'انتخاب حالت و شروع آزمون',
            'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
            'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
            'siteSubtitle' => 'آزمون‌ها',
            'siteBadge' => 'جلسه به جلسه',
            'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
            'path' => $path . $examSlug . '/',
            'backHref' => $path,
            'autoAdvance' => true,
            'attemptable' => true,
            'comingSoon' => false,
            'countsTowardStats' => true,
            'addedAt' => $sessionsAddedAt,
        ];
    }

    return [
        'slug' => $slug,
        'addedAt' => $addedAt,
        'title' => $title,
        'shortTitle' => 'نمونه‌سؤالات گوش و حلق و بینی',
        'badge' => '۸ مجموعه + جلسه به جلسه',
        'cardDescription' => '۵۲ سؤال ارسال‌شده در گروه کلاسی، ۱۲ سؤال پیش‌بینی پردیس، ۷۳ سؤال از سه امتحان قبلی، ۱۸۵ سؤال تطبیق‌داده‌شدهٔ پزشکی در دو آزمون ۵۴ و ۱۳۱ سؤالی و ۲۶ سؤال بدون گزینه برای مرور؛ با پاسخ تشریحی و منابع. سؤال‌ها جلسه به جلسه هم جدا شده‌اند.',
        'heroTitle' => $title,
        'heroDescription' => 'هشت مجموعه برای آمادگی پایان‌ترم گوش و حلق و بینی: ۵۲ سؤال ارسال‌شده در گروه کلاسی، ۱۲ سؤال پیش‌بینی پردیس که از حافظه بازسازی شده، ۲۷ سؤال دندانپزشکی دی ۹۵، ۲۶ سؤال پزشکی شهریور ۹۷، یک آزمون ۲۰ سؤالی، آزمون اصلی ۵۴ سؤالی پزشکی با تطبیق استاد و مبحث، آزمون تمرینی ۱۳۱ سؤالی پزشکی با تطبیق مبحث، و ۲۶ سؤال بدون گزینه برای مرور. منبع جزوه و اختلاف با کلید فایل زیر هر سؤال آمده است. کلید رسمی استاد در دسترس نبود و سؤال‌های مبهم نمره ندارند. سؤال‌هایی که قطعی مربوط به یک جلسه‌اند، در انتهای فهرست جلسه به جلسه (۱ تا ۱۲) هم آمده‌اند.',
        'path' => $path,
        'paymentTitle' => 'دسترسی به نمونه‌سؤالات گوش و حلق و بینی',
        'paymentDescription' => 'با یک بار پرداخت ۴۵ هزار تومان، هر هشت مجموعه برای همین حساب فعال می‌شود.',
        'paymentSuccessMessage' => 'پرداخت تأیید شد و هر هشت مجموعه نمونه‌سؤالات گوش و حلق و بینی برای همین حساب فعال شد.',
        'paymentFailureMessage' => 'پرداخت تأیید نشد. وضعیت را دوباره بررسی کنید.',
        'defaultPaymentMode' => 'paid',
        'defaultAmount' => 450000,
        // Raise to refresh the stored payment collection after changing the payment texts above.
        'paymentGroupVersion' => 2,
        'exams' => [
            [
                'slug' => 'class-group-52',
                'questionCount' => 52,
                'label' => 'سوالات ارسال شده در گروه کلاسی — ۵۲ سؤال',
                'title' => 'سوالات ارسال شده در گروه کلاسی — ۵۲ سؤال | گوش و حلق و بینی',
                'subtitle' => '۵۲ سؤال ارسال‌شده در گروه کلاسی، با پاسخ مستقل، منبع جزوه و تحلیل همهٔ گزینه‌ها.',
                'description' => '۵۲ سؤال ارسال‌شده در گروه کلاسی، با پاسخ مستقل، منبع جزوه و تحلیل همهٔ گزینه‌ها.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'گروه کلاسی',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'class-group-52/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $classGroupAddedAt,
            ],
            [
                'slug' => 'pardis-prediction',
                'questionCount' => 12,
                'label' => 'سوالای پیش‌بینی پردیس — ۱۲ سؤال',
                'title' => 'سوالای پیش‌بینی پردیس — ۱۲ سؤال | گوش و حلق و بینی',
                'subtitle' => '۱۲ سؤال بازسازی‌شده از حافظه، با پاسخ کنترل‌شده با جزوه و تحلیل همهٔ گزینه‌ها.',
                'description' => '۱۲ سؤال بازسازی‌شده از حافظه، با پاسخ کنترل‌شده با جزوه و تحلیل همهٔ گزینه‌ها.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'پیش‌بینی',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'pardis-prediction/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $pardisAddedAt,
            ],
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
            [
                'slug' => 'medical-main-54',
                'questionCount' => 54,
                'label' => 'آزمون اصلی پزشکی، تطبیق استاد — ۵۴ سؤال',
                'title' => 'آزمون اصلی پزشکی، تطبیق استاد — ۵۴ سؤال | گوش و حلق و بینی',
                'subtitle' => 'سؤالات پزشکی که هم استاد و هم مبحث آن‌ها با کلاس ما یکی یا نزدیک است؛ با پاسخ تشریحی، تحلیل گزینه‌ها و منابع. ۴ سؤال صرفاً برای مرور.',
                'description' => 'سؤالات پزشکی که هم استاد و هم مبحث آن‌ها با کلاس ما یکی یا نزدیک است؛ با پاسخ تشریحی، تحلیل گزینه‌ها و منابع. ۴ سؤال صرفاً برای مرور.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'تطبیق استاد',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'medical-main-54/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $practiceAddedAt,
            ],
            [
                'slug' => 'medical-practice-131',
                'questionCount' => 131,
                'label' => 'آزمون تمرینی پزشکی — ۱۳۱ سؤال',
                'title' => 'آزمون تمرینی پزشکی — ۱۳۱ سؤال | گوش و حلق و بینی',
                'subtitle' => 'سؤالات پزشکی منطبق بر مباحث جلسات کلاس ما؛ با پاسخ تشریحی، تحلیل گزینه‌ها و منابع. ۴ سؤال صرفاً برای مرور.',
                'description' => 'سؤالات پزشکی منطبق بر مباحث جلسات کلاس ما؛ با پاسخ تشریحی، تحلیل گزینه‌ها و منابع. ۴ سؤال صرفاً برای مرور.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'انتخاب حالت و شروع آزمون',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'آزمون تمرینی',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'medical-practice-131/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $practiceAddedAt,
            ],
            [
                'slug' => 'medical-recall-26',
                'questionCount' => 26,
                'label' => 'مرور سؤالات پزشکی بدون گزینه — ۲۶ سؤال',
                'title' => 'مرور سؤالات پزشکی بدون گزینه — ۲۶ سؤال | گوش و حلق و بینی',
                'subtitle' => '۲۶ سؤال بازنویسی‌شده از حافظهٔ دانشجوها با پاسخ کوتاه و منبع؛ فقط برای مرور و بدون نمره.',
                'description' => '۲۶ سؤال بازنویسی‌شده از حافظهٔ دانشجوها با پاسخ کوتاه و منبع؛ فقط برای مرور و بدون نمره.',
                'eyebrow' => 'گوش و حلق و بینی | نمونه‌سؤالات',
                'ctaLabel' => 'شروع مرور',
                'backLabel' => 'بازگشت به نمونه‌سؤالات گوش و حلق و بینی',
                'siteTitle' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'siteSubtitle' => 'آزمون‌ها',
                'siteBadge' => 'مرور',
                'footerText' => 'ورودی ۱۴۰۲ دندانپزشکی تهران',
                'path' => $path . 'medical-recall-26/',
                'backHref' => $path,
                'autoAdvance' => true,
                'attemptable' => true,
                'comingSoon' => false,
                'countsTowardStats' => true,
                'addedAt' => $practiceAddedAt,
                'learningOnly' => true,
                'answerCardLabel' => 'پاسخ ثبت‌شده',
            ],
            ...$sessionExams,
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

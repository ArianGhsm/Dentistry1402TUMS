<?php
declare(strict_types=1);

$testRoot = sys_get_temp_dir() . DIRECTORY_SEPARATOR . 'dent-term7-' . bin2hex(random_bytes(5));
putenv('DENT_STORAGE_ROOT=' . $testRoot);
putenv('DENT_SERVER_ONLY_ROOT=' . $testRoot . DIRECTORY_SEPARATOR . 'server-only');
putenv('DENT_AUTH_SECRET_KEY=' . base64_encode(str_repeat('t', 32)));

require_once __DIR__ . '/../public_html/api/bot_store.php';
require_once __DIR__ . '/../public_html/api/academic_term7_bot_service.php';
require_once __DIR__ . '/../public_html/api/classops_bot_ui.php';

restore_error_handler();
restore_exception_handler();

$failures = 0;
$total = 0;
function term7_assert(bool $condition, string $label): void
{
    global $failures, $total;
    $total++;
    echo ($condition ? 'PASS: ' : 'FAIL: ') . $label . PHP_EOL;
    if (!$condition) {
        $failures++;
    }
}
function term7_titles(array $events): array
{
    return array_values(array_map(static fn(array $event): string => (string) ($event['title'] ?? ''), $events));
}
function term7_cleanup(string $path): void
{
    if (!is_dir($path)) {
        return;
    }
    foreach (new RecursiveIteratorIterator(new RecursiveDirectoryIterator($path, FilesystemIterator::SKIP_DOTS), RecursiveIteratorIterator::CHILD_FIRST) as $item) {
        $item->isDir() ? @rmdir($item->getPathname()) : @unlink($item->getPathname());
    }
    @rmdir($path);
}

try {
    $shared = dent_term7_public_theory_tomorrow(new DateTimeImmutable('2026-11-24 16:00:00', new DateTimeZone('Asia/Tehran')));
    term7_assert($shared['date'] === '2026-11-25' && $shared['inSchedule'] && count($shared['rows']) === 3, 'Public channel tomorrow has canonical Wednesday theory');
    term7_assert(array_unique(array_column($shared['rows'], 'kind')) === ['theory'], 'Public schedule contains only theory rows');
    $empty = dent_term7_public_theory_tomorrow(new DateTimeImmutable('2026-11-25 16:00:00', new DateTimeZone('Asia/Tehran')));
    term7_assert($empty['rows'] === [], 'Thursday shared theory is empty');
    $after = dent_term7_public_theory_tomorrow(new DateTimeImmutable('2026-11-29 16:00:00', new DateTimeZone('Asia/Tehran')));
    term7_assert(!str_contains(json_encode($after['rows'], JSON_UNESCAPED_UNICODE), 'اندودانتیکس'), 'Completed Endodontics absent from public theory');
    $group6 = ['group10' => 6, 'group8' => 15];
    $expectedA = [
        6 => ['پروتز پارسیل عملی ۱'],
        7 => ['بیماری‌های دهان عملی ۱'],
        1 => ['پروتز پارسیل عملی ۱'],
        2 => ['بیماری‌های دهان عملی ۱'],
        3 => ['ترمیمی عملی ۲'],
    ];
    foreach ($expectedA as $weekday => $expected) {
        $resolved = dent_term7_resolve_jalali('1405/07/0' . ($weekday === 6 ? '4' : '5'), $weekday, $group6);
        term7_assert(term7_titles($resolved['practicalMorning']) === $expected, "RTL guard: Rotation A group10=6 weekday {$weekday}");
    }

    $satA15 = dent_term7_resolve_jalali('1405/07/04', 6, ['group10' => 6, 'group8' => 15]);
    $sunA15 = dent_term7_resolve_jalali('1405/07/05', 7, ['group10' => 6, 'group8' => 15]);
    term7_assert(term7_titles($satA15['practicalAfternoon']) === ['ترمیمی عملی ۲'], 'Rotation A group8=15 Saturday afternoon');
    term7_assert(term7_titles($sunA15['practicalAfternoon']) === ['جراحی عملی ۲'], 'Rotation A group8=15 Sunday afternoon');

    $satB11 = dent_term7_resolve_jalali('1405/09/01', 6, ['group10' => 1, 'group8' => 11]);
    $sunB11 = dent_term7_resolve_jalali('1405/09/02', 7, ['group10' => 1, 'group8' => 11]);
    term7_assert(term7_titles($satB11['practicalAfternoon']) === ['ترمیمی عملی ۲'], 'Rotation B group8=11 Saturday afternoon');
    term7_assert(term7_titles($sunB11['practicalAfternoon']) === ['جراحی عملی ۲'], 'Rotation B group8=11 Sunday afternoon');

    // Restorative afternoon subgroups are course-specific; the canonical
    // group8 11/14 and all non-restorative events must remain unchanged.
    $pmCases = [
        1 => ['date' => '1405/09/04', 'weekday' => 2],
        2 => ['date' => '1405/09/05', 'weekday' => 3],
        3 => ['date' => '1405/09/02', 'weekday' => 7],
        4 => ['date' => '1405/09/01', 'weekday' => 6],
    ];
    foreach ($pmCases as $subgroup => $expected) {
        $assignment = ['group10' => 5, 'group8' => $subgroup === 1 ? 14 : 11, 'restorativePmSubgroup' => $subgroup];
        $date = $expected['date'];
        $weekday = $expected['weekday'];
        $resolved = dent_term7_resolve_jalali($date, $weekday, $assignment);
        $found = array_values(array_filter($resolved['practicalAfternoon'], static fn(array $event): bool =>
            (string) ($event['slug'] ?? '') === 'restorative-practical-2-pm'
        ));
        term7_assert(count($found) === 1 && (int) ($found[0]['subgroupNumber'] ?? 0) === $subgroup
            && str_contains((string) $found[0]['title'], 'گروه ' . dent_to_fa_digits((string) $subgroup)),
            "Owner-assigned restorative afternoon subgroup {$subgroup} appears only on its weekday");
        $sat = dent_term7_resolve_jalali('1405/09/01', 6, $assignment);
        $satRestorative = array_values(array_filter($sat['practicalAfternoon'], static fn(array $event): bool =>
            (string) ($event['slug'] ?? '') === 'restorative-practical-2-pm'
        ));
        term7_assert(count($satRestorative) === ($subgroup === 4 ? 1 : 0),
            "Owner-assigned restorative subgroup {$subgroup} suppresses the original Saturday occurrence");
        $clean = dent_term7_normalize_assignment('40211272003', $assignment);
        term7_assert(($clean['restorativePmSubgroup'] ?? null) === $subgroup
            && ($clean['group8'] ?? null) === ($subgroup === 1 ? 14 : 11),
            "Restorative afternoon subgroup {$subgroup} survives canonical persistence normalization");
    }
    $pmInvalid = dent_term7_normalize_assignment('40211272003', [
        'group10' => 5, 'group8' => 14, 'restorativePmSubgroup' => 99,
    ]);
    term7_assert(array_key_exists('restorativePmSubgroup', $pmInvalid) && $pmInvalid['restorativePmSubgroup'] === null,
        'Invalid restorative subgroup fails closed and never changes canonical group8');
    $unassignedRestorative = dent_term7_resolve_jalali('1405/09/01', 6, ['group10' => 5, 'group8' => 11]);
    term7_assert(term7_titles($unassignedRestorative['practicalAfternoon']) === ['ترمیمی عملی ۲'],
        'Unassigned students keep the official Saturday class unchanged');
    $pmA = dent_term7_resolve_jalali('1405/07/04', 6, [
        'group10' => 5, 'group8' => 15, 'restorativePmSubgroup' => 1,
    ]);
    term7_assert(in_array('ترمیمی عملی ۲', term7_titles($pmA['practicalAfternoon']), true),
        'Rotation A course timetable is not overridden by Rotation B subgroup assignments');
    $pmBaseWed = dent_term7_resolve_jalali('1405/09/05', 3, [
        'group10' => 5, 'group8' => 14, 'restorativePmSubgroup' => 1,
    ]);
    term7_assert(!in_array('ترمیمی عملی ۲', term7_titles($pmBaseWed['practicalAfternoon']), true)
        && !array_filter(term7_titles($pmBaseWed['practicalAfternoon']), static fn(string $title): bool => str_contains($title, 'ترمیمی')),
        'A student moved to Tuesday does not retain their old group8 Wednesday restorative class');

    $mondayA = dent_term7_resolve_jalali('1405/07/06', 1, ['group10' => 1, 'group8' => 15]);
    $mondayB = dent_term7_resolve_jalali('1405/09/03', 1, ['group10' => 6, 'group8' => 11]);
    term7_assert($mondayA['practicalAfternoon'] === [] && $mondayB['practicalAfternoon'] === [], 'Monday afternoon is disabled in both rotations');

    $pathologyToday = dent_term7_resolve_jalali('1405/06/29', 7, ['group10' => 5, 'group8' => 14]);
    term7_assert(
        !in_array('آسیب‌شناسی عملی ۱', term7_titles($pathologyToday['practicalMorning']), true)
            && !str_contains(dent_term7_summary_body($pathologyToday), 'آسیب‌شناسی عملی ۱'),
        'Pathology Practical 1 is absent for group 5 on 1405/06/29 before its source-declared first session'
    );
    $pathologyFirstDay = dent_term7_resolve_jalali('1405/07/05', 7, ['group10' => 5, 'group8' => 14]);
    $pathologyFirstSummary = dent_term7_summary_body($pathologyFirstDay);
    term7_assert(
        in_array('آسیب‌شناسی عملی ۱', term7_titles($pathologyFirstDay['practicalMorning']), true)
            && str_contains($pathologyFirstSummary, 'آسیب‌شناسی عملی ۱ — جلسه ۱: گرانول فوردایس – لکوادما'),
        'Pathology Practical 1 starts for group 5 exactly on 1405/07/05 with the source session title'
    );
    $pathologyResidentDay = dent_term7_resolve_jalali('1405/07/07', 2, ['group10' => 5, 'group8' => 14]);
    $pathologyResidentSummary = dent_term7_summary_body($pathologyResidentDay);
    term7_assert(
        str_contains($pathologyResidentSummary, 'گرانولوم نوک ریشه – کیست رادیکولار')
            && str_contains($pathologyResidentSummary, '🩺 رزیدنت مسئول: دکتر صبوری'),
        'Pathology Practical 1 carries resident metadata into the shared daily summary'
    );
    $pathologyAfterSource = dent_term7_resolve_jalali('1405/08/17', 7, ['group10' => 5, 'group8' => 14]);
    term7_assert(
        !in_array('آسیب‌شناسی عملی ۱', term7_titles($pathologyAfterSource['practicalMorning']), true),
        'Pathology Practical 1 is absent after the final Rotation A source date'
    );
    $pathologyRotationBGeneric = dent_term7_resolve_jalali('1405/09/02', 7, ['group10' => 6, 'group8' => 11]);
    term7_assert(
        in_array('آسیب‌شناسی عملی ۱', term7_titles($pathologyRotationBGeneric['practicalMorning']), true),
        'Rotation B keeps the canonical practical timetable because the provided pathology source is Rotation A only'
    );

    $entBeforeStart = dent_term7_resolve_jalali('1405/06/30', 1, ['group10' => 1, 'group8' => 15]);
    term7_assert(
        !in_array('گوش و حلق و بینی', term7_titles($entBeforeStart['theory']), true),
        'ENT is absent before the source-declared 1405/07/06 course start'
    );
    $entFirstSummary = dent_term7_summary_body($mondayA);
    term7_assert(
        str_contains($entFirstSummary, 'گوش و حلق و بینی — جلسه ۱: اصول معاینه در گوش و حلق و بینی · مجازی')
            && str_contains($entFirstSummary, '⏰ ۰۷:۰۰ تا ۰۸:۰۰')
            && str_contains($entFirstSummary, '📍 مجازی'),
        'ENT first session keeps the canonical Monday 07:00-08:00 clock and virtual location'
    );
    $entInPersonDay = dent_term7_resolve_jalali('1405/07/20', 1, ['group10' => 1, 'group8' => 15]);
    $entInPersonSummary = dent_term7_summary_body($entInPersonDay);
    term7_assert(
        str_contains($entInPersonSummary, 'گوش و حلق و بینی — جلسه ۳: آنومالی‌های مادرزادی گردن')
            && str_contains($entInPersonSummary, '⏰ ۰۷:۰۰ تا ۰۸:۰۰')
            && str_contains($entInPersonSummary, '📍 آمفی‌تئاتر ۹۰'),
        'ENT in-person session keeps the canonical 07:00-08:00 timetable clock and room'
    );
    $endoAfterEnd = dent_term7_resolve_jalali('1405/09/02', 1, []);
    term7_assert(!str_contains(dent_term7_summary_body($endoAfterEnd), 'اندو نظری'),
        'Completed Endodontics Theory 1 is absent from the daily reminder body');

    $entAfterEnd = dent_term7_resolve_jalali('1405/09/30', 1, ['group10' => 6, 'group8' => 11]);
    term7_assert(
        !in_array('گوش و حلق و بینی', term7_titles($entAfterEnd['theory']), true),
        'ENT is absent after the source-declared 1405/09/23 course end'
    );

    term7_assert(
        dent_term7_practical_time_range('morning') === ['08:15', '11:15']
            && dent_term7_practical_time_range('afternoon') === ['11:45', '14:15'],
        'Practical period contract maps morning 08:15-11:15 and afternoon 11:45-14:15'
    );
    // Regression: the new Research Methods 2 clock starts 29 Mehr,
    // does not retroactively change prior days, and follows both rotations.
    foreach ([
        ['1405/07/22', 3, 2, '12:45', '13:45'],
        ['1405/07/25', 6, 2, '11:45', '14:15'],
        ['1405/07/29', 3, 2, '12:00', '14:00'],
        ['1405/08/02', 6, 2, '12:00', '14:00'],
        ['1405/08/27', 3, 8, '12:00', '14:00'],
        ['1405/08/30', 6, 8, '12:00', '14:00'],
    ] as [$date, $day, $group, $start, $end]) {
        $dayPlan = dent_term7_resolve_jalali($date, $day, ['group10' => $group, 'group8' => 15]);
        $events = array_values(array_filter(
            dent_term7_enriched_event_groups($dayPlan)['practicalAfternoon'],
            static fn(array $event): bool => ($event['slug'] ?? '') === 'research-methods-2-practical'
        ));
        term7_assert(
            $events !== [] && array_reduce(
                $events,
                static fn(bool $valid, array $event): bool => $valid
                    && ($event['start'] ?? '') === $start
                    && ($event['end'] ?? '') === $end,
                true
            ),
            'Research Methods 2 canonical clock ' . $date . ' for group ' . $group
        );
        if ($date === '1405/07/29') {
            $rows = array_values(array_filter(
                dent_term7_ordered_schedule_rows($dayPlan),
                static fn(array $row): bool => str_contains((string)($row['title'] ?? ''), 'روش تحقیق ۲')
            ));
            term7_assert(
                $rows !== [] && ($rows[0]['start'] ?? '') === '12:00'
                    && ($rows[0]['end'] ?? '') === '14:00'
                    && str_contains((string)($rows[0]['title'] ?? ''), 'جلسه 10'),
                'Research Methods 2 corrected time appears in shared daily/notification rows'
            );
        }
    }
    $precisePractical = dent_term7_event('fixture', 'نمونه', 'morning', 'group10', [1], '', '10:15', '11:45');
    term7_assert(
        ($precisePractical['start'] ?? '') === '10:15' && ($precisePractical['end'] ?? '') === '11:45',
        'Explicit canonical practical time overrides the morning/afternoon fallback'
    );
    term7_assert(
        ($satA15['practicalMorning'][0]['start'] ?? '') === '08:15'
            && ($satA15['practicalMorning'][0]['end'] ?? '') === '11:15'
            && ($satA15['practicalAfternoon'][0]['start'] ?? '') === '11:45'
            && ($satA15['practicalAfternoon'][0]['end'] ?? '') === '14:15',
        'Resolved practical events carry explicit clock ranges'
    );

    $oralHealthSaturday = dent_term7_resolve_jalali('1405/06/28', 6, [
        'group10' => 1,
        'group8' => 11,
        'oralHealthRotationAWeekday' => 6,
    ]);
    term7_assert(
        term7_titles($oralHealthSaturday['practicalMorning']) === ['سلامت دهان عملی ۲']
            && empty($oralHealthSaturday['missingOralHealthRotationA']),
        'Rotation A oral-health Saturday subgroup sees oral health only on Saturday'
    );
    $oralHealthMondayOnSaturday = dent_term7_resolve_jalali('1405/06/28', 6, [
        'group10' => 1,
        'group8' => 11,
        'oralHealthRotationAWeekday' => 1,
    ]);
    term7_assert(
        $oralHealthMondayOnSaturday['practicalMorning'] === []
            && !str_contains(dent_term7_summary_body($oralHealthMondayOnSaturday), 'سلامت دهان عملی ۲'),
        'Rotation A Monday subgroup does not receive false Saturday oral health'
    );
    $oralHealthMonday = dent_term7_resolve_jalali('1405/06/30', 1, [
        'group10' => 1,
        'group8' => 11,
        'oralHealthRotationAWeekday' => 1,
    ]);
    term7_assert(term7_titles($oralHealthMonday['practicalMorning']) === ['سلامت دهان عملی ۲'], 'Rotation A Monday subgroup sees oral health on Monday');
    $mondayOrdered = dent_term7_resolve_jalali('1405/06/30', 1, [
        'group10' => 5,
        'group8' => 14,
        'oralHealthRotationAWeekday' => 1,
    ]);
    $mondayRows = dent_term7_ordered_schedule_rows($mondayOrdered);
    term7_assert(
        array_column($mondayRows, 'start') === ['08:15', '11:30', '12:40', '13:50']
            && array_column($mondayRows, 'instructor') === [
                'دکتر سرگران / دکتر پاکدامن',
                'دکتر پورشهیدی',
                'دکتر عرب',
                'دکتر صراف',
            ],
        'Monday schedule rows are globally chronological across practical/theory sections and retain instructors'
    );
    $mondaySummary = dent_term7_summary_body($mondayOrdered);
    term7_assert(
        str_contains($mondaySummary, '👤 دکتر سرگران / دکتر پاکدامن')
            && str_contains($mondaySummary, '👤 دکتر عرب')
            && str_contains($mondaySummary, '👤 دکتر پورشهیدی'),
        'User-facing Monday summary carries instructor names from the syllabus source'
    );
    foreach ([6, 1, 3] as $assignedWeekday) {
        $weeklyHealthCount = 0;
        foreach ([
            ['1405/06/28', 6],
            ['1405/06/30', 1],
            ['1405/07/01', 3],
        ] as [$healthDate, $healthWeekday]) {
            $healthDay = dent_term7_resolve_jalali($healthDate, $healthWeekday, [
                'group10' => 1,
                'group8' => 11,
                'oralHealthRotationAWeekday' => $assignedWeekday,
            ]);
            $weeklyHealthCount += count(array_filter(
                $healthDay['practicalMorning'],
                static fn(array $event): bool => ($event['slug'] ?? '') === 'oral-health-practical-2'
            ));
        }
        term7_assert($weeklyHealthCount === 1, "Rotation A oral-health weekday {$assignedWeekday} appears exactly once in the three-day week");
    }
    $oralHealthMissing = dent_term7_resolve_jalali('1405/06/28', 6, ['group10' => 1, 'group8' => 11]);
    term7_assert(
        $oralHealthMissing['practicalMorning'] === []
            && !empty($oralHealthMissing['missingOralHealthRotationA'])
            && str_contains(dent_term7_summary_body($oralHealthMissing), 'روز سلامت دهان عملی ۲ شما'),
        'Rotation A missing oral-health weekday fails closed and is explicit'
    );
    $oralHealthRotationBMissing = dent_term7_resolve_jalali('1405/09/01', 6, ['group10' => 6, 'group8' => 11]);
    term7_assert(
        $oralHealthRotationBMissing['practicalMorning'] === []
            && !empty($oralHealthRotationBMissing['missingOralHealthRotationB'])
            && str_contains(dent_term7_summary_body($oralHealthRotationBMissing), 'روز سلامت دهان عملی ۲ شما'),
        'Rotation B missing oral-health weekday fails closed instead of showing three weekly copies'
    );
    $oralHealthRotationBSaturday = dent_term7_resolve_jalali('1405/09/01', 6, [
        'group10' => 6,
        'group8' => 11,
        'oralHealthRotationBWeekday' => 6,
    ]);
    $oralHealthRotationBMonday = dent_term7_resolve_jalali('1405/09/03', 1, [
        'group10' => 6,
        'group8' => 11,
        'oralHealthRotationBWeekday' => 6,
    ]);
    term7_assert(
        term7_titles($oralHealthRotationBSaturday['practicalMorning']) === ['سلامت دهان عملی ۲']
            && $oralHealthRotationBMonday['practicalMorning'] === [],
        'Rotation B oral-health student sees exactly one assigned weekday per week'
    );
    foreach ([6, 1, 3] as $assignedWeekday) {
        $weeklyHealthCount = 0;
        foreach ([
            ['1405/09/01', 6],
            ['1405/09/03', 1],
            ['1405/09/05', 3],
        ] as [$healthDate, $healthWeekday]) {
            $healthDay = dent_term7_resolve_jalali($healthDate, $healthWeekday, [
                'group10' => 6,
                'group8' => 11,
                'oralHealthRotationBWeekday' => $assignedWeekday,
            ]);
            $weeklyHealthCount += count(array_filter(
                $healthDay['practicalMorning'],
                static fn(array $event): bool => ($event['slug'] ?? '') === 'oral-health-practical-2'
            ));
        }
        term7_assert($weeklyHealthCount === 1, "Rotation B oral-health weekday {$assignedWeekday} appears exactly once in the three-day week");
    }

    foreach (['1405/09/28', '1405/09/29', '1405/09/30', '1405/10/01', '1405/10/02', '1405/10/16'] as $closedDate) {
        $closed = dent_term7_resolve_jalali($closedDate, 3, ['group10' => 2, 'group8' => 14]);
        term7_assert($closed['practicalClosed'] && $closed['practicalMorning'] === [] && $closed['practicalAfternoon'] === [], "Red practical closure {$closedDate}");
    }

    foreach (['1405/10/26'] as $makeupDate) {
        $makeup = dent_term7_resolve_jalali($makeupDate, 6, ['group10' => 2, 'group8' => 14]);
        term7_assert(
            $makeup['rotation'] === 'makeup'
                && term7_titles($makeup['practicalMorning']) === ['ترمیمی عملی ۲']
                && term7_titles($makeup['practicalAfternoon']) === ['ترمیمی عملی ۲'],
            "Makeup assignments {$makeupDate}"
        );
    }

    foreach (['1405/10/26'] as $makeupDate) {
        $makeupHealthWednesday = dent_term7_resolve_jalali($makeupDate, 6, [
            'group10' => 6,
            'group8' => 14,
            'oralHealthRotationBWeekday' => 3,
        ]);
        $makeupHealthSaturday = dent_term7_resolve_jalali($makeupDate, 6, [
            'group10' => 6,
            'group8' => 14,
            'oralHealthRotationBWeekday' => 6,
        ]);
        $makeupHealthMissing = dent_term7_resolve_jalali($makeupDate, 6, [
            'group10' => 6,
            'group8' => 14,
        ]);
        term7_assert(
            in_array('سلامت دهان عملی ۲', term7_titles($makeupHealthWednesday['practicalMorning']), true),
            "Makeup {$makeupDate} applies Rotation B Wednesday oral-health subgroup"
        );
        term7_assert(
            !in_array('سلامت دهان عملی ۲', term7_titles($makeupHealthSaturday['practicalMorning']), true),
            "Makeup {$makeupDate} does not leak oral health to Rotation B Saturday subgroup"
        );
        term7_assert(
            !in_array('سلامت دهان عملی ۲', term7_titles($makeupHealthMissing['practicalMorning']), true)
                && !empty($makeupHealthMissing['missingOralHealthRotationB']),
            "Makeup {$makeupDate} fails closed when Rotation B oral-health weekday is missing"
        );
    }

    $board = dent_term7_resolve_jalali('1405/09/28', 6, ['group10' => 4, 'group8' => 12, 'restorativePmSubgroup' => 4]);
    term7_assert($board['practicalClosed'] && str_contains($board['practicalClosureReason'], 'بورد تخصصی')
        && $board['practicalMorning'] === [] && $board['practicalAfternoon'] === []
        && $board['theory'] === [], 'Board closure covers practical including personal override; Periodontology has no class that Saturday');
    $boardSunday = dent_term7_resolve_jalali('1405/09/29', 0, ['group10' => 4, 'group8' => 12, 'restorativePmSubgroup' => 4]);
    term7_assert($boardSunday['practicalClosed'] && $boardSunday['theory'] !== [], 'Board closure itself does not cancel theory classes');
    term7_assert(str_contains(dent_term7_summary_body($board), 'بورد تخصصی'), 'Board reason appears in canonical summary');
    $cleanMeta = notifications_clean_meta(['academicPracticalClosureReason' => $board['practicalClosureReason']]);
    term7_assert(($cleanMeta['academicPracticalClosureReason'] ?? '') === $board['practicalClosureReason'], 'Board closure reason survives notification normalization');
    foreach ([['1405/10/19', 6], ['1405/10/20', 7], ['1405/10/23', 3]] as [$day, $weekday]) {
        $normal = dent_term7_resolve_jalali($day, $weekday, ['group10' => 2, 'group8' => 14]);
        term7_assert($normal['rotation'] === 'B' && $normal['practicalMorning'] !== [], 'Regular rotation on ' . $day);
    }
    $after = dent_term7_resolve_jalali('1405/10/27', 7, ['group10' => 2, 'group8' => 14]);
    term7_assert(!$after['inTerm'] && $after['practicalMorning'] === [] && $after['practicalAfternoon'] === [], 'Rotation ends after 26 Dey');
    $thursday = dent_term7_resolve_jalali('1405/07/02', 4, []);
    $nextThursday = dent_term7_resolve_jalali('1405/07/09', 4, []);
    term7_assert(
        $thursday['theory'] === [] && $nextThursday['theory'] === [],
        'Thursday has no theory classes in the official timetable'
    );

    $mondayEndo = dent_term7_resolve_jalali('1405/07/06', 1, []);
    $mondayEndoRows = array_values(array_filter(
        dent_term7_enriched_event_groups($mondayEndo)['theory'],
        static fn(array $event): bool => ($event['slug'] ?? '') === 'endodontics-theory-1'
    ));
    term7_assert(
        count($mondayEndoRows) === 1
            && ($mondayEndoRows[0]['sessionNumber'] ?? null) === 3
            && ($mondayEndoRows[0]['start'] ?? '') === '13:50'
            && ($mondayEndoRows[0]['end'] ?? '') === '15:50'
            && ($mondayEndoRows[0]['instructor'] ?? '') === 'دکتر صراف',
        'Endodontics Theory 1 moves to Monday 13:50-15:50 with syllabus metadata preserved'
    );

    $diagnosticToday = dent_term7_resolve_jalali('1405/07/06', 1, []);
    $diagnosticTodayGroups = dent_term7_enriched_event_groups($diagnosticToday);
    $diagnosticTodayRows = array_values(array_filter($diagnosticTodayGroups['theory'], static fn(array $event): bool => ($event['slug'] ?? '') === 'diagnostic-dentistry-3-mon'));
    term7_assert(
        count($diagnosticTodayRows) === 1
            && ($diagnosticTodayRows[0]['sessionNumber'] ?? null) === 4
            && ($diagnosticTodayRows[0]['sessionTitle'] ?? '') === 'ضایعات واکنشی'
            && ($diagnosticTodayRows[0]['instructor'] ?? '') === 'دکتر درخشان'
            && ($diagnosticTodayRows[0]['start'] ?? '') === '11:30'
            && ($diagnosticTodayRows[0]['end'] ?? '') === '12:30',
        'Monday 1405/07/06 resolves to Reactive Lesions with Dr Derakhshan'
    );

    $diagnosticMonday = dent_term7_resolve_jalali('1405/07/13', 1, []);
    $diagnosticMondayRows = array_values(array_filter($diagnosticMonday['theory'], static fn(array $event): bool => ($event['slug'] ?? '') === 'diagnostic-dentistry-3-mon'));
    term7_assert(
        count($diagnosticMondayRows) === 1
            && ($diagnosticMondayRows[0]['start'] ?? '') === '11:30'
            && ($diagnosticMondayRows[0]['end'] ?? '') === '12:30',
        'Monday Diagnostic Dentistry 3 uses the canonical 11:30-12:30 timetable clock'
    );

    $missing = dent_term7_resolve_jalali('1405/07/05', 7, []);
    term7_assert($missing['theory'] !== [] && $missing['practicalMorning'] === [] && $missing['missingGroup10'], 'Missing assignment keeps theory and never guesses practical');

    $eligible = ['studentNumber' => '40211272000', 'cohortKey' => DENT_TERM7_COHORT, 'role' => 'student'];
    $other = ['studentNumber' => '40211272001', 'cohortKey' => 'prosthesis-1402', 'role' => 'prosthesis_student'];
    term7_assert(dent_term7_user_is_eligible($eligible), 'Exact dentistry-1402 cohort is eligible');
    term7_assert(!dent_term7_user_is_eligible($other), 'Other cohort is ineligible');

    $tz = new DateTimeZone(DENT_TERM7_TIMEZONE);
    foreach ([15, 17, 19, 21, 23] as $hour) {
        $slot = dent_term7_food_slot(new DateTimeImmutable("2026-09-08 {$hour}:00:00", $tz));
        term7_assert(($slot['hour'] ?? null) === $hour, "Tuesday food slot {$hour}:00");
    }
    foreach ([1, 3, 5] as $hour) {
        $slot = dent_term7_food_slot(new DateTimeImmutable("2026-09-09 {$hour}:00:00", $tz));
        term7_assert(($slot['hour'] ?? null) === $hour, "Wednesday food slot {$hour}:00");
    }
    term7_assert(dent_term7_food_slot(new DateTimeImmutable('2026-09-09 06:00:00', $tz)) === null, 'Food cycle stops at Wednesday 06:00');

    $weekKey = '2026-09-08';
    term7_assert(!dent_term7_food_is_confirmed('40211272000', $weekKey), 'Food URL view alone does not confirm');
    $first = dent_term7_confirm_food($eligible, $weekKey, 'telegram');
    term7_assert($first['confirmed'] && !$first['alreadyConfirmed'], 'Telegram confirmation stores canonical state');
    term7_assert(dent_term7_food_is_confirmed('40211272000', $weekKey), 'Telegram confirmation suppresses Bale via shared state');
    $second = dent_term7_confirm_food($eligible, $weekKey, 'bale');
    term7_assert($second['confirmed'] && $second['alreadyConfirmed'], 'Bale double callback is idempotent');
    term7_assert(!dent_term7_food_is_confirmed('40211272000', '2026-09-15'), 'New Tuesday starts a new deterministic food cycle');

    $refA = dent_term7_food_action_ref('40211272000', $weekKey);
    $refB = dent_term7_food_action_ref('40211272000', $weekKey);
    term7_assert($refA === $refB && preg_match('/^[a-f0-9]{18}$/', $refA) === 1, 'Food callback ref is deterministic, bounded and opaque');

    $leaseNow = time();
    term7_assert(dent_term7_scheduler_claim_slot('academic:2026-09-08:21', $leaseNow), 'Central scheduler claims a new slot once');
    term7_assert(!dent_term7_scheduler_claim_slot('academic:2026-09-08:21', $leaseNow + 1), 'Concurrent scheduler tick is back-pressured by the slot lease');
    dent_term7_scheduler_finish_slot('academic:2026-09-08:21', true);
    term7_assert(!dent_term7_scheduler_claim_slot('academic:2026-09-08:21', $leaseNow + 600), 'Completed scheduler slot remains idempotent after restart');
    term7_assert(dent_term7_scheduler_claim_slot('academic:2026-09-08:16', $leaseNow), '16:00 reminder has a separate scheduler slot from 21:00');
    dent_term7_scheduler_finish_slot('academic:2026-09-08:16', true);

    $summaryA = dent_term7_resolve_jalali('1405/07/04', 6, ['group10' => 6, 'group8' => 15]);
    $summaryB = dent_term7_resolve_jalali('1405/07/04', 6, ['group10' => 1, 'group8' => 11]);
    term7_assert($summaryA['theory'] === $summaryB['theory'], 'Synthetic fixture A/B has identical shared theory');
    term7_assert($summaryA['practicalMorning'] !== $summaryB['practicalMorning'], 'Synthetic fixture A/B has personalized practical');
    term7_assert(!dent_term7_user_is_eligible($other), 'Synthetic fixture C receives no academic or food reminder');

    $saturdayTheory = dent_term7_resolve_jalali('1405/07/04', 6, []);
    term7_assert(count($saturdayTheory['theory']) === 1, 'Rotation-scoped Research Methodology 2 is absent from shared theory');
    $researchCases = [
        ['1405/07/04', 6, ['group10' => 1, 'group8' => 11, 'oralHealthRotationAWeekday' => 1], 1],
        ['1405/07/04', 6, ['group10' => 6, 'group8' => 15], 0],
        ['1405/08/30', 6, ['group10' => 6, 'group8' => 11], 1],
        ['1405/08/30', 6, ['group10' => 1, 'group8' => 12], 0],
        ['1405/07/08', 3, ['group10' => 1, 'group8' => 18, 'oralHealthRotationAWeekday' => 1], 1],
        ['1405/09/04', 3, ['group10' => 6, 'group8' => 14], 1],
    ];
    foreach ($researchCases as [$date, $weekday, $assignment, $expectedCount]) {
        $resolvedResearch = dent_term7_resolve_jalali($date, $weekday, $assignment);
        $allRows = array_merge($resolvedResearch['theory'], $resolvedResearch['practicalMorning'], $resolvedResearch['practicalAfternoon']);
        $researchRows = array_values(array_filter($allRows, static fn(array $event): bool => str_starts_with((string) ($event['slug'] ?? ''), 'research-methods-2')));
        term7_assert(count($researchRows) === $expectedCount, 'Research Methodology 2 follows active rotation and never duplicates');
        if ($expectedCount === 1) {
            $afterChange = strcmp($date, '1405/07/29') >= 0;
            term7_assert(
                ($researchRows[0]['start'] ?? '') === ($afterChange ? '12:00' : '11:45')
                    && ($researchRows[0]['end'] ?? '') === ($afterChange ? '14:00' : '14:15')
                    && ($researchRows[0]['location'] ?? '') === (dent_term7_schedule()['theory'][6][0]['location'] ?? ''),
                'Research Methodology 2 keeps historical clock and applies 12:00-14:00 from 29 Mehr'
            );
        }
    }
    $researchTomorrowA = dent_term7_resolve_jalali('1405/07/22', 3, ['group10' => 3, 'group8' => 18]);
    $researchTomorrowOther = dent_term7_resolve_jalali('1405/07/22', 3, ['group10' => 8, 'group8' => 18]);
    $researchTomorrowRows = dent_term7_ordered_schedule_rows($researchTomorrowA);
    $researchTomorrowSessions = array_values(array_filter($researchTomorrowRows, static fn(array $row): bool => str_contains((string) ($row['title'] ?? ''), 'روش تحقیق ۲')));
    term7_assert(
        count($researchTomorrowSessions) === 1
            && ($researchTomorrowSessions[0]['start'] ?? '') === '12:45'
            && ($researchTomorrowSessions[0]['end'] ?? '') === '13:45'
            && trim((string) ($researchTomorrowSessions[0]['instructor'] ?? '')) !== '',
        'Tomorrow announcement metadata shows the updated Research Methodology 2 time and instructor'
    );
    term7_assert(
        str_contains(dent_term7_summary_body($researchTomorrowA), '۱۲:۴۵ تا ۱۳:۴۵')
            && !str_contains(dent_term7_summary_body($researchTomorrowOther), 'روش تحقیق ۲')
            && !str_contains(implode('|', array_column(dent_term7_ordered_schedule_rows($researchTomorrowOther), 'title')), 'روش تحقیق ۲'),
        'Only assigned group 1-5 students receive the updated Research Methodology session in text and rich rows'
    );
    term7_assert(str_contains(dent_term7_summary_body($missing), 'گروه کارآموزی'), 'Missing-group UX is explicit');
    $clockSummary = dent_term7_summary_body($satA15);
    term7_assert(
        str_contains($clockSummary, '۰۸:۱۵ تا ۱۱:۱۵')
            && str_contains($clockSummary, '۱۱:۴۵ تا ۱۴:۱۵')
            && str_contains($clockSummary, 'کارآموزی صبح')
            && str_contains($clockSummary, 'کارآموزی عصر'),
        'User-facing practical summary keeps exact per-event clocks with daypart headings'
    );
    $researchSummary = dent_term7_summary_body(dent_term7_resolve_jalali('1405/07/04', 6, [
        'group10' => 1,
        'group8' => 11,
        'oralHealthRotationAWeekday' => 1,
    ]));
    term7_assert(
        str_contains($researchSummary, '۱۱:۴۵ تا ۱۴:۱۵')
            && !str_contains($researchSummary, '۱۳:۰۰ تا ۱۵:۳۰'),
        'Research Methodology summary exposes only the canonical 11:45-14:15 clock'
    );
    term7_assert(dent_term7_schedule()['prepChecklists'] === [], 'Preparation checklist remains intentionally empty');
    term7_assert(dent_term7_schedule()['foodUrl'] === DENT_TERM7_FOOD_URL, 'Food URL has one canonical config source');
    term7_assert(dent_term7_schedule()['timezone'] === 'Asia/Tehran', 'Academic timezone is explicit');

    $publicWithDis = dent_bot_public_user(['studentNumber' => '40211272000', 'name' => 'کاربر تست', 'role' => 'student', 'cohortKey' => DENT_TERM7_COHORT]);
    term7_assert(array_key_exists('disNumber', $publicWithDis), 'Signed bot account contract includes canonical disNumber field');
    $statusPayload = dent_bot_term7_status(['studentNumber' => '40211272003', 'role' => 'owner', 'cohortKey' => DENT_TERM7_COHORT]);
    term7_assert(
        ($statusPayload['contractVersion'] ?? '') === DENT_TERM7_CONTRACT
            && ($statusPayload['scheduleVersion'] ?? '') === DENT_TERM7_SCHEDULE_VERSION
            && ($statusPayload['mondayEndo']['start'] ?? '') === '13:50'
            && ($statusPayload['mondayEndo']['end'] ?? '') === '15:50'
            && ($statusPayload['timePolicy']['practicalMorning'] ?? []) === ['start' => '08:15', 'end' => '11:15']
            && ($statusPayload['timePolicy']['practicalAfternoon'] ?? []) === ['start' => '11:45', 'end' => '14:15']
            && ($statusPayload['sample']['morningTitles'] ?? []) === ['پروتز پارسیل عملی ۱'],
        'Owner-only live status exposes the official timetable policy, Monday Endo and RTL sample without PII'
    );

    // End-to-end synthetic fixture through canonical auth, link, schedule,
    // notification and callback stores (no production data or credentials).
    $studentA = '40211272991';
    $studentB = '40211272992';
    $studentC = '40211272993';
    $studentD = '40211272994';
    $studentE = '40211272995';
    $fixturePassword = dent_hash_password('fixture-password-only');
    dent_save_user_store([
        'cohorts' => dent_default_cohort_catalog(),
        'users' => [
            $studentA => ['studentNumber' => $studentA, 'name' => 'دانشجوی الف', 'passwordHash' => $fixturePassword, 'role' => 'student', 'cohortKey' => DENT_TERM7_COHORT],
            $studentB => ['studentNumber' => $studentB, 'name' => 'دانشجوی ب', 'passwordHash' => $fixturePassword, 'role' => 'student', 'cohortKey' => DENT_TERM7_COHORT],
            $studentC => ['studentNumber' => $studentC, 'name' => 'دانشجوی ج', 'passwordHash' => $fixturePassword, 'role' => 'prosthesis_student', 'cohortKey' => 'prosthesis-1402'],
            $studentD => ['studentNumber' => $studentD, 'name' => 'دانشجوی د', 'passwordHash' => $fixturePassword, 'role' => 'student', 'cohortKey' => DENT_TERM7_COHORT],
            $studentE => ['studentNumber' => $studentE, 'name' => 'علی باطبی', 'passwordHash' => $fixturePassword, 'role' => 'student', 'cohortKey' => DENT_TERM7_COHORT],
        ],
    ]);
    dent_term7_state_with_lock(static function (array &$state) use ($studentA, $studentB, $studentE): array {
        $state['assignments'][$studentA] = ['studentNumber' => $studentA, 'group10' => 6, 'group8' => 15, 'updatedAt' => dent_iso_now()];
        $state['assignments'][$studentB] = ['studentNumber' => $studentB, 'group10' => 1, 'group8' => 11, 'oralHealthRotationAWeekday' => 1, 'updatedAt' => dent_iso_now()];
        $state['assignments'][$studentE] = ['studentNumber' => $studentE, 'group10' => 3, 'group8' => 12, 'updatedAt' => dent_iso_now()];
        return [];
    });
    dent_term7_oral_disease_presentation_state_with_lock(static function (array &$state) use ($studentA, $studentB): array {
        $state['presentations'][$studentA] = [[
            'group' => 6,
            'date' => '1405/07/05',
            'weekdayLabel' => 'یکشنبه',
            'topic' => 'Basic lesion',
            'partnerStudentNumbers' => [$studentB],
            'sourcePresenterLabel' => 'دانشجوی الف',
        ]];
        return [];
    });
    $presentationDay = dent_term7_resolve_jalali('1405/07/05', 7, dent_term7_assignment_for_student($studentA));
    $presentationSummary = dent_term7_summary_body($presentationDay, $studentA);
    $presentationRows = dent_term7_ordered_schedule_rows($presentationDay, $studentA);
    $personalPresentationRows = array_values(array_filter(
        $presentationRows,
        static fn(array $row): bool => trim((string) ($row['presentationTopic'] ?? '')) !== ''
    ));
    term7_assert(
        str_contains($presentationSummary, '🎤 شما ارائه دارید: Basic lesion')
            && str_contains($presentationSummary, '👥 همراه: دانشجوی ب')
            && count($personalPresentationRows) === 1
            && ($personalPresentationRows[0]['presentationPartners'] ?? []) === ['دانشجوی ب'],
        'Personal Oral Disease presentation is embedded in both reminder fallback and structured schedule row'
    );
    // A verified, finalized department schedule is authoritative for group 1–5;
    // a compensatory presentation must be visible even without a regular class.
    $seminarDir = DENT_SERVER_ONLY_ROOT . '/seminar';
    mkdir($seminarDir, 0700, true);
    file_put_contents($seminarDir . '/reminders.php', <<<'FIXTURE'
<?php
function sem_read_store(): array { return ['responses'=>['40211272992'=>['status'=>'confirmed']]]; }
function sem_department_mode(array $state): bool { return true; }
function sem_group_for_student(string $id): ?int { return $id === '40211272992' ? 1 : null; }
function dent_term7_seminar_final_public_rows(string $id): array {
    return $id !== '40211272992' ? [] : [['group'=>1,'jalaliDate'=>'1405/10/20','weekdayLabel'=>'یکشنبه',
        'topic'=>'موضوع رسمی بخش','partnerNames'=>['دانشجوی الف'],'classStart'=>'08:15','classEnd'=>'11:15','compensatory'=>true]];
}
FIXTURE
    );
    $departmentPresentation = dent_term7_oral_disease_public_rows_for_student($studentB);
    term7_assert(count($departmentPresentation)===1 && $departmentPresentation[0]['topic']==='موضوع رسمی بخش'
        && $departmentPresentation[0]['group']===1, 'Final department registry supersedes legacy group 6–10 source');
    $compensatoryDay = dent_term7_resolve_jalali('1405/10/20', 7, []);
    $compensatoryDay['practicalMorning'] = [];
    $compensatoryDay['practicalAfternoon'] = [];
    $compensatorySummary = dent_term7_summary_body($compensatoryDay, $studentB);
    $compensatoryRows = array_values(array_filter(dent_term7_ordered_schedule_rows($compensatoryDay, $studentB),
        static fn($r)=>($r['presentationTopic']??'')==='موضوع رسمی بخش'));
    term7_assert(str_contains($compensatorySummary, 'ارائهٔ جبرانی') && str_contains($compensatorySummary,'موضوع رسمی بخش')
        && count($compensatoryRows)===1 && $compensatoryRows[0]['start']==='08:15'
        && $compensatoryRows[0]['presentationPartners']===['دانشجوی الف'], 'Compensatory department presentation appears in structured and text reminders without ordinary class');
    term7_assert(dent_term7_oral_disease_public_rows_for_student($studentA)[0]['topic']==='Basic lesion',
        'Earlier rotation legacy schedule remains intact');
    unlink($seminarDir . '/reminders.php');

    $oralHealthAliasImport = dent_term7_import_oral_health_rotation_a([
        ['name' => 'بردیا باطبی', 'weekday' => 3],
    ], true);
    $oralHealthAliasState = dent_term7_state_read();
    term7_assert(
        !empty($oralHealthAliasImport['committed'])
            && (($oralHealthAliasImport['matched'][0]['matchedBy'] ?? '') === 'explicitAlias')
            && (($oralHealthAliasState['assignments'][$studentE]['oralHealthRotationAWeekday'] ?? null) === 3),
        'Owner-confirmed Bardia Batbi alias resolves to canonical Ali Batbi'
    );
    $mobinaAlias = dent_term7_import_person_name_key('مبینا روحانی');
    term7_assert(($mobinaAlias['key'] ?? '') === dent_term7_normalize_person_name('فاطمه روحانی') && ($mobinaAlias['matchedBy'] ?? '') === 'explicitAlias', 'Owner-confirmed Mobina Rouhani alias remains explicit import metadata');
    $presentationMatch = dent_term7_oral_disease_presentation_match_source_name(
        'موسی زاده فاطمه',
        10,
        ['fixture-fatemeh'],
        ['fixture-fatemeh' => ['name' => 'فاطمه سادات موسی زاده']]
    );
    term7_assert(
        ($presentationMatch['candidates'] ?? []) === ['fixture-fatemeh'],
        'Oral Disease presentation importer resolves reversed source-name order inside the assigned group'
    );
    $incompleteImport = dent_term7_import_assignments([
        ['studentNumber' => $studentA, 'name' => 'دانشجوی الف', 'group' => 6],
        ['studentNumber' => $studentB, 'name' => 'دانشجوی ب', 'group' => 1],
    ], 'group10', true);
    term7_assert(
        empty($incompleteImport['committed'])
            && count($incompleteImport['missingGroup10'] ?? []) === 1
            && count($incompleteImport['missingGroup8'] ?? []) === 1,
        'Importer reports missing group10/group8 separately and blocks incomplete target commit'
    );
    dent_bot_persistence_initialize(
        dent_bot_store_path(),
        dent_bot_store_default(),
        'dent_bot_store_normalize',
        'term7-fixture-initialize'
    );
    dent_bot_store_with_lock(static function (array &$store) use ($studentA, $studentB, $studentC): array {
        $fixtures = [
            ['telegram', '900001', $studentA],
            ['bale', '900002', $studentA],
            ['telegram', '900003', $studentB],
            ['telegram', '900004', $studentC],
        ];
        foreach ($fixtures as [$platform, $platformUserId, $studentNumber]) {
            $identityHash = dent_bot_identity_hash($platform, $platformUserId);
            $link = [
                'platform' => $platform,
                // Scheduler eligibility never decrypts transport IDs. Keep the
                // fixture crypto-free because CI PHP may omit openssl.
                'platformUserIdEncrypted' => ['iv' => 'fixture', 'tag' => 'fixture', 'ct' => 'fixture'],
                'studentNumber' => $studentNumber,
            ];
            if ($studentNumber !== $studentB) {
                $link['authVersion'] = dent_bot_canonical_auth_version();
                $link['authMethod'] = 'secure-site-login';
                $link['authCompletedAt'] = dent_iso_now();
            }
            $store['links'][$identityHash] = $link;
        }
        return [];
    });

    $preTermTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-08 15:00:00', $tz));
    term7_assert($preTermTick['created'] === 0 && $preTermTick['eligibleUsers'] === 0, 'Scheduler creates no academic/food reminder outside the active term window');

    $preAfternoonTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 15:59:00', $tz));
    term7_assert($preAfternoonTick['created'] === 0, '15:59 Tehran does not send tomorrow academic reminders');
    $afternoonTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 16:00:00', $tz));
    $afternoonRecords = array_values(array_filter(notifications_read_store()['notifications'], static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7'));
    term7_assert($afternoonTick['eligibleUsers'] === 2 && $afternoonTick['created'] === 2 && count($afternoonRecords) === 2, '16:00 Tehran creates one personalized reminder per canonical student across linked Telegram/Bale');
    term7_assert(count(array_filter($afternoonRecords, static fn($record): bool => str_contains((string) ($record['sourceKey'] ?? ''), ':16:'))) === 2, 'Afternoon notifications have separate canonical 16:00 keys');
    $afternoonRetry = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 16:30:00', $tz));
    term7_assert($afternoonRetry['created'] === 0, '16:00 retry within the hour does not duplicate student reminders');
    $betweenSlots = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 17:00:00', $tz));
    term7_assert($betweenSlots['created'] === 0, '17:00 Tehran does not create an extra reminder');

    $academicTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 21:00:00', $tz));
    $notificationStore = notifications_read_store();
    $academicRecords = array_values(array_filter($notificationStore['notifications'], static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7'));
    term7_assert($academicTick['eligibleUsers'] === 2 && $academicTick['created'] === 2 && count($academicRecords) === 4, '21:00 Tehran independently creates the second reminder for each canonical student');
    term7_assert(count(array_unique(array_column($academicRecords, 'sourceKey'))) === 4, 'Each student has two distinct daily source keys with no cross-platform duplicates');
    $nightRecords = array_values(array_filter($academicRecords, static fn($record): bool => !str_contains((string) ($record['sourceKey'] ?? ''), ':16:')));
    term7_assert(count($nightRecords) === 2, '21:00 reminder retains the previous notification source key format');
    foreach ([$studentA, $studentB] as $studentNumber) {
        $ownRecords = array_values(array_filter($academicRecords, static fn($record): bool => str_ends_with((string) ($record['sourceKey'] ?? ''), ':' . $studentNumber)));
        term7_assert(count($ownRecords) === 2 && $ownRecords[0]['body'] === $ownRecords[1]['body']
            && $ownRecords[0]['meta']['academicScheduleRows'] === $ownRecords[1]['meta']['academicScheduleRows'], '16:00 and 21:00 use the same personalized rich schedule rows for each student');
    }
    $academicRecords = $nightRecords;
    term7_assert($academicTick['eligibleUsers'] === 2 && count($academicRecords) === 2, 'Integration: every canonical linked dentistry-1402 A/B user receives tomorrow summaries regardless of link-generation metadata');
    term7_assert(($academicRecords[0]['body'] ?? '') !== ($academicRecords[1]['body'] ?? ''), 'Integration: A/B summary bodies are personalized');
    $studentBReminder = array_values(array_filter($academicRecords, static fn($record): bool => str_ends_with((string) ($record['sourceKey'] ?? ''), ':' . $studentB)))[0] ?? [];
    term7_assert(
        !str_contains((string) ($studentBReminder['body'] ?? ''), 'سلامت دهان عملی ۲')
            && str_contains((string) ($studentBReminder['title'] ?? ''), 'شنبه')
            && str_contains((string) ($studentBReminder['title'] ?? ''), '۱۴۰۵/۰۶/۲۸'),
        'Friday-night reminder is a personalized Saturday summary with Persian date'
    );
    term7_assert(
        str_contains((string) ($studentBReminder['body'] ?? ''), 'پریو نظری ۱ — جلسه ۱: آناتومی انساج پریودنتال ۱ · مجازی')
            && str_contains((string) ($studentBReminder['body'] ?? ''), '۰۷:۰۰ تا ۰۸:۰۰')
            && str_contains((string) ($studentBReminder['body'] ?? ''), '📍 مجازی'),
        'Friday-night reminder enriches Perio theory with session title, virtual mode and explicit virtual location/status'
    );
    $studentBMetaRows = is_array($studentBReminder['meta']['academicScheduleRows'] ?? null)
        ? $studentBReminder['meta']['academicScheduleRows']
        : [];
    term7_assert(
        $studentBMetaRows !== []
            && ($studentBMetaRows[0]['start'] ?? '') === '07:00'
            && trim((string) ($studentBMetaRows[0]['instructor'] ?? '')) !== '',
        'Academic notification persists structured chronological schedule rows with instructor metadata'
    );
    $studentAReminder = array_values(array_filter($academicRecords, static fn($record): bool => str_ends_with((string) ($record['sourceKey'] ?? ''), ':' . $studentA)))[0] ?? [];
    term7_assert(
        str_contains((string) ($studentAReminder['body'] ?? ''), '۰۸:۱۵ تا ۱۱:۱۵')
            && str_contains((string) ($studentAReminder['body'] ?? ''), '۱۱:۴۵ تا ۱۴:۱۵'),
        'Canonical reminder body preserves explicit practical clock ranges'
    );
    term7_assert(!str_contains(implode('|', array_column($academicRecords, 'sourceKey')), $studentC), 'Integration: cross-cohort fixture C is absent');
    $retryTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-18 21:30:00', $tz));
    term7_assert($retryTick['created'] === 0 && count(array_filter(notifications_read_store()['notifications'], static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7')) === 4, 'Integration: scheduler restart/retry creates no duplicate in either delivery slot');

    dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-22 15:00:00', $tz));
    $notificationStore = notifications_read_store();
    $foodRecords = array_values(array_filter($notificationStore['notifications'], static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'food-reservation'));
    term7_assert(count($foodRecords) === 2, 'Integration: first food slot targets eligible A/B only');
    $foodARecords = array_values(array_filter($foodRecords, static fn($record): bool => str_ends_with((string) ($record['sourceKey'] ?? ''), ':' . $studentA)));
    $foodA = $foodARecords[0] ?? [];
    $actionA = (string) ($foodA['actions'][0]['ref'] ?? '');
    $userA = dent_get_user_record($studentA);
    $actionResult = is_array($userA) ? dent_bot_perform_notification_action($userA, 'telegram', ['notificationId' => $foodA['id'], 'actionRef' => $actionA]) : [];
    term7_assert(!empty($actionResult['success']), 'Integration: authenticated food callback is accepted');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-09-22 17:00:00', $tz));
    $laterFood = array_values(array_filter(notifications_read_store()['notifications'], static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'food-reservation' && str_contains((string) ($record['sourceKey'] ?? ''), ':17:')));
    term7_assert(count($laterFood) === 1 && str_ends_with((string) $laterFood[0]['sourceKey'], ':' . $studentB), 'Integration: Telegram confirmation suppresses later Bale/Telegram reminders for A only');
    // Independent quiz notifications share canonical course rows, are scoped to
    // eligible students, and suppress duplicate 16:00/21:00 fallback slots.
    $quizPreview = dent_term7_resolve_jalali('1405/08/05', 2, dent_term7_assignment_for_student($studentB));
    $quizRows = array_values(array_filter(dent_term7_ordered_schedule_rows($quizPreview, $studentB),
        static fn(array $row): bool => ($row['kind'] ?? '') === 'quiz'));
    term7_assert(count($quizRows) === 1
        && ($quizRows[0]['title'] ?? '') === 'کوییز ۴ — مبانی اندودانتیکس ۲'
        && ($quizRows[0]['instructor'] ?? '') === 'دکتر اسدیان',
        'Tomorrow plan carries the quiz as a separate structured student-scoped row');
    $quizEveTick = dent_term7_scheduler_tick(new DateTimeImmutable('2026-10-26 16:00:00', $tz));
    $quizSaved = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7-quiz'));
    term7_assert(count($quizSaved) === 1
        && str_contains((string) ($quizSaved[0]['title'] ?? ''), 'کوییز ۴')
        && str_contains((string) ($quizSaved[0]['body'] ?? ''), 'دکتر اسدیان')
        && ($quizSaved[0]['targetStudentNumber'] ?? '') === $studentB,
        'Night-before independent quiz notification targets only the canonical eligible student');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-10-26 21:00:00', $tz));
    $quizAfterFallback = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7-quiz'));
    term7_assert(count($quizAfterFallback) === 1, '16:00 and 21:00 quiz reminders are idempotent');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-10-27 07:00:00', $tz));
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-10-27 08:00:00', $tz));
    $quizMorning = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7-quiz'));
    term7_assert(count($quizMorning) === 2
        && count(array_filter($quizMorning, static fn($record): bool => ($record['meta']['quizPhase'] ?? '') === 'today')) === 1,
        'Day-of quiz reminder is separate from evening reminder and deduplicated at 07:00/08:00');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-10-31 16:00:00', $tz));
    $futureQuizzes = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/08/10'));
    term7_assert(count($futureQuizzes) === 1
        && str_contains((string) ($futureQuizzes[0]['body'] ?? ''), 'دکتر حمیدزاده')
        && str_contains((string) ($futureQuizzes[0]['title'] ?? ''), 'کوییز ۵'),
        'Quiz 5 next Sunday independently notifies only the proper student with Dr Hamidzadeh');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-11-02 16:00:00', $tz));
    $staleTuesdayQuizzes = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record) && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/08/12'));
    term7_assert($staleTuesdayQuizzes === [], 'Rescheduled quiz 5 creates no Tuesday reminder');

    // A future diagnostic quiz labeled in the syllabus must automatically
    // use exactly the same independent notification pipeline as Endodontics.
    $diagnosticPreview = dent_term7_resolve_jalali('1405/08/11', 1, dent_term7_assignment_for_student($studentB));
    $diagnosticSummary = dent_term7_summary_body($diagnosticPreview, $studentB);
    term7_assert(str_contains($diagnosticSummary, '📝 کوییزها')
        && str_contains($diagnosticSummary, '📖 در طرح درس این جلسه، کوییز درج شده است.'),
        'Day summary attributes the Diagnostic quiz directly to its official syllabus');
    $diagnosticEve = dent_term7_scheduler_tick(new DateTimeImmutable('2026-11-01 16:00:00', $tz));
    $diagnosticNotices = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record)
            && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/08/11'));
    term7_assert($diagnosticEve['success'] && count($diagnosticNotices) === 2
        && count(array_filter($diagnosticNotices,
            static fn($n): bool => str_contains((string) ($n['body'] ?? ''), 'در طرح درس این جلسه، کوییز درج شده است.'))) === 2,
        'Future Diagnostic syllabus quiz sends one independent sourced notice per linked Term 7 student');
    term7_assert(($diagnosticNotices[0]['meta']['quizSourceLabel'] ?? '') === 'در طرح درس این جلسه، کوییز درج شده است.'
        && ($diagnosticNotices[0]['meta']['quizInstructor'] ?? '') === 'دکتر مهدوی'
        && ($diagnosticNotices[0]['meta']['quizClassWindow']['start'] ?? '') === '11:30',
        'Independent quiz source label and original instructor survive canonical notification store normalization');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-11-01 21:00:00', $tz));
    $diagnosticEveningRetry = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record)
            && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/08/11'));
    term7_assert(count($diagnosticEveningRetry) === 2,
        'Two evening passes never duplicate syllabus quiz reminder');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-11-02 07:00:00', $tz));
    $diagnosticMorning = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record)
            && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/08/11'));
    term7_assert(count($diagnosticMorning) === 4,
        'Morning-of independently reminds each eligible student for Diagnostic quiz');
    dent_term7_scheduler_tick(new DateTimeImmutable('2026-12-05 16:00:00', $tz));
    $secondDiagnostic = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($record): bool => is_array($record)
            && ($record['source'] ?? '') === 'academic-term7-quiz'
            && ($record['meta']['quizDate'] ?? '') === '1405/09/15'));
    term7_assert(count($secondDiagnostic) === 2
        && count(array_filter($secondDiagnostic,
            static fn($n): bool => str_contains((string) ($n['body'] ?? ''), 'دکتر شکیب'))) === 2,
        'December sixth Diagnostic syllabus quiz uses the same generic notification machinery');

    $examViewer = ['studentNumber' => '40211272991', 'cohortKey' => DENT_TERM7_COHORT, 'role' => 'student'];
    $examDay = classops_bot_ui_final_exam_day($examViewer, new DateTimeImmutable('2026-12-15', $tz));
    term7_assert(count($examDay['upcomingFinalExams']) === 1 && count($examDay['items']) === 1
        && $examDay['items'][0]['type'] === 'exam' && $examDay['items'][0]['endsAt'] === ''
        && $examDay['items'][0]['location'] === 'آمفی‌تئاتر ۴۰۰ نفره',
        'ClassOps shows exam day even without practical assignment and does not invent end time');
    $otherViewer = ['studentNumber' => '40211272991', 'cohortKey' => 'prosthesis-1402', 'role' => 'student'];
    term7_assert(classops_bot_ui_final_exam_day($otherViewer, new DateTimeImmutable('2026-12-09', $tz)) ===
        ['upcomingFinalExams' => [], 'items' => []], 'Final exam projection fails closed for another cohort');
    $midterms = dent_term7_midterm_exams();
    term7_assert(array_column($midterms, 'jalaliDate') === ['1405/08/20', '1405/09/01', '1405/09/08']
        && array_column($midterms, 'start') === ['07:00','07:00','11:20'], 'Three midterms preserve PDF dates and owner-corrected Orthodontics clock');
    term7_assert(count(dent_term7_all_official_exams()) === 13 && dent_term7_final_exam_payload()['revision'] === '13076554c1e9f31153fb432f',
        'Thirteen official exams; oral medicine exit moved to 28 Dey and revision updated');
    $current = new DateTimeImmutable('2026-11-25 22:25:00', $tz);
    term7_assert(dent_term7_final_exam_due($current) === [], 'No stale midterm reminders');
    term7_assert(array_column(dent_term7_upcoming_final_exams($current), 'id') === ['midterm-ortho-theory-1'],
        'Only remaining midterm appears in current ten-day horizon');
    foreach (['2026-11-28 07:00:00', '2026-11-28 19:00:00'] as $obsolete) {
        term7_assert(dent_term7_final_exam_due(new DateTimeImmutable($obsolete, $tz)) === [], 'No reminders at superseded Orthodontics time');
    }
    foreach (['2026-11-28 11:20:00', '2026-11-28 23:20:00'] as $when) {
        $midDue = dent_term7_final_exam_due(new DateTimeImmutable($when, $tz));
        term7_assert(count($midDue) === 1 && $midDue[0]['row']['id'] === 'midterm-ortho-theory-1', 'Remaining midterm reminder due at ' . $when);
        dent_term7_scheduler_tick(new DateTimeImmutable($when, $tz));
        dent_term7_scheduler_tick(new DateTimeImmutable($when, $tz));
    }
    $midNotices = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($r): bool => is_array($r) && ($r['source'] ?? '') === 'academic-term7-midterm-exam'));
    term7_assert(count($midNotices) === 4 && count(array_filter($midNotices, static fn($r): bool =>
        ($r['meta']['academicFinalExamRows'][0]['typeLabel'] ?? '') === 'میان‌ترم نظری')) === 4,
        'Only remaining midterm gets two independent reminders per student, no duplicates');
    $finals = dent_term7_final_exams();
    term7_assert(count($finals) === 10 && array_column($finals, 'jalaliDate') === [
        '1405/09/24', '1405/10/07', '1405/10/12', '1405/10/15',
        '1405/10/21', '1405/10/23', '1405/10/28', '1405/10/30', '1405/11/05', '1405/11/10',
    ], 'Official final timetable preserves all ten Solar Hijri dates');
    term7_assert(array_column($finals, 'start') === ['14:30','07:15','14:30','07:15','13:00','11:15','08:00','10:00','08:30','12:00']
        && array_values(array_unique(array_column($finals, 'location'))) === ['آمفی‌تئاتر ۴۰۰ نفره','اعلام نشده'], 'Exact starts and distinct unannounced practical exam venue');
    term7_assert(count(dent_term7_upcoming_final_exams(new DateTimeImmutable('2026-11-28', $tz))) === 1, 'Only remaining midterm is within ten-day horizon');
    term7_assert(count(dent_term7_upcoming_final_exams(new DateTimeImmutable('2026-11-29', $tz))) === 1, 'Same-day midterm is included; postponed Endo is beyond horizon');
    term7_assert(count(dent_term7_upcoming_final_exams(new DateTimeImmutable('2026-12-09', $tz))) === 1, 'Postponed Endo is the sole exam in the horizon');
    $exit = array_values(array_filter($finals, static fn(array $r): bool => $r['id'] === 'oral-disease-practical-1-exit'));
    term7_assert(count($exit) === 1 && $exit[0]['jalaliDate'] === '1405/10/28' && $exit[0]['weekdayLabel'] === 'دوشنبه'
        && $exit[0]['start'] === '08:00' && $exit[0]['typeLabel'] === 'آزمون عملی'
        && $exit[0]['location'] === 'اعلام نشده', 'Oral medicine exit remains in the canonical exam registry with confirmed time and unknown venue');
    $exitDay = classops_bot_ui_final_exam_day($examViewer, new DateTimeImmutable('2027-01-18', $tz));
    term7_assert(count($exitDay['items']) === 1 && $exitDay['items'][0]['type'] === 'exam'
        && $exitDay['items'][0]['location'] === 'اعلام نشده', 'Oral exit appears in the personal exam day without an invented venue');
    $surgery = array_values(array_filter($finals, static fn(array $r): bool => $r['id'] === 'surgery-practical-2'));
    term7_assert(count($surgery) === 1 && $surgery[0]['jalaliDate'] === '1405/10/23' && $surgery[0]['weekdayLabel'] === 'چهارشنبه'
        && $surgery[0]['start'] === '11:15' && $surgery[0]['typeLabel'] === 'آزمون عملی'
        && $surgery[0]['location'] === 'آمفی‌تئاتر ۴۰۰ نفره', 'Surgery practical 2 exit matches the official department notice');
    foreach ($finals as $exam) {
        foreach ([168, 24, 12] as $hours) {
            $instant = (new DateTimeImmutable($exam['startsAt']))->modify('-' . $hours . ' hours');
            $matching = array_filter(dent_term7_final_exam_due($instant), static fn($due): bool =>
                $due['row']['id'] === $exam['id'] && str_ends_with($due['key'], ':' . $hours));
            term7_assert(count($matching) === 1, 'Exact due instant: ' . $exam['id'] . ' - ' . $hours . 'h');
        }
    }
    $clock = new DateTimeImmutable('2026-12-08 14:30:00', $tz);
    term7_assert(dent_term7_final_exam_due($clock->modify('-1 second')) === [], 'No early exam reminder');
    $phaseDates = ['2026-12-08 14:30:00', '2026-12-14 14:30:00', '2026-12-15 02:30:00'];
    foreach ($phaseDates as $when) {
        $tick = new DateTimeImmutable($when, $tz);
        term7_assert(count(dent_term7_final_exam_due($tick)) === 1, 'Due exam reminder ' . $when);
        dent_term7_scheduler_tick($tick);
        dent_term7_scheduler_tick($tick->modify('+10 minutes'));
    }
    $finalNotices = array_values(array_filter(notifications_read_store()['notifications'],
        static fn($r): bool => is_array($r) && ($r['source'] ?? '') === 'academic-term7-final-exam'));
    term7_assert(count($finalNotices) === 6, 'Three rescheduled Endo reminders, each for both students; no duplicates');
    term7_assert(count(array_filter($finalNotices, static fn($r): bool =>
        ($r['meta']['academicFinalExamRows'][0]['title'] ?? '') === 'اندو نظری ۱'
        && ($r['meta']['academicFinalExamRows'][0]['location'] ?? '') === 'آمفی‌تئاتر ۴۰۰ نفره'
    )) === 6, 'Final exam structured date and venue survive notification normalization');
    dent_term7_scheduler_tick(new DateTimeImmutable('2027-01-29 16:00:00', $tz));
    $afterTeaching = array_values(array_filter(notifications_read_store()['notifications'], static fn($r): bool =>
        is_array($r) && ($r['source'] ?? '') === 'academic-term7'
        && str_contains((string) ($r['sourceKey'] ?? ''), '2027-01-30')));
    term7_assert(count($afterTeaching) === 2 && count(array_filter($afterTeaching, static fn($r): bool =>
        ($r['meta']['academicFinalExamRows'][0]['title'] ?? '') === 'مبانی پروتز پارسیل نظری')) === 2,
        'Tomorrow summary continues through final exams after teaching ends');


} finally {
    term7_cleanup($testRoot);
}

echo "Term 7 tests: {$total}; failures: {$failures}" . PHP_EOL;
exit($failures === 0 ? 0 : 1);

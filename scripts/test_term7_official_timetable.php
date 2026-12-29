<?php
declare(strict_types=1);

require_once dirname(__DIR__) . '/public_html/api/academic_term7.php';

$failures = 0;
$checks = 0;
$assert = static function (bool $condition, string $label) use (&$failures, &$checks): void {
    $checks++;
    if (!$condition) {
        $failures++;
        fwrite(STDERR, "FAIL: {$label}\n");
    } else {
        echo "PASS: {$label}\n";
    }
};

$schedule = dent_term7_schedule();
$assert(
    ($schedule['timePolicy'] ?? []) === [
        'theoryMorning' => ['start' => '07:00', 'end' => '08:00'],
        'practicalMorning' => ['start' => '08:15', 'end' => '11:15'],
        'thesisDefense' => ['start' => '11:15', 'end' => '12:15'],
        'practicalAfternoon' => ['start' => '11:45', 'end' => '14:15'],
    ],
    'Official Term 7 time policy has one canonical source'
);

$expectedTheory = [
    6 => [['periodontology-theory-1', '07:00', '08:00']],
    7 => [['diagnostic-dentistry-3-sun', '07:00', '08:00']],
    1 => [
        ['ent', '07:00', '08:00'],
        ['diagnostic-dentistry-3-mon', '11:30', '12:30'],
        ['orthodontics-theory-1', '12:40', '13:40'],
        ['endodontics-theory-1', '13:50', '15:50'],
    ],
    2 => [['oral-health-theory-2', '07:00', '08:00']],
    3 => [['partial-basics-theory', '07:00', '08:00']],
];
foreach ($expectedTheory as $weekday => $expected) {
    $actual = array_map(
        static fn(array $event): array => [
            (string) ($event['slug'] ?? ''),
            (string) ($event['start'] ?? ''),
            (string) ($event['end'] ?? ''),
        ],
        is_array($schedule['theory'][$weekday] ?? null) ? $schedule['theory'][$weekday] : []
    );
    $assert($actual === $expected, "Official theory order and clocks match weekday {$weekday}");
}
$assert(!isset($schedule['theory'][4]) || $schedule['theory'][4] === [], 'Thursday theory is completely absent');

$researchCount = 0;
foreach (['A', 'B'] as $rotation) {
    foreach (($schedule['rotations'][$rotation]['days'] ?? []) as $events) {
        foreach (is_array($events) ? $events : [] as $event) {
            if (!is_array($event)) continue;
            $period = (string) ($event['period'] ?? '');
            $slug = (string) ($event['slug'] ?? '');
            $start = (string) ($event['start'] ?? '');
            $end = (string) ($event['end'] ?? '');
            if ($slug === 'research-methods-2-practical') {
                $researchCount++;
                $assert($start === '11:45' && $end === '14:15', 'Research Methodology 2 uses the official second-shift 11:45-14:15 clock');
                continue;
            }
            if ($period === 'morning') {
                $assert($start === '08:15' && $end === '11:15', "Morning practical {$slug} uses 08:15-11:15");
            } elseif ($period === 'afternoon') {
                $assert($start === '11:45' && $end === '14:15', "Afternoon practical {$slug} uses 11:45-14:15");
            }
        }
    }
}
$assert($researchCount === 4, 'Research Methodology 2 appears exactly in the four canonical rotation/day slots');

$catalog = classops_term7_syllabus_catalog();
$competingTiming = [];
$segmentTiming = [];
foreach ($catalog as $courseKey => $course) {
    if (!is_array($course)) continue;
    if (array_key_exists('sourceTiming', $course)) $competingTiming[] = (string) $courseKey;
    foreach (is_array($course['sessions'] ?? null) ? $course['sessions'] : [] as $session) {
        if (!is_array($session)) continue;
        foreach (is_array($session['segments'] ?? null) ? $session['segments'] : [] as $segment) {
            if (is_array($segment) && array_key_exists('time', $segment)) $segmentTiming[] = (string) $courseKey;
        }
    }
}
$assert($competingTiming === [], 'Course-syllabus metadata contains no second timetable source');
$assert($segmentTiming === [], 'Course-syllabus segment metadata contains no stale clock values');
$assert(!function_exists('classops_term7_syllabus_apply_source_times'), 'No runtime syllabus time-override function exists');

$thursday = dent_term7_resolve_jalali('1405/07/09', 4, []);
$assert(($thursday['theory'] ?? null) === [], 'Resolved Thursday has no theory events');

$monday = dent_term7_resolve_jalali('1405/07/06', 1, []);
$mondayEndo = array_values(array_filter(
    dent_term7_enriched_event_groups($monday)['theory'],
    static fn(array $event): bool => ($event['slug'] ?? '') === 'endodontics-theory-1'
));
$assert(
    count($mondayEndo) === 1
        && ($mondayEndo[0]['sessionNumber'] ?? null) === 3
        && ($mondayEndo[0]['start'] ?? '') === '13:50'
        && ($mondayEndo[0]['end'] ?? '') === '15:50'
        && ($mondayEndo[0]['sourceDate'] ?? '') === '1405/07/09',
    'Endodontics source metadata enriches Monday without restoring the old Thursday clock'
);

// Announced session-mode corrections must propagate to the canonical schedule
// as well as bot, booklet and reminder projections from the same syllabus.
foreach ([
    ['1405/08/11', 8, 'دکتر قدیریان', 'virtual', '', 'مجازی'],
    ['1405/09/02', 11, 'دکتر سرمدی', 'virtual', '', 'مجازی'],
    ['1405/09/09', 12, 'دکتر سرمدی', 'in_person', 'آمفی‌تئاتر ۹۰', 'حضوری'],
    ['1405/09/16', 13, 'دکتر سرمدی', 'in_person', 'آمفی‌تئاتر ۹۰', 'حضوری'],
    ['1405/10/07', 16, 'دکتر تنباکوچی', 'in_person', 'آمفی‌تئاتر ۹۰', 'حضوری'],
] as [$date, $sessionNumber, $instructor, $mode, $location, $label]) {
    $resolved = dent_term7_resolve_jalali($date, 1, []);
    $enriched = dent_term7_enriched_event_groups($resolved);
    $sessions = array_values(array_filter(
        $enriched['theory'] ?? [],
        static fn(array $event): bool => ($event['slug'] ?? '') === 'orthodontics-theory-1'
            && (int) ($event['sessionNumber'] ?? 0) === $sessionNumber
    ));
    $assert(count($sessions) === 1, "Orthodontics session {$sessionNumber} is uniquely scheduled");
    if (count($sessions) !== 1) continue;
    $event = $sessions[0];
    $assert(($event['sessionMode'] ?? '') === $mode, "Orthodontics session {$sessionNumber} mode corrected");
    $assert(($event['sessionModeLabel'] ?? '') === $label, "Orthodontics session {$sessionNumber} Persian mode label");
    $assert(($event['instructor'] ?? '') === $instructor, "Orthodontics session {$sessionNumber} instructor preserved");
    $assert(($event['location'] ?? '') === $location, "Orthodontics session {$sessionNumber} location agrees with mode");
    $assert(($event['start'] ?? '') === '12:40' && ($event['end'] ?? '') === '13:40', "Orthodontics session {$sessionNumber} clock unchanged");
    if ($sessionNumber === 13) {
        $assert(str_contains((string) ($event['sessionDetails'] ?? ''), 'محتوای مجازی'), 'Orthodontics 16 Azar keeps the supplementary virtual-content notice');
    }
}

// The PDF dates the last orthodontics session on Sunday 6 Dey; the shared
// schedule rows for Monday 7 Dey must still list it.
$orthoSunday = array_filter(dent_term7_ordered_schedule_rows(dent_term7_resolve_jalali('1405/10/06', 7, [])),
    static fn(array $row): bool => str_contains((string) ($row['title'] ?? ''), 'ارتودنسی'));
$assert($orthoSunday === [], 'Orthodontics session 16 is absent on Sunday 6 Dey');
$orthoMonday = array_values(array_filter(dent_term7_ordered_schedule_rows(dent_term7_resolve_jalali('1405/10/07', 1, [])),
    static fn(array $row): bool => str_contains((string) ($row['title'] ?? ''), 'ارتودنسی')));
$assert(count($orthoMonday) === 1 && ($orthoMonday[0]['instructor'] ?? '') === 'دکتر تنباکوچی'
    && ($orthoMonday[0]['start'] ?? '') === '12:40', 'Monday 7 Dey schedule lists orthodontics session 16');

// The two postponed partial theory sessions share the original source dates.
foreach ([
    ['1405/09/11', 3, null, null],
    ['1405/09/16', 1, null, null],
    ['1405/09/18', 3, 12, 'دکتر حاجی محمودی'],
    ['1405/09/23', 1, 13, 'دکتر بهرامی'],
] as [$date, $weekday, $expectedSession, $instructor]) {
    $resolved = dent_term7_resolve_jalali($date, $weekday, []);
    $rows = array_values(array_filter(
        dent_term7_enriched_event_groups($resolved)['theory'],
        static fn(array $e): bool => ($e['slug'] ?? '') === 'partial-basics-theory'
    ));
    $rendered = array_values(array_filter(
        dent_term7_ordered_schedule_rows($resolved),
        static fn(array $e): bool => str_contains((string) ($e['title'] ?? ''), 'مبانی پارسیل نظری')
    ));
    $assert(count($rendered) === ($expectedSession === null ? 0 : 1), "Partial notification rows on {$date}");
    $assert(count($rows) === ($expectedSession === null ? 0 : 1), "Partial occurrence count on {$date}");
    if ($expectedSession !== null && count($rows) === 1) {
        $assert(($rows[0]['sessionNumber'] ?? null) === $expectedSession
            && ($rows[0]['instructor'] ?? '') === $instructor
            && ($rows[0]['start'] ?? '') === '07:00'
            && ($rows[0]['end'] ?? '') === '08:00'
            && ($rows[0]['sessionMode'] ?? '') === ($date === '1405/09/23' ? 'virtual' : 'in_person'), "Partial instructor, time and mode on {$date}");
    }
}
$syllabus = classops_term7_syllabus_catalog()['partial-basics-theory']['sessions'];
foreach ([[12, '1405/09/11', '1405/09/18'], [13, '1405/09/18', '1405/09/23']] as [$number, $from, $to]) {
    $rows = array_values(array_filter($syllabus, static fn(array $e): bool => (int) ($e['sessionNumber'] ?? 0) === $number));
    $assert(count($rows) === 1 && ($rows[0]['dates'] ?? []) === [$to]
        && ($rows[0]['rescheduledFrom'] ?? '') === $from, "Traceable source-date correction for partial session {$number}");
}

// One-off diagnostic session 18 (Shakib) moves onto the existing Sunday slot.
$diagnosticSessions = array_values(array_filter(
    $catalog['diagnostic-dentistry-3']['sessions'] ?? [],
    static fn(array $session): bool => (int) ($session['sessionNumber'] ?? 0) === 18
));
$assert(
    count($diagnosticSessions) === 1
        && ($diagnosticSessions[0]['dates'] ?? []) === ['1405/08/24']
        && ($diagnosticSessions[0]['sourceDate'] ?? '') === '1405/08/25'
        && ($diagnosticSessions[0]['instructor'] ?? '') === 'دکتر شکیب',
    'Shakib session 18 moves once with preserved instructor and source date'
);
$diagnosticSunday = dent_term7_enriched_event_groups(
    dent_term7_resolve_jalali('1405/08/24', 7, [])
)['theory'];
$diagnosticMonday = dent_term7_enriched_event_groups(
    dent_term7_resolve_jalali('1405/08/25', 1, [])
)['theory'];
$diagnosticOnSunday = array_values(array_filter(
    $diagnosticSunday,
    static fn(array $event): bool => str_starts_with((string) ($event['slug'] ?? ''), 'diagnostic-dentistry-3-')
));
$shakibOnSunday = array_values(array_filter(
    $diagnosticOnSunday,
    static fn(array $event): bool => (int) ($event['sessionNumber'] ?? 0) === 18
));
$originalSunday = array_values(array_filter(
    $diagnosticOnSunday,
    static fn(array $event): bool => (int) ($event['sessionNumber'] ?? 0) === 17
));
$shakibOnMonday = array_values(array_filter(
    $diagnosticMonday,
    static fn(array $event): bool => ($event['slug'] ?? '') === 'diagnostic-dentistry-3-mon'
));
$assert(
    count($diagnosticOnSunday) === 2 && count($shakibOnSunday) === 1
        && ($shakibOnSunday[0]['instructor'] ?? '') === 'دکتر شکیب'
        && ($shakibOnSunday[0]['start'] ?? '') === '07:00'
        && ($shakibOnSunday[0]['end'] ?? '') === '08:00'
        && ($shakibOnSunday[0]['location'] ?? '') === 'آمفی‌تئاتر ۹۰',
    'Shakib appears exactly once on Sunday at 07:00–08:00 with original venue'
);
$assert(
    count($originalSunday) === 1
        && ($originalSunday[0]['instructor'] ?? '') === 'دکتر شیرازیان'
        && ($originalSunday[0]['sessionMode'] ?? '') === 'offline',
    'Original Sunday asynchronous session 17 is not overwritten'
);
$assert(
    $shakibOnMonday === []
        && count(array_filter(
            $diagnosticMonday,
            static fn(array $event): bool => ($event['slug'] ?? '') === 'ent'
        )) === 1,
    'Cancelled Monday Shakib occurrence is absent without affecting ENT'
);

// Owner announcement for Monday 25 Aban: the Asadian radiology class is an
// additional date-specific occurrence, not a recurring change or a guess
// about cancellation of the overlapping orthodontics class.
$endo25 = dent_term7_enriched_event_groups(dent_term7_resolve_jalali('1405/08/25', 1, []))['theory'];
$radiology25 = array_values(array_filter($endo25,
    static fn(array $e): bool => ($e['slug'] ?? '') === 'endodontics-theory-1'
        && ($e['sessionNumber'] ?? null) === 6
));
$ortho25 = array_values(array_filter($endo25,
    static fn(array $e): bool => ($e['slug'] ?? '') === 'orthodontics-theory-1'
));
$endoSarraf25 = array_values(array_filter($endo25,
    static fn(array $e): bool => ($e['slug'] ?? '') === 'endodontics-theory-1'
        && ($e['sessionNumber'] ?? null) === 15
));
$assert(
    count($radiology25) === 1
        && ($radiology25[0]['start'] ?? '') === '12:40'
        && ($radiology25[0]['end'] ?? '') === '13:40'
        && ($radiology25[0]['instructor'] ?? '') === 'دکتر اسدیان'
        && ($radiology25[0]['sessionTitle'] ?? '') === 'رادیولوژی در اندودانتیکس'
        && ($radiology25[0]['location'] ?? 'x') === '',
    'Asadian radiology is scheduled once for Monday 25 Aban 12:40-13:40 with no unconfirmed venue'
);
$assert(
    count($ortho25) === 1 && ($ortho25[0]['start'] ?? '') === '12:40'
        && count($endoSarraf25) === 1 && ($endoSarraf25[0]['start'] ?? '') === '13:50',
    'Neither overlapping orthodontics nor existing later endodontics session is silently cancelled'
);
$rows25 = dent_term7_ordered_schedule_rows(dent_term7_resolve_jalali('1405/08/25', 1, []));
$radiologyRows25 = array_values(array_filter($rows25,
    static fn(array $row): bool => str_contains((string) ($row['title'] ?? ''), 'رادیولوژی در اندودانتیکس')
));
$assert(
    count($radiologyRows25) === 1
        && ($radiologyRows25[0]['start'] ?? '') === '12:40'
        && ($radiologyRows25[0]['instructor'] ?? '') === 'دکتر اسدیان',
    'Unified daily/web/reminder rows retain Asadian radiology clock and professor'
);
$endo18 = dent_term7_enriched_event_groups(dent_term7_resolve_jalali('1405/08/18', 1, []))['theory'];
$assert(
    array_values(array_filter($endo18, static fn(array $e): bool =>
        ($e['slug'] ?? '') === 'endodontics-theory-1' && ($e['sessionNumber'] ?? null) === 6
    )) === [],
    'Asadian one-off does not leak to the prior Monday'
);

// Owner-announced partial make-up class: Wednesday 9 Dey, topic and venue not announced.
$makeup = array_values(array_filter(
    dent_term7_ordered_schedule_rows(dent_term7_resolve_jalali('1405/10/09', 3, [])),
    static fn(array $row): bool => ($row['kind'] ?? '') === 'theory'
));
$assert(count($makeup) === 1 && ($makeup[0]['instructor'] ?? '') === 'دکتر حاجی محمودی'
    && ($makeup[0]['start'] ?? '') === '07:00' && ($makeup[0]['end'] ?? '') === '08:00'
    && ($makeup[0]['location'] ?? 'x') === ''
    && str_contains((string) ($makeup[0]['title'] ?? ''), 'جلسه جبرانی: موضوع اعلام نشده'),
    'Partial make-up class is listed once on 9 Dey');

// Completed theory courses must not leak from the recurring weekly template.
foreach ([
    ['endodontics-theory-1', '1405/09/02', 1, 'اندو نظری'],
    ['oral-health-theory-2', '1405/09/24', 2, 'سلامت دهان نظری'],
    ['partial-basics-theory', '1405/10/02', 3, 'مبانی پارسیل نظری'],
    ['partial-basics-theory', '1405/10/16', 3, 'مبانی پارسیل نظری'],
    ['orthodontics-theory-1', '1405/10/13', 1, 'ارتودنسی نظری'],
] as [$slug, $date, $weekday, $title]) {
    $resolved = dent_term7_resolve_jalali($date, $weekday, []);
    $assert(array_filter($resolved['theory'], static fn(array $e): bool => ($e['slug'] ?? '') === $slug) === [],
        "Completed theory is absent from resolved schedule: {$slug}");
    $assert(array_filter(dent_term7_ordered_schedule_rows($resolved), static fn(array $e): bool =>
        ($e['kind'] ?? '') === 'theory' && str_contains((string) ($e['title'] ?? ''), $title)) === [],
        "Completed theory is absent from structured rows: {$slug}");
}

// Calendar-specific notice must override both source session modes without leaking.
foreach ([6, 7, 8, 9, 10] as $group) {
    $assignment = ['group10' => $group, 'group8' => 11];
    foreach ([['1405/09/21', 6, 'virtual'], ['1405/09/25', 3, 'in_person']] as [$date, $day, $mode]) {
        $events = dent_term7_enriched_event_groups(dent_term7_resolve_jalali($date, $day, $assignment))['practicalAfternoon'];
        $research = array_values(array_filter($events, static fn(array $e): bool => $e['slug'] === 'research-methods-2-practical'));
        $assert(count($research) === ($day === 3 ? 2 : 1), "Research occurrence count {$date} group {$group}");
        foreach ($research as $e) {
            $assert($e['sessionMode'] === $mode && $e['start'] === '12:00' && $e['end'] === '14:00'
                && ($mode === 'virtual' ? $e['location'] === '' : $e['location'] !== ''),
                "Research mode and clock {$date} group {$group}");
        }
    }
}

echo "Official Term 7 timetable tests: {$checks}; failures: {$failures}\n";
exit($failures === 0 ? 0 : 1);

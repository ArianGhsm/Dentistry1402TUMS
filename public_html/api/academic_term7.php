<?php
declare(strict_types=1);

require_once __DIR__ . '/classops_term7_syllabus.php';
require_once __DIR__ . '/academic_term7_oral_disease_presentations.php';
require_once __DIR__ . '/academic_term7_final_exams.php';

/**
 * Canonical Term 7 academic timetable and food-reminder state.
 *
 * Group membership is deliberately absent from code. It is imported later,
 * keyed by canonical studentNumber, into deploy-safe private storage.
 */

const DENT_TERM7_CONTRACT = 'academic-term7-v1';
const DENT_TERM7_SCHEDULE_VERSION = '1405-1406.16';
const DENT_TERM7_COHORT = 'dentistry-1402';
const DENT_TERM7_TIMEZONE = 'Asia/Tehran';
const DENT_TERM7_FOOD_URL = 'http://foodstu.tums.ac.ir';
const DENT_TERM7_THEORY_MORNING_START = '07:00';
const DENT_TERM7_THEORY_MORNING_END = '08:00';
const DENT_TERM7_PRACTICAL_MORNING_START = '08:15';
const DENT_TERM7_PRACTICAL_MORNING_END = '11:15';
const DENT_TERM7_THESIS_DEFENSE_START = '11:15';
const DENT_TERM7_THESIS_DEFENSE_END = '12:15';
const DENT_TERM7_PRACTICAL_AFTERNOON_START = '11:45';
const DENT_TERM7_PRACTICAL_AFTERNOON_END = '14:15';

// Academic-term context is deliberately separate from the teaching timetable.
// The schedule may start later or end earlier than the university term itself.
const DENT_TERM7_ACADEMIC_FROM = '1405/06/18';
const DENT_TERM7_ACADEMIC_THROUGH = '1405/11/23';

function dent_term7_academic_context(?DateTimeImmutable $date = null): array
{
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $local = ($date ?? new DateTimeImmutable('now', $timezone))->setTimezone($timezone);
    $jalali = dent_term7_jalali_key($local);
    $active = strcmp($jalali, DENT_TERM7_ACADEMIC_FROM) >= 0
        && strcmp($jalali, DENT_TERM7_ACADEMIC_THROUGH) <= 0;
    $state = $active
        ? 'active'
        : (strcmp($jalali, DENT_TERM7_ACADEMIC_FROM) < 0 ? 'before_window' : 'after_window');
    return [
        'currentJalaliDate' => $jalali,
        'term' => $active ? 7 : null,
        'termLabel' => $active ? 'ترم ۷' : '',
        'state' => $state,
        'activeFrom' => DENT_TERM7_ACADEMIC_FROM,
        'activeThrough' => DENT_TERM7_ACADEMIC_THROUGH,
    ];
}

function dent_term7_state_path(): string
{
    return dent_storage_path('academic/term7-1405-1406.json');
}

function dent_term7_state_default(): array
{
    return [
        'schemaVersion' => 1,
        'scheduleVersion' => DENT_TERM7_SCHEDULE_VERSION,
        'assignments' => [],
        'foodConfirmations' => [],
        'schedulerSlots' => [],
    ];
}

function dent_term7_normalize_assignment(string $studentNumber, array $assignment): ?array
{
    $studentNumber = dent_normalize_student_number($studentNumber);
    if ($studentNumber === '') {
        return null;
    }
    $group10 = isset($assignment['group10']) && $assignment['group10'] !== ''
        ? (int) $assignment['group10']
        : null;
    $group8 = isset($assignment['group8']) && $assignment['group8'] !== ''
        ? (int) $assignment['group8']
        : null;
    if ($group10 !== null && ($group10 < 1 || $group10 > 10)) {
        $group10 = null;
    }
    if ($group8 !== null && ($group8 < 11 || $group8 > 18)) {
        $group8 = null;
    }
    $oralHealthRotationAWeekday = isset($assignment['oralHealthRotationAWeekday']) && $assignment['oralHealthRotationAWeekday'] !== ''
        ? (int) $assignment['oralHealthRotationAWeekday']
        : null;
    $oralHealthRotationBWeekday = isset($assignment['oralHealthRotationBWeekday']) && $assignment['oralHealthRotationBWeekday'] !== ''
        ? (int) $assignment['oralHealthRotationBWeekday']
        : null;
    if ($oralHealthRotationAWeekday !== null && !in_array($oralHealthRotationAWeekday, [1, 3, 6], true)) {
        $oralHealthRotationAWeekday = null;
    }
    if ($oralHealthRotationBWeekday !== null && !in_array($oralHealthRotationBWeekday, [1, 3, 6], true)) {
        $oralHealthRotationBWeekday = null;
    }
    $restorativePmSubgroup = isset($assignment['restorativePmSubgroup']) && $assignment['restorativePmSubgroup'] !== ''
        ? (int) $assignment['restorativePmSubgroup']
        : null;
    if ($restorativePmSubgroup !== null && !in_array($restorativePmSubgroup, [1, 2, 3, 4], true)) {
        $restorativePmSubgroup = null;
    }
    return [
        'studentNumber' => $studentNumber,
        'cohortKey' => DENT_TERM7_COHORT,
        'term' => 7,
        'group10' => $group10,
        'group8' => $group8,
        'oralHealthRotationAWeekday' => $oralHealthRotationAWeekday,
        'oralHealthRotationBWeekday' => $oralHealthRotationBWeekday,
        'restorativePmSubgroup' => $restorativePmSubgroup,
        'updatedAt' => trim((string) ($assignment['updatedAt'] ?? '')),
    ];
}

function dent_term7_normalize_state(array $raw): array
{
    $state = dent_term7_state_default();
    foreach (is_array($raw['assignments'] ?? null) ? $raw['assignments'] : [] as $key => $assignment) {
        if (!is_array($assignment)) {
            continue;
        }
        $clean = dent_term7_normalize_assignment((string) ($assignment['studentNumber'] ?? $key), $assignment);
        if ($clean !== null) {
            $state['assignments'][$clean['studentNumber']] = $clean;
        }
    }
    foreach (is_array($raw['foodConfirmations'] ?? null) ? $raw['foodConfirmations'] : [] as $key => $confirmation) {
        if (!is_array($confirmation)) {
            continue;
        }
        $studentNumber = dent_normalize_student_number((string) ($confirmation['studentNumber'] ?? ''));
        $weekKey = trim((string) ($confirmation['weekKey'] ?? ''));
        if ($studentNumber === '' || preg_match('/^\d{4}-\d{2}-\d{2}$/', $weekKey) !== 1) {
            continue;
        }
        $state['foodConfirmations'][(string) $key] = [
            'studentNumber' => $studentNumber,
            'cohortKey' => DENT_TERM7_COHORT,
            'weekKey' => $weekKey,
            'confirmed' => !empty($confirmation['confirmed']),
            'confirmedAt' => trim((string) ($confirmation['confirmedAt'] ?? '')),
            'confirmedVia' => in_array((string) ($confirmation['confirmedVia'] ?? ''), ['telegram', 'bale'], true)
                ? (string) $confirmation['confirmedVia']
                : '',
            'updatedAt' => trim((string) ($confirmation['updatedAt'] ?? '')),
        ];
    }
    foreach (is_array($raw['schedulerSlots'] ?? null) ? $raw['schedulerSlots'] : [] as $key => $slot) {
        if (!is_array($slot) || preg_match('/^[A-Za-z0-9:._-]{8,120}$/', (string) $key) !== 1) {
            continue;
        }
        $state['schedulerSlots'][(string) $key] = [
            'status' => in_array((string) ($slot['status'] ?? ''), ['leased', 'completed'], true) ? (string) $slot['status'] : 'leased',
            'leaseUntil' => max(0, (int) ($slot['leaseUntil'] ?? 0)),
            'attempts' => max(0, (int) ($slot['attempts'] ?? 0)),
            'startedAt' => trim((string) ($slot['startedAt'] ?? '')),
            'completedAt' => trim((string) ($slot['completedAt'] ?? '')),
        ];
    }
    ksort($state['assignments'], SORT_STRING);
    ksort($state['foodConfirmations'], SORT_STRING);
    ksort($state['schedulerSlots'], SORT_STRING);
    return $state;
}

/** @template T @param callable(array):T $callback @return T */
function dent_term7_state_with_lock(callable $callback)
{
    $path = dent_term7_state_path();
    dent_ensure_directory(dirname($path));
    $handle = fopen($path . '.lock', 'c');
    if ($handle === false || !flock($handle, LOCK_EX)) {
        if (is_resource($handle)) {
            fclose($handle);
        }
        dent_error('ذخیره‌سازی برنامه ترم موقتاً در دسترس نیست.', 503, ['code' => 'ACADEMIC_STORE_UNAVAILABLE']);
    }
    try {
        $decoded = is_file($path) ? dent_read_json_file($path, []) : [];
        if (!is_array($decoded)) {
            throw new DentJsonPersistenceException('ACADEMIC_STORE_SCHEMA_INVALID', 'Academic state must be an object');
        }
        $state = dent_term7_normalize_state($decoded);
        $result = $callback($state);
        $state = dent_term7_normalize_state($state);
        dent_write_json_file($path, $state, true);
        return $result;
    } finally {
        flock($handle, LOCK_UN);
        fclose($handle);
    }
}

function dent_term7_state_read(): array
{
    $path = dent_term7_state_path();
    if (!is_file($path)) {
        return dent_term7_state_default();
    }
    $handle = fopen($path . '.lock', 'c');
    if ($handle === false || !flock($handle, LOCK_SH)) {
        if (is_resource($handle)) {
            fclose($handle);
        }
        return dent_term7_state_default();
    }
    try {
        $decoded = dent_read_json_file($path, []);
        if (!is_array($decoded)) {
            throw new DentJsonPersistenceException('ACADEMIC_STORE_SCHEMA_INVALID', 'Academic state must be an object');
        }
        return dent_term7_normalize_state($decoded);
    } finally {
        flock($handle, LOCK_UN);
        fclose($handle);
    }
}

function dent_term7_practical_time_range(string $period): array
{
    return match ($period) {
        'morning' => [DENT_TERM7_PRACTICAL_MORNING_START, DENT_TERM7_PRACTICAL_MORNING_END],
        'afternoon' => [DENT_TERM7_PRACTICAL_AFTERNOON_START, DENT_TERM7_PRACTICAL_AFTERNOON_END],
        default => ['', ''],
    };
}

function dent_term7_event(
    string $slug,
    string $title,
    string $period,
    string $selector,
    array $groups,
    string $location = '',
    string $start = '',
    string $end = ''
): array {
    $start = trim($start);
    $end = trim($end);
    $validClock = static fn(string $value): bool => preg_match('/^(?:[01]\d|2[0-3]):[0-5]\d$/D', $value) === 1;
    if (!$validClock($start) || !$validClock($end)) {
        [$start, $end] = dent_term7_practical_time_range($period);
    }
    return [
        'slug' => $slug,
        'title' => $title,
        'eventType' => 'practical',
        'source' => 'official-practical-schedule',
        'period' => $period,
        'start' => $start,
        'end' => $end,
        'selector' => $selector,
        'groups' => array_values(array_map('intval', $groups)),
        'location' => $location,
    ];
}

function dent_term7_schedule(): array
{
    static $schedule = null;
    if (is_array($schedule)) {
        return $schedule;
    }
    $g1to5 = range(1, 5);
    $g6to10 = range(6, 10);
    $practicalCalendar = dent_term7_practical_calendar();
    $endoLocation = 'پری‌کلینیک منفی ۲';
    $theoryLocation = 'آمفی‌تئاتر ۹۰';
    $schedule = [
        'contractVersion' => DENT_TERM7_CONTRACT,
        'scheduleVersion' => DENT_TERM7_SCHEDULE_VERSION,
        'cohortKey' => DENT_TERM7_COHORT,
        'term' => 7,
        'timezone' => DENT_TERM7_TIMEZONE,
        'activeFrom' => '1405/06/28',
        'activeThrough' => $practicalCalendar['rotationBThrough'],
        'theoryThrough' => '1405/10/20',
        'foodUrl' => DENT_TERM7_FOOD_URL,
        'timePolicy' => [
            'theoryMorning' => ['start' => DENT_TERM7_THEORY_MORNING_START, 'end' => DENT_TERM7_THEORY_MORNING_END],
            'practicalMorning' => ['start' => DENT_TERM7_PRACTICAL_MORNING_START, 'end' => DENT_TERM7_PRACTICAL_MORNING_END],
            'thesisDefense' => ['start' => DENT_TERM7_THESIS_DEFENSE_START, 'end' => DENT_TERM7_THESIS_DEFENSE_END],
            'practicalAfternoon' => ['start' => DENT_TERM7_PRACTICAL_AFTERNOON_START, 'end' => DENT_TERM7_PRACTICAL_AFTERNOON_END],
        ],
        'theory' => [
            6 => [
                ['slug' => 'periodontology-theory-1', 'title' => 'پریو نظری ۱', 'start' => '07:00', 'end' => '08:00', 'location' => $theoryLocation],
            ],
            7 => [
                ['slug' => 'diagnostic-dentistry-3-sun', 'title' => 'دندانپزشکی تشخیصی ۳', 'start' => '07:00', 'end' => '08:00', 'location' => $theoryLocation],
            ],
            1 => [
                ['slug' => 'ent', 'title' => 'گوش و حلق و بینی', 'start' => '07:00', 'end' => '08:00', 'location' => $theoryLocation, 'activeFrom' => '1405/07/06', 'activeThrough' => '1405/09/23'],
                ['slug' => 'diagnostic-dentistry-3-mon', 'title' => 'دندانپزشکی تشخیصی ۳', 'start' => '11:30', 'end' => '12:30', 'location' => $theoryLocation],
                ['slug' => 'orthodontics-theory-1', 'title' => 'ارتودنسی نظری ۱', 'start' => '12:40', 'end' => '13:40', 'location' => $theoryLocation],
                ['slug' => 'endodontics-theory-1', 'title' => 'اندو نظری ۱', 'start' => '13:50', 'end' => '15:50', 'location' => $theoryLocation],
            ],
            2 => [
                ['slug' => 'oral-health-theory-2', 'title' => 'سلامت دهان نظری ۲', 'start' => '07:00', 'end' => '08:00', 'location' => $theoryLocation],
            ],
            3 => [
                ['slug' => 'partial-basics-theory', 'title' => 'مبانی پارسیل نظری', 'start' => '07:00', 'end' => '08:00', 'location' => $theoryLocation],
            ],
        ],
        'rotations' => [
            'A' => [
                'from' => '1405/06/28', 'through' => '1405/08/20',
                'days' => [
                    6 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [8, 10]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [6, 7]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [9]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g1to5),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [15]),
                        dent_term7_event('research-methods-2-practical', 'روش تحقیق ۲', 'afternoon', 'group10', $g1to5, $theoryLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [16]),
                    ],
                    7 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [6, 7]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [8, 9]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [10]),
                        dent_term7_event('pathology-practical-1', 'آسیب‌شناسی عملی ۱', 'morning', 'group10', $g1to5),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [16]),
                        dent_term7_event('endodontics-basics-2', 'مبانی اندو ۲', 'afternoon', 'group10', $g1to5, $endoLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [15]),
                    ],
                    1 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [8, 9]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [6, 10]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [7]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g1to5),
                    ],
                    2 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [6, 10]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [7, 9]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [8]),
                        dent_term7_event('pathology-practical-1', 'آسیب‌شناسی عملی ۱', 'morning', 'group10', $g1to5),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [17]),
                        dent_term7_event('endodontics-basics-2', 'مبانی اندو ۲', 'afternoon', 'group10', $g1to5, $endoLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [18]),
                    ],
                    3 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [7, 9]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [8, 10]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [6]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g1to5),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [18]),
                        dent_term7_event('research-methods-2-practical', 'روش تحقیق ۲', 'afternoon', 'group10', $g1to5, $theoryLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [17]),
                    ],
                ],
            ],
            'B' => [
                'from' => '1405/08/23', 'through' => $practicalCalendar['rotationBThrough'],
                'days' => [
                    6 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [1, 3]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [2, 5]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [4]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g6to10),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [11]),
                        dent_term7_event('research-methods-2-practical', 'روش تحقیق ۲', 'afternoon', 'group10', $g6to10, $theoryLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [12]),
                    ],
                    7 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [2, 5]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [1, 4]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [3]),
                        dent_term7_event('pathology-practical-1', 'آسیب‌شناسی عملی ۱', 'morning', 'group10', $g6to10),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [12]),
                        dent_term7_event('endodontics-basics-2', 'مبانی اندو ۲', 'afternoon', 'group10', $g6to10, $endoLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [11]),
                    ],
                    1 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [1, 4]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [2, 3]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [5]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g6to10),
                    ],
                    2 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [2, 3]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [4, 5]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [1]),
                        dent_term7_event('pathology-practical-1', 'آسیب‌شناسی عملی ۱', 'morning', 'group10', $g6to10),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [13]),
                        dent_term7_event('endodontics-basics-2', 'مبانی اندو ۲', 'afternoon', 'group10', $g6to10, $endoLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [14]),
                    ],
                    3 => [
                        dent_term7_event('oral-disease-practical-1', 'بیماری‌های دهان عملی ۱', 'morning', 'group10', [4, 5]),
                        dent_term7_event('partial-practical-1', 'پروتز پارسیل عملی ۱', 'morning', 'group10', [1, 3]),
                        dent_term7_event('restorative-practical-2', 'ترمیمی عملی ۲', 'morning', 'group10', [2]),
                        dent_term7_event('oral-health-practical-2', 'سلامت دهان عملی ۲', 'morning', 'group10', $g6to10),
                        dent_term7_event('restorative-practical-2-pm', 'ترمیمی عملی ۲', 'afternoon', 'group8', [14]),
                        dent_term7_event('research-methods-2-practical', 'روش تحقیق ۲', 'afternoon', 'group10', $g6to10, $theoryLocation),
                        dent_term7_event('surgery-practical-2', 'جراحی عملی ۲', 'afternoon', 'group8', [13]),
                    ],
                ],
            ],
        ],
        'practicalClosures' => $practicalCalendar['closures'],
        'makeupDays' => array_map(static fn(array $day): int => $day['weekday'], $practicalCalendar['makeup']),
        // Prepared for later owner-provided requirements; intentionally empty now.
        'prepChecklists' => [],
    ];
    return $schedule;
}

function dent_term7_practical_closure_reason(string $jalaliDate): string
{
    $schedule = dent_term7_schedule();
    return match ($schedule['practicalClosures'][$jalaliDate] ?? '') {
        'board' => 'بخش‌های عملی به علت برگزاری آزمون بورد تخصصی تعطیل است.',
        'official' => 'بخش‌های عملی طبق برنامه آموزش تعطیل است.',
        default => '',
    };
}

function dent_term7_weekday_label(int $weekday): string
{
    return [1 => 'دوشنبه', 2 => 'سه‌شنبه', 3 => 'چهارشنبه', 4 => 'پنجشنبه', 5 => 'جمعه', 6 => 'شنبه', 7 => 'یکشنبه'][$weekday] ?? '';
}

function dent_term7_jalali_key(DateTimeImmutable $date): string
{
    $local = $date->setTimezone(new DateTimeZone(DENT_TERM7_TIMEZONE));
    [$year, $month, $day] = notifications_gregorian_to_jalali((int) $local->format('Y'), (int) $local->format('n'), (int) $local->format('j'));
    return sprintf('%04d/%02d/%02d', $year, $month, $day);
}

/**
 * Course-only afternoon restorative subgroups. Never reinterpret the official
 * group8 (11..18) or group10 (1..10) assignment as these 1..4 subgroups.
 * Weekdays use ISO-8601 numbering: Sat=6, Sun=7, Tue=2, Wed=3.
 */
function dent_term7_restorative_pm_weekday(?int $subgroup): ?int
{
    return [1 => 2, 2 => 3, 3 => 7, 4 => 6][$subgroup ?? 0] ?? null;
}

function dent_term7_assignment_for_student(string $studentNumber, ?array $state = null): array
{
    $studentNumber = dent_normalize_student_number($studentNumber);
    $state = $state ?? dent_term7_state_read();
    return is_array($state['assignments'][$studentNumber] ?? null)
        ? $state['assignments'][$studentNumber]
        : [
            'studentNumber' => $studentNumber,
            'cohortKey' => DENT_TERM7_COHORT,
            'term' => 7,
            'group10' => null,
            'group8' => null,
            'oralHealthRotationAWeekday' => null,
            'oralHealthRotationBWeekday' => null,
            'restorativePmSubgroup' => null,
        ];
}

function dent_term7_event_matches(array $event, array $assignment, string $rotation = '', int $weekday = 0): bool
{
    $selector = (string) ($event['selector'] ?? '');
    // The official afternoon restorative template is replaced only for
    // explicitly assigned students in rotation B. Unassigned peers retain it.
    if ($rotation === 'B'
        && (string) ($event['slug'] ?? '') === 'restorative-practical-2-pm'
        && is_int($assignment['restorativePmSubgroup'] ?? null)) {
        return false;
    }
    $group = $selector === 'group10' ? ($assignment['group10'] ?? null) : ($selector === 'group8' ? ($assignment['group8'] ?? null) : null);
    if (!is_int($group) || !in_array($group, is_array($event['groups'] ?? null) ? $event['groups'] : [], true)) {
        return false;
    }
    if ((string) ($event['slug'] ?? '') === 'oral-health-practical-2' && in_array($rotation, ['A', 'B'], true)) {
        $field = $rotation === 'A' ? 'oralHealthRotationAWeekday' : 'oralHealthRotationBWeekday';
        $assignedWeekday = $assignment[$field] ?? null;
        return is_int($assignedWeekday) && $assignedWeekday === $weekday;
    }
    return true;
}

function dent_term7_theory_events(array $events, string $jalaliDate = ''): array
{
    $out = [];
    foreach ($events as $event) {
        if (!is_array($event)) continue;
        $activeFrom = trim((string) ($event['activeFrom'] ?? ''));
        $activeThrough = trim((string) ($event['activeThrough'] ?? ''));
        if ($jalaliDate !== '' && $activeFrom !== '' && strcmp($jalaliDate, $activeFrom) < 0) continue;
        if ($jalaliDate !== '' && $activeThrough !== '' && strcmp($jalaliDate, $activeThrough) > 0) continue;
        if ($jalaliDate !== '' && classops_term7_syllabus_theory_occurrence_cancelled((string) ($event['slug'] ?? ''), $jalaliDate)) continue;
        // A recurring timetable slot cannot outlive the dated theory syllabus.
        // Use effective dates (including confirmed moves and extra occurrences),
        // not a separately maintained hard-coded course end.
        if ($jalaliDate !== '') {
            $mapping = classops_term7_syllabus_course_for_slug((string) ($event['slug'] ?? ''));
            $lastDate = '';
            foreach ($mapping['course']['sessions'] ?? [] as $session) {
                foreach ($session['canonicalDates'] ?? $session['dates'] ?? [] as $date) {
                    if (is_string($date) && classops_term7_syllabus_jalali_day_of_year($date) !== null
                        && strcmp($date, $lastDate) > 0) $lastDate = $date;
                }
            }
            if ($lastDate !== '' && strcmp($jalaliDate, $lastDate) > 0) continue;
        }
        $event['eventType'] = 'theory';
        $event['source'] = 'official-theory-schedule';
        $out[] = $event;
    }
    return $out;
}

function dent_term7_resolve_jalali(string $jalaliDate, int $weekday, array $assignment = []): array
{
    $schedule = dent_term7_schedule();
    $inTerm = strcmp($jalaliDate, (string) $schedule['activeFrom']) >= 0
        && strcmp($jalaliDate, (string) $schedule['activeThrough']) <= 0;
    $inTheory = $inTerm && strcmp($jalaliDate, (string) $schedule['theoryThrough']) <= 0;
    $theory = $inTheory ? dent_term7_theory_events(is_array($schedule['theory'][$weekday] ?? null) ? $schedule['theory'][$weekday] : [], $jalaliDate) : [];
    // Project owner date corrections share one source with the syllabus and
    // therefore remain consistent in the bot, reminders, and ClassOps views.
    if ($inTheory) {
        foreach (classops_term7_syllabus_theory_date_moves() as $key => $move) {
            if ((string) ($move['to'] ?? '') !== $jalaliDate || !empty($move['reuseExistingSlot'])) continue;
            $parts = explode('|', (string) $key, 3);
            if (count($parts) !== 3) continue;
            foreach ($schedule['theory'] as $scheduledEvents) {
                foreach ($scheduledEvents as $template) {
                    if ((string) ($template['slug'] ?? '') !== $parts[0]) continue;
                    $added = $template;
                    if (empty($move['timeConfirmed'])) {
                        $added['start'] = '';
                        $added['end'] = '';
                        $added['location'] = '';
                    }
                    $added['eventType'] = 'theory';
                    $added['source'] = 'owner-confirmed-theory-reschedule';
                    $theory[] = $added;
                    break 2;
                }
            }
        }
    }
    $rotation = '';
    $matchRotation = '';
    $matchWeekday = $weekday;
    $practicalSource = [];
    $closureReason = dent_term7_practical_closure_reason($jalaliDate);
    $closed = $closureReason !== '';
    if (!$closed && isset($schedule['makeupDays'][$jalaliDate])) {
        $rotation = 'makeup';
        $matchRotation = 'B';
        $sourceWeekday = (int) $schedule['makeupDays'][$jalaliDate];
        $matchWeekday = $sourceWeekday;
        $practicalSource = $schedule['rotations']['B']['days'][$sourceWeekday] ?? [];
    } elseif (!$closed) {
        foreach (['A', 'B'] as $candidate) {
            $config = $schedule['rotations'][$candidate];
            if (strcmp($jalaliDate, (string) $config['from']) >= 0 && strcmp($jalaliDate, (string) $config['through']) <= 0) {
                $rotation = $candidate;
                $matchRotation = $candidate;
                $practicalSource = is_array($config['days'][$weekday] ?? null) ? $config['days'][$weekday] : [];
                break;
            }
        }
    }
    $morning = [];
    $afternoon = [];
    foreach ($practicalSource as $event) {
        if (!is_array($event) || !dent_term7_event_matches($event, $assignment, $matchRotation, $matchWeekday)) {
            continue;
        }
        $sourceOccurrence = classops_term7_syllabus_source_occurrence_decision(
            trim((string) ($event['slug'] ?? '')),
            $jalaliDate,
            $matchRotation
        );
        if ($sourceOccurrence === false) {
            continue;
        }
        // Research Methods 2: revised recurring clock from 29 Mehr onward.
        // Preserve historical dates, the 22 Mehr one-off, and other rotations.
        if ((string) ($event['slug'] ?? '') === 'research-methods-2-practical'
            && strcmp($jalaliDate, '1405/07/29') >= 0) {
            $event['start'] = '12:00';
            $event['end'] = '14:00';
        }
        if ((string) ($event['period'] ?? '') === 'afternoon') {
            $afternoon[] = $event;
        } else {
            $morning[] = $event;
        }
    }
    // A named course subgroup is an individual timetable override. Reuse the
    // existing event pipeline for web, Telegram, Bale and notifications.
    $subgroup = $assignment['restorativePmSubgroup'] ?? null;
    if (!$closed && $inTerm && $matchRotation === 'B' && is_int($subgroup)
        && dent_term7_restorative_pm_weekday($subgroup) === $matchWeekday
        && classops_term7_syllabus_source_occurrence_decision(
            'restorative-practical-2-pm', $jalaliDate, $matchRotation
        ) !== false) {
        $custom = dent_term7_event(
            'restorative-practical-2-pm', 'ترمیمی عملی ۲ — گروه ' . dent_to_fa_digits((string) $subgroup),
            'afternoon', 'restorativePmSubgroup', [$subgroup]
        );
        $custom['source'] = 'owner-confirmed-restorative-subgroup';
        $custom['subgroupNumber'] = $subgroup;
        $afternoon[] = $custom;
    }
    $timingRotation = $matchRotation !== '' ? $matchRotation : $rotation;
    return [
        'date' => $jalaliDate,
        'weekday' => $weekday,
        'weekdayLabel' => dent_term7_weekday_label($weekday),
        'inTerm' => $inTerm,
        'inTheoryWindow' => $inTheory,
        'rotation' => $rotation,
        'syllabusRotation' => $timingRotation,
        'practicalClosed' => $closed,
        'practicalClosureReason' => $closureReason,
        'theory' => $theory,
        'practicalMorning' => $morning,
        'practicalAfternoon' => $afternoon,
        'missingGroup10' => !isset($assignment['group10']) || !is_int($assignment['group10']),
        'missingGroup8' => !isset($assignment['group8']) || !is_int($assignment['group8']),
        'missingOralHealthRotationA' => $matchRotation === 'A'
            && is_int($assignment['group10'] ?? null)
            && in_array((int) $assignment['group10'], range(1, 5), true)
            && !is_int($assignment['oralHealthRotationAWeekday'] ?? null),
        'missingOralHealthRotationB' => $matchRotation === 'B'
            && is_int($assignment['group10'] ?? null)
            && in_array((int) $assignment['group10'], range(6, 10), true)
            && !is_int($assignment['oralHealthRotationBWeekday'] ?? null),
    ];
}

function dent_term7_resolve_date(DateTimeImmutable $date, array $assignment = []): array
{
    $local = $date->setTimezone(new DateTimeZone(DENT_TERM7_TIMEZONE));
    return dent_term7_resolve_jalali(dent_term7_jalali_key($local), (int) $local->format('N'), $assignment);
}

function dent_term7_enriched_event_groups(array $resolved): array
{
    $jalaliDate = trim((string) ($resolved['date'] ?? ''));
    $rotation = trim((string) ($resolved['syllabusRotation'] ?? $resolved['rotation'] ?? ''));
    return [
        'theory' => classops_term7_syllabus_enrich_events(
            is_array($resolved['theory'] ?? null) ? $resolved['theory'] : [],
            $jalaliDate,
            $rotation
        ),
        'practicalMorning' => classops_term7_syllabus_enrich_events(
            is_array($resolved['practicalMorning'] ?? null) ? $resolved['practicalMorning'] : [],
            $jalaliDate,
            $rotation
        ),
        'practicalAfternoon' => classops_term7_syllabus_enrich_events(
            is_array($resolved['practicalAfternoon'] ?? null) ? $resolved['practicalAfternoon'] : [],
            $jalaliDate,
            $rotation
        ),
    ];
}

function dent_term7_clock_sort_value(string $clock): int
{
    $clock = trim($clock);
    if (preg_match('/^([01][0-9]|2[0-3]):([0-5][0-9])$/D', $clock, $match) !== 1) {
        return PHP_INT_MAX;
    }
    return ((int) $match[1] * 60) + (int) $match[2];
}

/** A confirmed department presentation can fall on a compensatory date without
 * the ordinary practical event. Both structured and text summaries reuse it. */
function dent_term7_ensure_personal_presentation_event(array $groups, ?array $presentation): array
{
    if ($presentation === null || empty($presentation['classStart']) || empty($presentation['classEnd'])) return $groups;
    foreach ($groups as $events) {
        foreach ($events as $event) {
            if (($event['slug'] ?? '') === 'oral-disease-practical-1') return $groups;
        }
    }
    $groups['practicalMorning'][] = [
        'slug' => 'oral-disease-practical-1',
        'title' => 'بیماری‌های دهان عملی ۱ — ' . (!empty($presentation['compensatory']) ? 'ارائهٔ جبرانی' : 'ارائهٔ سمینار'),
        'start' => (string) $presentation['classStart'],
        'end' => (string) $presentation['classEnd'],
    ];
    usort($groups['practicalMorning'], static fn(array $a, array $b): int => dent_term7_clock_sort_value((string) ($a['start'] ?? '')) <=> dent_term7_clock_sort_value((string) ($b['start'] ?? '')));
    return $groups;
}

function dent_term7_ordered_schedule_rows(array $resolved, string $studentNumber = ''): array
{
    $groups = dent_term7_enriched_event_groups($resolved);
    $rows = [];
    $ordinal = 0;
    $jalaliDate = trim((string) ($resolved['date'] ?? ''));
    $personalPresentation = $studentNumber !== '' && $jalaliDate !== ''
        ? dent_term7_oral_disease_public_presentation_on_date($studentNumber, $jalaliDate)
        : null;
    $groups = dent_term7_ensure_personal_presentation_event($groups, $personalPresentation);
    $append = static function (array $events, string $kind, string $period) use (&$rows, &$ordinal, $personalPresentation): void {
        foreach ($events as $event) {
            if (!is_array($event)) {
                continue;
            }
            $row = [
                'kind' => $kind,
                'period' => $period,
                'title' => (string) ($event['title'] ?? ''),
                'start' => trim((string) ($event['start'] ?? '')),
                'end' => trim((string) ($event['end'] ?? '')),
                'location' => dent_term7_event_display_location($event),
                'instructor' => trim((string) ($event['instructor'] ?? '')),
                'resident' => trim((string) ($event['resident'] ?? '')),
                '_ordinal' => $ordinal++,
            ];
            if (
                (string) ($event['slug'] ?? '') === 'oral-disease-practical-1'
                && is_array($personalPresentation)
            ) {
                $row['presentationTopic'] = (string) ($personalPresentation['topic'] ?? '');
                $row['presentationPartners'] = is_array($personalPresentation['partners'] ?? null)
                    ? $personalPresentation['partners']
                    : [];
            }
            $rows[] = $row;
            $quizTitle = trim((string) ($event['quizTitle'] ?? ''));
            if ($quizTitle !== '') {
                $assessment = $row;
                $assessment['kind'] = 'quiz';
                $assessment['title'] = $quizTitle . ' — ' . (string) ($event['courseTitle'] ?? $event['title'] ?? '');
                $assessment['instructor'] = trim((string) ($event['quizInstructor'] ?? $event['instructor'] ?? ''));
                $assessment['quizSourceLabel'] = trim((string) ($event['quizSourceLabel'] ?? ''));
                $assessment['_ordinal'] = $ordinal++;
                unset($assessment['presentationTopic'], $assessment['presentationPartners']);
                $rows[] = $assessment;
            }
        }
    };
    $append(is_array($groups['theory'] ?? null) ? $groups['theory'] : [], 'theory', 'theory');
    $append(is_array($groups['practicalMorning'] ?? null) ? $groups['practicalMorning'] : [], 'practical', 'morning');
    $append(is_array($groups['practicalAfternoon'] ?? null) ? $groups['practicalAfternoon'] : [], 'practical', 'afternoon');

    usort($rows, static function (array $left, array $right): int {
        $leftStart = dent_term7_clock_sort_value((string) ($left['start'] ?? ''));
        $rightStart = dent_term7_clock_sort_value((string) ($right['start'] ?? ''));
        if ($leftStart !== $rightStart) {
            return $leftStart <=> $rightStart;
        }
        $leftEnd = dent_term7_clock_sort_value((string) ($left['end'] ?? ''));
        $rightEnd = dent_term7_clock_sort_value((string) ($right['end'] ?? ''));
        if ($leftEnd !== $rightEnd) {
            return $leftEnd <=> $rightEnd;
        }
        $titleCompare = strcmp((string) ($left['title'] ?? ''), (string) ($right['title'] ?? ''));
        if ($titleCompare !== 0) {
            return $titleCompare;
        }
        return (int) ($left['_ordinal'] ?? 0) <=> (int) ($right['_ordinal'] ?? 0);
    });

    foreach ($rows as &$row) {
        unset($row['_ordinal']);
    }
    unset($row);
    return $rows;
}

function dent_term7_event_display_location(array $event): string
{
    $mode = trim((string) ($event['sessionMode'] ?? ''));
    if (in_array($mode, ['virtual', 'offline'], true)) {
        $label = trim((string) ($event['sessionModeLabel'] ?? ''));
        return $label !== '' ? $label : classops_term7_syllabus_mode_label($mode);
    }
    return trim((string) ($event['location'] ?? ''));
}

function dent_term7_summary_body(array $resolved, string $studentNumber = '', string $dayLabel = 'فردا'): string
{
    $groups = dent_term7_enriched_event_groups($resolved);
    $lines = [];
    $closureReason = trim((string) ($resolved['practicalClosureReason'] ?? ''));
    if ($closureReason !== '') {
        $lines[] = 'ℹ️ ' . $closureReason;
        $lines[] = '';
    }
    $jalaliDate = trim((string) ($resolved['date'] ?? ''));
    $personalPresentation = $studentNumber !== '' && $jalaliDate !== ''
        ? dent_term7_oral_disease_public_presentation_on_date($studentNumber, $jalaliDate)
        : null;
    $groups = dent_term7_ensure_personal_presentation_event($groups, $personalPresentation);
    $theory = $groups['theory'];
    $morning = $groups['practicalMorning'];
    $afternoon = $groups['practicalAfternoon'];
    $appendEvents = static function (array &$target, array $events) use ($personalPresentation): void {
        foreach ($events as $event) {
            $target[] = '• ' . dent_to_fa_digits((string) ($event['title'] ?? ''));
            $start = trim((string) ($event['start'] ?? ''));
            $end = trim((string) ($event['end'] ?? ''));
            if ($start !== '') {
                $time = $end !== '' ? $start . ' تا ' . $end : $start;
                $target[] = '  ⏰ ' . dent_to_fa_digits($time);
            }
            if (
                (string) ($event['slug'] ?? '') === 'oral-disease-practical-1'
                && is_array($personalPresentation)
            ) {
                $target[] = '  🎤 شما ارائه دارید: ' . (string) ($personalPresentation['topic'] ?? '');
                $partners = is_array($personalPresentation['partners'] ?? null)
                    ? $personalPresentation['partners']
                    : [];
                $target[] = '  👥 همراه: ' . ($partners === [] ? 'انفرادی' : implode('، ', $partners));
            }
            $instructor = trim((string) ($event['instructor'] ?? ''));
            if ($instructor !== '') {
                $target[] = '  👤 ' . $instructor;
            }
            $resident = trim((string) ($event['resident'] ?? ''));
            if ($resident !== '') {
                $target[] = '  🩺 رزیدنت مسئول: ' . $resident;
            }
            $displayLocation = dent_term7_event_display_location($event);
            if ($displayLocation !== '') {
                $target[] = '  📍 ' . $displayLocation;
            }
        }
    };
    $lines[] = '📚 کلاس‌های نظری';
    if ($theory === []) {
        $lines[] = '• کلاس نظری ثبت‌شده‌ای ندارد.';
    } else {
        $appendEvents($lines, $theory);
    }
    $lines[] = '';
    $lines[] = '🦷 کارآموزی صبح';
    if ($morning === []) {
        $lines[] = '• برنامه‌ای برای گروه شما ثبت نشده است.';
    } else {
        $appendEvents($lines, $morning);
    }
    $lines[] = '';
    $lines[] = '🌆 کارآموزی عصر';
    if ($afternoon === []) {
        $lines[] = '• برنامه‌ای برای گروه شما ثبت نشده است.';
    } else {
        $appendEvents($lines, $afternoon);
    }
    $quizRows = array_values(array_filter(dent_term7_ordered_schedule_rows($resolved, $studentNumber),
        static fn(array $row): bool => ($row['kind'] ?? '') === 'quiz'));
    if ($quizRows !== []) {
        $lines[] = '';
        $lines[] = '📝 کوییزها';
        foreach ($quizRows as $quizRow) {
            $lines[] = '• ' . dent_to_fa_digits((string) ($quizRow['title'] ?? 'کوییز'));
            if (trim((string) ($quizRow['quizSourceLabel'] ?? '')) !== '') {
                $lines[] = '  📖 ' . (string) $quizRow['quizSourceLabel'];
            }
            if (trim((string) ($quizRow['instructor'] ?? '')) !== '') {
                $lines[] = '  👤 ' . (string) $quizRow['instructor'];
            }
            if (trim((string) ($quizRow['start'] ?? '')) !== '') {
                $lines[] = '  ⏰ در بازه کلاس ' . dent_to_fa_digits((string) $quizRow['start'] . ' تا ' . (string) ($quizRow['end'] ?? ''));
            }
        }
    }
    if (!empty($resolved['missingGroup10']) || !empty($resolved['missingGroup8'])) {
        $lines[] = '';
        $lines[] = 'ℹ️ گروه کارآموزی شما هنوز به‌طور کامل در سامانه ثبت نشده است؛ برنامه عملی حدس زده نمی‌شود.';
    }
    if (!empty($resolved['missingOralHealthRotationA']) || !empty($resolved['missingOralHealthRotationB'])) {
        $lines[] = '';
        $lines[] = 'ℹ️ روز سلامت دهان عملی ۲ شما برای این روتیشن هنوز ثبت نشده است؛ این بخش حدس زده نمی‌شود.';
    }
    if ($theory === [] && $morning === [] && $afternoon === []) {
        $lines[] = '';
        $lines[] = 'برای ' . $dayLabel . ' برنامه ثبت‌شده‌ای ندارید.';
    }
    if ($dayLabel === 'فردا') {
        $lines[] = '';
        $lines[] = '✅ برای فردا';
        $lines[] = '• مورد تکمیلی ثبت نشده است.';
    }
    return implode("\n", $lines);
}

function dent_term7_user_is_eligible(array $user): bool
{
    return dent_user_cohort_key($user) === DENT_TERM7_COHORT
        && dent_normalize_student_number((string) ($user['studentNumber'] ?? '')) !== '';
}

function dent_term7_jalali_in_active_window(string $jalaliDate): bool
{
    $schedule = dent_term7_schedule();
    return strcmp($jalaliDate, (string) $schedule['activeFrom']) >= 0
        && strcmp($jalaliDate, (string) $schedule['activeThrough']) <= 0;
}

function dent_term7_linked_eligible_users(): array
{
    if (!function_exists('dent_bot_store_read')) {
        return [];
    }
    $result = dent_bot_store_read(static function (array $store): array {
        $users = [];
        foreach (is_array($store['links'] ?? null) ? $store['links'] : [] as $link) {
            if (!is_array($link)) {
                continue;
            }
            $studentNumber = dent_normalize_student_number((string) ($link['studentNumber'] ?? ''));
            $user = $studentNumber !== '' ? dent_get_user_record($studentNumber) : null;
            if (is_array($user) && dent_term7_user_is_eligible($user)) {
                $users[$studentNumber] = $user;
            }
        }
        return ['users' => $users];
    });
    return is_array($result['users'] ?? null) ? $result['users'] : [];
}

function dent_term7_food_week_key(DateTimeImmutable $local): string
{
    $weekday = (int) $local->format('N');
    $tuesday = $weekday === 3 ? $local->modify('-1 day') : $local;
    return $tuesday->format('Y-m-d');
}

function dent_term7_food_confirmation_key(string $studentNumber, string $weekKey): string
{
    return hash('sha256', dent_normalize_student_number($studentNumber) . ':' . $weekKey);
}

function dent_term7_food_is_confirmed(string $studentNumber, string $weekKey, ?array $state = null): bool
{
    $state = $state ?? dent_term7_state_read();
    $key = dent_term7_food_confirmation_key($studentNumber, $weekKey);
    return !empty($state['foodConfirmations'][$key]['confirmed']);
}

function dent_term7_confirm_food(array $user, string $weekKey, string $platform): array
{
    if (!dent_term7_user_is_eligible($user)) {
        dent_error('این یادآوری برای حساب شما فعال نیست.', 403, ['code' => 'ACADEMIC_COHORT_REQUIRED']);
    }
    if (preg_match('/^\d{4}-\d{2}-\d{2}$/', $weekKey) !== 1 || !in_array($platform, ['telegram', 'bale'], true)) {
        dent_error('چرخه رزرو غذا معتبر نیست.', 422, ['code' => 'INVALID_FOOD_CYCLE']);
    }
    $studentNumber = dent_normalize_student_number((string) $user['studentNumber']);
    return dent_term7_state_with_lock(static function (array &$state) use ($studentNumber, $weekKey, $platform): array {
        $key = dent_term7_food_confirmation_key($studentNumber, $weekKey);
        $already = !empty($state['foodConfirmations'][$key]['confirmed']);
        if (!$already) {
            $now = dent_iso_now();
            $state['foodConfirmations'][$key] = [
                'studentNumber' => $studentNumber,
                'cohortKey' => DENT_TERM7_COHORT,
                'weekKey' => $weekKey,
                'confirmed' => true,
                'confirmedAt' => $now,
                'confirmedVia' => $platform,
                'updatedAt' => $now,
            ];
        }
        return ['confirmed' => true, 'alreadyConfirmed' => $already, 'weekKey' => $weekKey];
    });
}

function dent_term7_food_action_ref(string $studentNumber, string $weekKey): string
{
    return substr(hash_hmac('sha256', 'food:' . $studentNumber . ':' . $weekKey, dent_auth_secret_key()), 0, 18);
}

function dent_term7_scheduler_claim_slot(string $slotKey, int $now): bool
{
    return dent_term7_state_with_lock(static function (array &$state) use ($slotKey, $now): bool {
        $existing = is_array($state['schedulerSlots'][$slotKey] ?? null) ? $state['schedulerSlots'][$slotKey] : [];
        if ((string) ($existing['status'] ?? '') === 'completed') {
            return false;
        }
        if ((string) ($existing['status'] ?? '') === 'leased' && (int) ($existing['leaseUntil'] ?? 0) > $now) {
            return false;
        }
        $state['schedulerSlots'][$slotKey] = [
            'status' => 'leased',
            'leaseUntil' => $now + 180,
            'attempts' => max(0, (int) ($existing['attempts'] ?? 0)) + 1,
            'startedAt' => dent_iso_now(),
            'completedAt' => '',
        ];
        if (count($state['schedulerSlots']) > 120) {
            $state['schedulerSlots'] = array_slice($state['schedulerSlots'], -120, null, true);
        }
        return true;
    });
}

function dent_term7_scheduler_finish_slot(string $slotKey, bool $success): void
{
    dent_term7_state_with_lock(static function (array &$state) use ($slotKey, $success): array {
        $slot = is_array($state['schedulerSlots'][$slotKey] ?? null) ? $state['schedulerSlots'][$slotKey] : [];
        $slot['status'] = $success ? 'completed' : 'leased';
        $slot['leaseUntil'] = $success ? 0 : time() + 60;
        $slot['attempts'] = max(1, (int) ($slot['attempts'] ?? 1));
        $slot['startedAt'] = (string) (($slot['startedAt'] ?? '') ?: dent_iso_now());
        $slot['completedAt'] = $success ? dent_iso_now() : '';
        $state['schedulerSlots'][$slotKey] = $slot;
        return [];
    });
}

function dent_term7_food_slot(DateTimeImmutable $local): ?array
{
    $weekday = (int) $local->format('N');
    $hour = (int) $local->format('G');
    $slots = $weekday === 2 ? [15, 17, 19, 21, 23] : ($weekday === 3 ? [1, 3, 5] : []);
    foreach ($slots as $index => $slotHour) {
        $nextHour = $slots[$index + 1] ?? ($weekday === 2 ? 24 : 6);
        if ($hour >= $slotHour && $hour < $nextHour) {
            return ['hour' => $slotHour, 'weekKey' => dent_term7_food_week_key($local)];
        }
    }
    return null;
}

function dent_term7_notification_food_context(array $record): ?array
{
    if ((string) ($record['source'] ?? '') !== 'food-reservation') {
        return null;
    }
    $meta = is_array($record['meta'] ?? null) ? $record['meta'] : [];
    $weekKey = trim((string) ($meta['foodWeekKey'] ?? ''));
    return preg_match('/^\d{4}-\d{2}-\d{2}$/', $weekKey) === 1 ? ['weekKey' => $weekKey] : null;
}

function dent_term7_notification_is_suppressed_for_user(array $record, array $user): bool
{
    $context = dent_term7_notification_food_context($record);
    return $context !== null && dent_term7_food_is_confirmed((string) ($user['studentNumber'] ?? ''), $context['weekKey']);
}

function dent_term7_public_actions_for_notification(array $record, array $user): array
{
    if (dent_term7_notification_is_suppressed_for_user($record, $user)) {
        return [];
    }
    return is_array($record['actions'] ?? null) ? $record['actions'] : [];
}

function dent_term7_perform_notification_action(array $user, string $platform, array $record, string $actionRef): array
{
    $context = dent_term7_notification_food_context($record);
    if ($context === null) {
        dent_error('این عملیات اعلان پشتیبانی نمی‌شود.', 422, ['code' => 'NOTIFICATION_ACTION_UNSUPPORTED']);
    }
    $expected = '';
    foreach (is_array($record['actions'] ?? null) ? $record['actions'] : [] as $action) {
        if (is_array($action) && hash_equals((string) ($action['ref'] ?? ''), $actionRef)) {
            $expected = $actionRef;
            break;
        }
    }
    if ($expected === '') {
        dent_error('این عملیات دیگر معتبر نیست.', 409, ['code' => 'NOTIFICATION_ACTION_EXPIRED']);
    }
    $result = dent_term7_confirm_food($user, $context['weekKey'], $platform);
    return [
        'success' => true,
        'message' => !empty($result['alreadyConfirmed']) ? 'رزرو غذا قبلاً ثبت شده بود.' : 'رزرو غذا ثبت شد؛ یادآوری‌های باقی‌مانده این هفته متوقف شدند.',
        'state' => $result,
    ];
}

/**
 * Independent quiz reminder built strictly from the same person-scoped schedule
 * rows used by daily/weekly views. A quiz inherits only its class window; its
 * exact minute within that class is not assumed.
 */
function dent_term7_quiz_notification_candidate(array $row, array $resolved, string $studentNumber, string $phase): array
{
    $date = (string) ($resolved['date'] ?? '');
    $title = trim((string) ($row['title'] ?? 'کوییز'));
    $instructor = trim((string) ($row['instructor'] ?? ''));
    $start = trim((string) ($row['start'] ?? ''));
    $end = trim((string) ($row['end'] ?? ''));
    $location = trim((string) ($row['location'] ?? ''));
    $sourceLabel = trim((string) ($row['quizSourceLabel'] ?? ''));
    $phaseLabel = $phase === 'today' ? 'امروز' : 'فردا';
    $body = [
        '📅 ' . (string) ($resolved['weekdayLabel'] ?? '') . ' ' . dent_to_fa_digits($date),
        '📝 ' . dent_to_fa_digits($title),
    ];
    if ($sourceLabel !== '') $body[] = '📖 ' . $sourceLabel;
    if ($instructor !== '') $body[] = '👤 ' . $instructor;
    if ($start !== '') $body[] = '⏰ بازهٔ کلاس: ' . dent_to_fa_digits($start . ($end !== '' ? ' تا ' . $end : ''));
    if ($location !== '') $body[] = '📍 ' . $location;
    $body[] = '';
    $body[] = 'این کوییز به‌صورت مستقل از اعلان برنامهٔ روزانه یادآوری شده است.';
    return [
        'source' => 'academic-term7-quiz',
        'sourceKey' => 'quiz:' . CLASSOPS_TERM7_SYLLABUS_VERSION . ':' . $date . ':'
            . substr(hash('sha256', $title . '|' . $instructor . '|' . $start), 0, 16)
            . ':' . $phase . ':' . $studentNumber,
        'title' => '📝 یادآوری کوییز ' . $phaseLabel . ' | ' . dent_to_fa_digits($title),
        'body' => implode("\n", $body),
        'tone' => 'warn',
        'meta' => [
            'important' => true,
            'quizDate' => $date,
            'quizTitle' => $title,
            'quizInstructor' => $instructor,
            'quizSourceLabel' => $sourceLabel,
            'quizPhase' => $phase,
            'quizClassWindow' => ['start' => $start, 'end' => $end],
        ],
    ];
}

function dent_term7_scheduler_tick(?DateTimeImmutable $now = null): array
{
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $local = ($now ?? new DateTimeImmutable('now', $timezone))->setTimezone($timezone);
    $tomorrow = $local->modify('+1 day');
    $academicHour = (int) $local->format('G');
    $upcomingFinals = dent_term7_upcoming_final_exams($tomorrow);
    $finalDue = dent_term7_final_exam_due($local);
    $academicDue = in_array($academicHour, [16, 21], true)
        && (dent_term7_jalali_in_active_window(dent_term7_jalali_key($tomorrow)) || $upcomingFinals !== []);
    // Evening-before (16:00, with 21:00 as fallback) and morning-of (07:00,
    // with 08:00 as fallback) use idempotent source keys per quiz/student/phase.
    $quizPhase = in_array($academicHour, [16, 21], true) ? 'tomorrow'
        : (in_array($academicHour, [7, 8], true) ? 'today' : '');
    $quizDate = $quizPhase === 'today' ? $local : $tomorrow;
    $quizDue = $quizPhase !== ''
        && dent_term7_jalali_in_active_window(dent_term7_jalali_key($quizDate));
    $foodSlot = dent_term7_food_slot($local);
    if ($foodSlot !== null && !dent_term7_jalali_in_active_window(dent_term7_jalali_key($local))) {
        $foodSlot = null;
    }
    if (!$academicDue && !$quizDue && $foodSlot === null && $finalDue === []) {
        return [
            'success' => true,
            'contractVersion' => DENT_TERM7_CONTRACT,
            'scheduleVersion' => DENT_TERM7_SCHEDULE_VERSION,
            'checkedAt' => $local->format(DATE_ATOM),
            'eligibleUsers' => 0,
            'created' => 0,
            'existing' => 0,
            'errors' => [],
        ];
    }
    $users = dent_term7_linked_eligible_users();
    $created = 0;
    $existing = 0;
    $errors = [];

    $academicSlotKey = 'academic:' . $local->format('Y-m-d') . ':' . sprintf('%02d', $academicHour);
    if ($academicDue && dent_term7_scheduler_claim_slot($academicSlotKey, $local->getTimestamp())) {
        $slotErrors = [];
        $state = dent_term7_state_read();
        foreach ($users as $studentNumber => $user) {
            try {
                $assignment = dent_term7_assignment_for_student((string) $studentNumber, $state);
                $resolved = dent_term7_resolve_date($tomorrow, $assignment);
                $candidate = [
                    'source' => 'academic-term7',
                    // Preserve the 21:00 legacy key; the new 16:00 slot has its own identity.
                    'sourceKey' => 'term7:' . DENT_TERM7_SCHEDULE_VERSION . ':tomorrow:' . $tomorrow->format('Y-m-d')
                        . ($academicHour === 21 ? '' : ':' . sprintf('%02d', $academicHour)) . ':' . $studentNumber,
                    'title' => '📅 برنامه فردا | ' . $resolved['weekdayLabel'] . ' ' . dent_to_fa_digits((string) $resolved['date']),
                    'body' => dent_term7_summary_body($resolved, (string) $studentNumber)
                        . ($upcomingFinals === [] ? '' : "\n\n📝 امتحان‌های پیش رو\n" . dent_term7_final_exam_body($upcomingFinals)),
                    'tone' => 'accent',
                    'meta' => [
                        'important' => true,
                        'scheduleVersion' => DENT_TERM7_SCHEDULE_VERSION,
                        'academicScheduleRows' => dent_term7_ordered_schedule_rows($resolved, (string) $studentNumber),
                        'academicFinalExamRows' => $upcomingFinals,
                        'academicPracticalClosureReason' => (string) ($resolved['practicalClosureReason'] ?? ''),
                    ],
                ];
                $result = notifications_ensure_user_candidate($user, $candidate);
                !empty($result['created']) ? $created++ : $existing++;
            } catch (Throwable $error) {
                $slotErrors[] = 'academic:' . substr(hash('sha256', (string) $studentNumber), 0, 10);
            }
        }
        dent_term7_scheduler_finish_slot($academicSlotKey, $slotErrors === []);
        $errors = array_merge($errors, $slotErrors);
    }

    foreach ($finalDue as $due) {
        if (!dent_term7_scheduler_claim_slot($due['key'], $local->getTimestamp())) continue;
        $slotErrors = [];
        foreach ($users as $studentNumber => $user) {
            try {
                $candidate = [
                    'source' => $due['row']['typeLabel'] === 'میان‌ترم نظری' ? 'academic-term7-midterm-exam' : 'academic-term7-final-exam',
                    'sourceKey' => $due['key'] . ':' . $studentNumber,
                    'title' => '📝 یادآوری امتحان ' . ($due['row']['typeLabel'] === 'میان‌ترم نظری' ? 'میان‌ترم' : 'پایان‌ترم') . ' | ' . $due['label'],
                    'body' => dent_term7_final_exam_body([$due['row']]),
                    'tone' => 'warn',
                    'meta' => ['important' => true, 'academicFinalExamRows' => [$due['row']]],
                ];
                $result = notifications_ensure_user_candidate($user, $candidate);
                !empty($result['created']) ? $created++ : $existing++;
            } catch (Throwable $error) {
                $slotErrors[] = 'final-exam:' . substr(hash('sha256', (string) $studentNumber), 0, 10);
            }
        }
        dent_term7_scheduler_finish_slot($due['key'], $slotErrors === []);
        $errors = array_merge($errors, $slotErrors);
    }

    // Independently queue assessment notifications to the actual eligible
    // student's account, never a guessed whole-class audience.
    $quizSlotKey = 'quiz:' . $local->format('Y-m-d') . ':' . sprintf('%02d', $academicHour);
    if ($quizDue && dent_term7_scheduler_claim_slot($quizSlotKey, $local->getTimestamp())) {
        $slotErrors = [];
        $state = dent_term7_state_read();
        foreach ($users as $studentNumber => $user) {
            try {
                $assignment = dent_term7_assignment_for_student((string) $studentNumber, $state);
                $resolved = dent_term7_resolve_date($quizDate, $assignment);
                $rows = dent_term7_ordered_schedule_rows($resolved, (string) $studentNumber);
                foreach ($rows as $row) {
                    if (($row['kind'] ?? '') !== 'quiz') continue;
                    $candidate = dent_term7_quiz_notification_candidate($row, $resolved, (string) $studentNumber, $quizPhase);
                    $result = notifications_ensure_user_candidate($user, $candidate);
                    !empty($result['created']) ? $created++ : $existing++;
                }
            } catch (Throwable $error) {
                $slotErrors[] = 'quiz:' . substr(hash('sha256', (string) $studentNumber), 0, 10);
            }
        }
        dent_term7_scheduler_finish_slot($quizSlotKey, $slotErrors === []);
        $errors = array_merge($errors, $slotErrors);
    }

    $foodSlotKey = $foodSlot === null ? '' : 'food:' . $foodSlot['weekKey'] . ':' . sprintf('%02d', $foodSlot['hour']);
    if ($foodSlot !== null && dent_term7_scheduler_claim_slot($foodSlotKey, $local->getTimestamp())) {
        $slotErrors = [];
        $state = dent_term7_state_read();
        foreach ($users as $studentNumber => $user) {
            try {
                if (dent_term7_food_is_confirmed((string) $studentNumber, $foodSlot['weekKey'], $state)) {
                    continue;
                }
                $actionRef = dent_term7_food_action_ref((string) $studentNumber, $foodSlot['weekKey']);
                $candidate = [
                    'source' => 'food-reservation',
                    'sourceKey' => 'food:' . $foodSlot['weekKey'] . ':' . sprintf('%02d', $foodSlot['hour']) . ':' . $studentNumber,
                    'title' => '🍽 یادآوری رزرو غذا',
                    'body' => "مهلت رزرو غذای هفته بعد را از دست نده.\n\nاگر رزرو را انجام دادی، حتماً روی «✅ رزرو کردم» بزن. تا زمانی که تأیید نکنی، این یادآوری هر دو ساعت تا صبح چهارشنبه ادامه پیدا می‌کند.",
                    'tone' => 'warn',
                    'actions' => [['ref' => $actionRef, 'label' => '✅ رزرو کردم', 'style' => 'success']],
                    'meta' => [
                        'important' => true,
                        'foodWeekKey' => $foodSlot['weekKey'],
                        'externalUrl' => DENT_TERM7_FOOD_URL,
                    ],
                ];
                $result = notifications_ensure_user_candidate($user, $candidate);
                !empty($result['created']) ? $created++ : $existing++;
            } catch (Throwable $error) {
                $slotErrors[] = 'food:' . substr(hash('sha256', (string) $studentNumber), 0, 10);
            }
        }
        dent_term7_scheduler_finish_slot($foodSlotKey, $slotErrors === []);
        $errors = array_merge($errors, $slotErrors);
    }

    return [
        'success' => $errors === [],
        'contractVersion' => DENT_TERM7_CONTRACT,
        'scheduleVersion' => DENT_TERM7_SCHEDULE_VERSION,
        'checkedAt' => $local->format(DATE_ATOM),
        'eligibleUsers' => count($users),
        'created' => $created,
        'existing' => $existing,
        'errors' => $errors,
    ];
}

function dent_term7_normalize_person_name(string $name): string
{
    $name = strtr($name, ['ي' => 'ی', 'ى' => 'ی', 'ك' => 'ک', "\xE2\x80\x8C" => ' ']);
    $name = preg_replace('/[^\p{L}\p{N}\s]+/u', ' ', $name) ?? $name;
    return trim(preg_replace('/\s+/u', ' ', $name) ?? $name);
}

function dent_term7_import_name_aliases(): array
{
    // Owner-confirmed aliases from the canonical Term 7 roster import.
    // These are import-only identity hints; they never grant authentication.
    $pairs = [
        'مهدیه دهقان' => 'مهدیه دهقانی نیری',
        'بردیا باطبی' => 'علی باطبی',
        'امیرمحمد قیصری' => 'امیر محمد قیصری',
        'نازنین ختایی' => 'نازنین ختائی',
        'آیلین هاشمی' => 'ایلین هاشمی',
        'هومن چاووشی فر' => 'هومن چاوشی فر',
        'محمدمهدی زارع' => 'محمد مهدی زارع گاریزی',
        'ثنا مهدوی' => 'ثنا مهدوی یوسفی',
        'امیرحسین شهیدی' => 'امیرحسین شهیدی زندی',
        'سید مهدی آقایی' => 'سید مهدی آقائی زارچ',
        'سجاد اشرف' => 'سجاد اشرف گنجوئی',
        'حسام قربانی' => 'حسام قربانی پاشاکلایی',
        'مبینا روحانی' => 'فاطمه روحانی',
        'مائده بابایی آذر' => 'مائده بابائی آذر',
        'محدثه هدایتی' => 'محدثه هدایتی نسب',
        'امیرحسین درواری' => 'سیدامیرحسین درواری',
        'اسما زارعی پور' => 'سیده اسما زارعی پور',
        'فاطمه موسی زاده' => 'فاطمه سادات موسی زاده',
    ];
    $aliases = [];
    foreach ($pairs as $input => $canonical) {
        $aliases[dent_term7_normalize_person_name($input)] = dent_term7_normalize_person_name($canonical);
    }
    return $aliases;
}

function dent_term7_import_person_name_key(string $name): array
{
    $normalized = dent_term7_normalize_person_name($name);
    $aliases = dent_term7_import_name_aliases();
    if ($normalized !== '' && isset($aliases[$normalized])) {
        return ['key' => $aliases[$normalized], 'matchedBy' => 'explicitAlias'];
    }
    return ['key' => $normalized, 'matchedBy' => 'normalizedName'];
}

function dent_term7_import_oral_health_rotation(array $rows, string $rotation, bool $commit): array
{
    $rotation = strtoupper(trim($rotation));
    if (!in_array($rotation, ['A', 'B'], true)) {
        dent_error('روتیشن سلامت دهان نامعتبر است.', 422);
    }
    $field = $rotation === 'A' ? 'oralHealthRotationAWeekday' : 'oralHealthRotationBWeekday';
    $validGroups = $rotation === 'A' ? range(1, 5) : range(6, 10);
    $userStore = dent_load_user_store();
    $nameIndex = [];
    foreach (is_array($userStore['users'] ?? null) ? $userStore['users'] : [] as $studentNumber => $user) {
        if (!is_array($user) || dent_user_cohort_key($user) !== DENT_TERM7_COHORT) continue;
        $normalizedName = dent_term7_normalize_person_name((string) ($user['name'] ?? ''));
        if ($normalizedName !== '') $nameIndex[$normalizedName][] = (string) $studentNumber;
    }
    $state = dent_term7_state_read();
    $report = [
        'rotation' => $rotation,
        'matched' => [], 'unmatched' => [], 'ambiguous' => [], 'duplicates' => [], 'invalid' => [], 'committed' => false,
    ];
    $pending = [];
    foreach ($rows as $index => $row) {
        if (!is_array($row)) {
            $report['invalid'][] = ['row' => $index + 1, 'reason' => 'ROW_NOT_OBJECT'];
            continue;
        }
        $studentNumber = dent_normalize_student_number((string) ($row['studentNumber'] ?? ''));
        $rawName = (string) ($row['name'] ?? '');
        $nameMatch = dent_term7_import_person_name_key($rawName);
        $name = dent_term7_normalize_person_name($rawName);
        $weekday = (int) ($row['weekday'] ?? ($row[$field] ?? 0));
        if (!in_array($weekday, [1, 3, 6], true)) {
            $report['invalid'][] = ['row' => $index + 1, 'name' => $name, 'reason' => 'ORAL_HEALTH_WEEKDAY'];
            continue;
        }
        $matchedBy = 'studentNumber';
        if ($studentNumber === '' || !isset($userStore['users'][$studentNumber])) {
            $candidates = $nameMatch['key'] !== '' ? ($nameIndex[$nameMatch['key']] ?? []) : [];
            if (count($candidates) > 1) {
                $report['ambiguous'][] = ['row' => $index + 1, 'name' => $name, 'candidates' => $candidates];
                continue;
            }
            if (count($candidates) === 0) {
                $report['unmatched'][] = ['row' => $index + 1, 'name' => $name, 'studentNumber' => $studentNumber];
                continue;
            }
            $studentNumber = $candidates[0];
            $matchedBy = (string) $nameMatch['matchedBy'];
        }
        $user = $userStore['users'][$studentNumber] ?? null;
        if (!is_array($user) || dent_user_cohort_key($user) !== DENT_TERM7_COHORT) {
            $report['unmatched'][] = ['row' => $index + 1, 'name' => $name, 'studentNumber' => $studentNumber, 'reason' => 'WRONG_COHORT'];
            continue;
        }
        $current = dent_term7_assignment_for_student($studentNumber, $state);
        if (!is_int($current['group10'] ?? null) || !in_array((int) $current['group10'], $validGroups, true)) {
            $report['invalid'][] = ['row' => $index + 1, 'name' => (string) ($user['name'] ?? ''), 'reason' => 'ROTATION_' . $rotation . '_GROUP_REQUIRED'];
            continue;
        }
        if (isset($pending[$studentNumber])) {
            $report['duplicates'][] = ['row' => $index + 1, 'studentNumber' => $studentNumber];
            continue;
        }
        $pending[$studentNumber] = $weekday;
        $report['matched'][] = [
            'studentNumber' => $studentNumber,
            'name' => (string) ($user['name'] ?? ''),
            'weekday' => $weekday,
            'weekdayLabel' => dent_term7_weekday_label($weekday),
            'matchedBy' => $matchedBy,
        ];
    }
    if ($commit && $report['unmatched'] === [] && $report['ambiguous'] === [] && $report['duplicates'] === [] && $report['invalid'] === []) {
        dent_term7_state_with_lock(static function (array &$lockedState) use ($pending, $field): array {
            foreach ($pending as $studentNumber => $weekday) {
                $current = dent_term7_assignment_for_student((string) $studentNumber, $lockedState);
                $current[$field] = (int) $weekday;
                $current['updatedAt'] = dent_iso_now();
                $lockedState['assignments'][$studentNumber] = $current;
            }
            return [];
        });
        $report['committed'] = true;
    }
    return $report;
}

function dent_term7_import_oral_health_rotation_a(array $rows, bool $commit): array
{
    return dent_term7_import_oral_health_rotation($rows, 'A', $commit);
}

function dent_term7_import_oral_health_rotation_b(array $rows, bool $commit): array
{
    return dent_term7_import_oral_health_rotation($rows, 'B', $commit);
}

function dent_term7_import_assignments(array $rows, string $field, bool $commit): array
{
    if (!in_array($field, ['group10', 'group8'], true)) {
        dent_error('نوع گروه نامعتبر است.', 422);
    }
    $minimum = $field === 'group10' ? 1 : 11;
    $maximum = $field === 'group10' ? 10 : 18;
    $userStore = dent_load_user_store();
    $nameIndex = [];
    foreach (is_array($userStore['users'] ?? null) ? $userStore['users'] : [] as $studentNumber => $user) {
        if (!is_array($user) || dent_user_cohort_key($user) !== DENT_TERM7_COHORT) {
            continue;
        }
        $normalizedName = dent_term7_normalize_person_name((string) ($user['name'] ?? ''));
        if ($normalizedName !== '') {
            $nameIndex[$normalizedName][] = (string) $studentNumber;
        }
    }
    $report = [
        'matched' => [],
        'unmatched' => [],
        'ambiguous' => [],
        'duplicates' => [],
        'invalid' => [],
        'missingGroup10' => [],
        'missingGroup8' => [],
    ];
    $pending = [];
    foreach ($rows as $index => $row) {
        if (!is_array($row)) {
            $report['invalid'][] = ['row' => $index + 1, 'reason' => 'ROW_NOT_OBJECT'];
            continue;
        }
        $studentNumber = dent_normalize_student_number((string) ($row['studentNumber'] ?? ''));
        $rawName = (string) ($row['name'] ?? '');
        $name = dent_term7_normalize_person_name($rawName);
        $nameMatch = dent_term7_import_person_name_key($rawName);
        $group = (int) ($row['group'] ?? ($row[$field] ?? 0));
        if ($group < $minimum || $group > $maximum) {
            $report['invalid'][] = ['row' => $index + 1, 'name' => $name, 'reason' => 'GROUP_RANGE'];
            continue;
        }
        $matchedBy = 'studentNumber';
        if ($studentNumber === '' || !isset($userStore['users'][$studentNumber])) {
            $candidates = $nameMatch['key'] !== '' ? ($nameIndex[$nameMatch['key']] ?? []) : [];
            if (count($candidates) > 1) {
                $report['ambiguous'][] = ['row' => $index + 1, 'name' => $name, 'candidates' => $candidates];
                continue;
            }
            if (count($candidates) === 0) {
                $report['unmatched'][] = ['row' => $index + 1, 'name' => $name, 'studentNumber' => $studentNumber];
                continue;
            }
            $studentNumber = $candidates[0];
            $matchedBy = (string) $nameMatch['matchedBy'];
        }
        $user = $userStore['users'][$studentNumber] ?? null;
        if (!is_array($user) || dent_user_cohort_key($user) !== DENT_TERM7_COHORT) {
            $report['unmatched'][] = ['row' => $index + 1, 'name' => $name, 'studentNumber' => $studentNumber, 'reason' => 'WRONG_COHORT'];
            continue;
        }
        if (isset($pending[$studentNumber])) {
            $report['duplicates'][] = ['row' => $index + 1, 'studentNumber' => $studentNumber];
            continue;
        }
        $pending[$studentNumber] = $group;
        $report['matched'][] = ['studentNumber' => $studentNumber, 'name' => (string) ($user['name'] ?? ''), 'group' => $group, 'matchedBy' => $matchedBy];
    }
    $currentState = dent_term7_state_read();
    foreach ($userStore['users'] ?? [] as $studentNumber => $user) {
        if (!is_array($user) || dent_user_cohort_key($user) !== DENT_TERM7_COHORT) {
            continue;
        }
        $prospective = dent_term7_assignment_for_student((string) $studentNumber, $currentState);
        if (isset($pending[$studentNumber])) {
            $prospective[$field] = $pending[$studentNumber];
        }
        $missing = ['studentNumber' => (string) $studentNumber, 'name' => (string) ($user['name'] ?? '')];
        if (!is_int($prospective['group10'] ?? null)) {
            $report['missingGroup10'][] = $missing;
        }
        if (!is_int($prospective['group8'] ?? null)) {
            $report['missingGroup8'][] = $missing;
        }
    }
    $report['committed'] = false;
    $targetMissingKey = $field === 'group10' ? 'missingGroup10' : 'missingGroup8';
    if ($commit
        && $report['unmatched'] === []
        && $report['ambiguous'] === []
        && $report['duplicates'] === []
        && $report['invalid'] === []
        && $report[$targetMissingKey] === []) {
        dent_term7_state_with_lock(static function (array &$state) use ($pending, $field): array {
            foreach ($pending as $studentNumber => $group) {
                $current = dent_term7_assignment_for_student((string) $studentNumber, $state);
                $current[$field] = (int) $group;
                $current['updatedAt'] = dent_iso_now();
                $state['assignments'][$studentNumber] = $current;
            }
            return [];
        });
        $report['committed'] = true;
    }
    return $report;
}

<?php
declare(strict_types=1);

/** Owner-confirmed final examination timetable, first semester 1405–1406.
 * Dates are Gregorian machine keys; Jalali labels are derived, never duplicated.
 * Add later official exams here with stable identifiers and actual start times.
 */
function dent_term7_final_exams(): array
{
    $schedule = [
        ['endo-theory-1', '2026-12-15', '14:30', 'اندو نظری ۱'],
        ['oral-health-theory-2', '2027-01-05', '07:15', 'سلامت دهان نظری ۲'],
        ['ent', '2026-12-28', '07:15', 'گوش و حلق و بینی'],
        ['perio-theory-1', '2027-01-02', '14:30', 'پریو نظری ۱'],
        ['ortho-theory-1', '2027-01-11', '13:00', 'ارتو نظری ۱'],
        ['surgery-practical-2', '2027-01-13', '11:15', 'جراحی عملی ۲ – پایان بخش', 'آزمون عملی'],
        ['oral-disease-practical-1-exit', '2027-01-17', '08:00', 'بیماری‌های دهان عملی ۱ – پایان بخش', 'آزمون عملی', 'اعلام نشده'],
        ['research-methods-2', '2027-01-20', '10:00', 'روش تحقیق ۲'],
        ['diagnostic-3', '2027-01-25', '08:30', 'تشخیصی ۳'],
        ['partial-theory', '2027-01-30', '12:00', 'مبانی پروتز پارسیل نظری'],
    ];
    return dent_term7_exam_rows($schedule, 'پایان‌ترم نظری');
}

function dent_term7_midterm_exams(): array
{
    return dent_term7_exam_rows([
        ['midterm-partial-theory', '2026-11-11', '07:00', 'مبانی پارسیل نظری'],
        ['midterm-diagnostic-3', '2026-11-22', '07:00', 'دندانپزشکی تشخیصی ۳'],
        // Owner-confirmed correction, supersedes the 07:00 time in the faculty PDF.
        ['midterm-ortho-theory-1', '2026-11-29', '11:20', 'ارتودنسی نظری ۱'],
    ], 'میان‌ترم نظری');
}

function dent_term7_exam_rows(array $schedule, string $typeLabel): array
{
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $rows = [];
    foreach ($schedule as $entry) {
        [$id, $date, $time, $title] = $entry;
        // A confirmed date may precede confirmation of the actual exam time.
        $start = new DateTimeImmutable($date . ' ' . ($time !== '' ? $time : '00:00'), $timezone);
        $rows[] = [
            'id' => $id, 'title' => $title,
            'localDate' => $date, 'startsAt' => $time !== '' ? $start->format(DATE_ATOM) : '',
            'jalaliDate' => dent_term7_jalali_key($start),
            'weekdayLabel' => dent_term7_weekday_label((int) $start->format('N')),
            'start' => $time, 'location' => $entry[5] ?? 'آمفی‌تئاتر ۴۰۰ نفره',
            'typeLabel' => $entry[4] ?? $typeLabel,
        ];
    }
    usort($rows, static fn(array $a, array $b): int => strcmp($a['localDate'], $b['localDate']) ?: strcmp($a['start'] ?: '99:99', $b['start'] ?: '99:99'));
    return $rows;
}

function dent_term7_all_official_exams(): array
{
    $rows = array_merge(dent_term7_final_exams(), dent_term7_midterm_exams());
    usort($rows, static fn(array $a, array $b): int => strcmp($a['localDate'], $b['localDate']) ?: strcmp($a['start'] ?: '99:99', $b['start'] ?: '99:99'));
    return $rows;
}

function dent_term7_final_exam_payload(): array
{
    $rows = dent_term7_final_exams();
    $midterms = dent_term7_midterm_exams();
    return [
        'semesterLabel' => 'نیمسال اول ۱۴۰۵–۱۴۰۶',
        'revision' => substr(hash('sha256', json_encode($rows, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR)), 0, 24),
        'rows' => $rows,
        'midtermRows' => $midterms,
        'midtermRevision' => substr(hash('sha256', json_encode($midterms, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR)), 0, 24),
    ];
}

/** Inclusive calendar horizon from the selected local day through day + 10. */
function dent_term7_upcoming_final_exams(DateTimeImmutable $date): array
{
    $day = $date->setTimezone(new DateTimeZone(DENT_TERM7_TIMEZONE))->setTime(0, 0);
    $from = $day->format('Y-m-d');
    $through = $day->modify('+10 days')->format('Y-m-d');
    return array_values(array_filter(dent_term7_all_official_exams(), static fn(array $row): bool =>
        $row['localDate'] >= $from && $row['localDate'] <= $through
    ));
}

function dent_term7_final_exam_due(DateTimeImmutable $now): array
{
    $due = [];
    foreach (dent_term7_all_official_exams() as $row) {
        if ($row['startsAt'] === '') continue; // No timed reminder until confirmed.
        $start = new DateTimeImmutable($row['startsAt']);
        $remaining = $start->getTimestamp() - $now->getTimestamp();
        foreach ([168 => 'یک هفته قبل', 24 => '۲۴ ساعت قبل', 12 => '۱۲ ساعت قبل'] as $hours => $label) {
            $seconds = $hours * 3600;
            // One-hour recovery window; never emit stale reminders after it.
            if ($remaining <= $seconds && $remaining > $seconds - 3600) {
                $key = ($row['typeLabel'] === 'میان‌ترم نظری' ? 'term7-midterm:' : 'term7-final:') . $row['id'] . ':' . $row['localDate'] . ':' . $row['start'] . ':' . $hours;
                $due[] = ['key' => $key, 'label' => $label, 'row' => $row];
            }
        }
    }
    return $due;
}

function dent_term7_final_exam_body(array $rows): string
{
    $lines = [];
    foreach ($rows as $row) {
        $lines[] = $row['title'] . ' (' . $row['typeLabel'] . ') | ' . $row['weekdayLabel'] . ' '
            . dent_to_fa_digits($row['jalaliDate']) . ' | ساعت '
            . ($row['start'] !== '' ? dent_to_fa_digits($row['start']) : 'اعلام نشده') . ' | ' . $row['location'];
    }
    return implode("\n", $lines);
}

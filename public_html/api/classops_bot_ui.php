<?php
declare(strict_types=1);

require_once __DIR__ . '/classops_bot_service.php';
require_once __DIR__ . '/academic_term7_bot_service.php';
require_once __DIR__ . '/classops_term7_syllabus.php';

function classops_bot_ui_action(string $action): bool
{
    return in_array($action, ['classopsTimelineV3', 'classopsNotificationStatusV3', 'classopsAckStatusV2'], true);
}

function classops_bot_ui_local_start(array $request): DateTimeImmutable
{
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $today = (new DateTimeImmutable('now', $timezone))->setTime(0, 0, 0);
    $rawDate = trim((string) ($request['startDate'] ?? ''));
    if ($rawDate !== '') {
        if (preg_match('/^\d{4}-\d{2}-\d{2}$/D', $rawDate) !== 1) {
            classops_domain_error('CLASSOPS_V3_DATE_INVALID', 'Timeline date is invalid.', 422);
        }
        $candidate = new DateTimeImmutable($rawDate . ' 00:00:00', $timezone);
        $delta = (int) floor(($candidate->getTimestamp() - $today->getTimestamp()) / 86400);
        if ($delta < -31 || $delta > 120) {
            classops_domain_error('CLASSOPS_V3_DATE_RANGE', 'Timeline date is outside the supported window.', 422);
        }
        return $candidate;
    }
    $offset = max(-14, min(60, (int) ($request['startOffsetDays'] ?? 0)));
    return $today->modify(($offset >= 0 ? '+' : '') . $offset . ' days');
}

function classops_bot_ui_visible_items(array $user): array
{
    $cohort = dent_user_cohort_key($user);
    $owner = classops_stage2_is_owner($user);
    $student = $owner ? '' : classops_stage2_student_number($user);
    $store = classops_read_store();
    $out = [];
    foreach (($store['items'] ?? []) as $item) {
        if (!is_array($item) || ($item['cohortKey'] ?? '') !== $cohort || ($item['status'] ?? '') === 'archived') continue;
        if ($owner) {
            $out[] = $item;
            continue;
        }
        if (classops_stage2_item_audience_for_student($item, $student) === null) continue;
        $out[] = classops_stage2_student_item_projection($item, $user);
    }
    return $out;
}

function classops_bot_ui_effective_timestamp(array $item): ?int
{
    $timing = is_array($item['timing'] ?? null) ? $item['timing'] : [];
    foreach (['startsAt', 'dueAt', 'endsAt'] as $field) {
        $raw = trim((string) ($timing[$field] ?? ''));
        if ($raw === '') continue;
        $timestamp = strtotime($raw);
        if ($timestamp !== false) return $timestamp;
    }
    return null;
}

function classops_bot_ui_classops_record(array $item, DateTimeZone $timezone): ?array
{
    $timestamp = classops_bot_ui_effective_timestamp($item);
    if ($timestamp === null) return null;
    $local = (new DateTimeImmutable('@' . $timestamp))->setTimezone($timezone);
    $timing = is_array($item['timing'] ?? null) ? $item['timing'] : [];
    $status = (string) ($item['status'] ?? '');
    $type = (string) ($item['type'] ?? '');
    $task = is_array($item['task'] ?? null) ? $item['task'] : [];
    $taskState = (string) ($task['state'] ?? '');
    $overdue = in_array($type, ['task', 'deadline', 'requirement'], true)
        && $timestamp < time()
        && !in_array($status, ['completed', 'cancelled', 'canceled', 'archived'], true)
        && !in_array($taskState, ['completed', 'waived'], true);
    $course = is_array($item['course'] ?? null) ? (string) ($item['course']['title'] ?? '') : '';
    return [
        'source' => 'classops', 'ref' => (string) ($item['id'] ?? ''),
        'type' => (string) ($item['type'] ?? ''), 'status' => $status,
        'title' => (string) ($item['title'] ?? ''), 'description' => (string) ($item['description'] ?? ''),
        'courseTitle' => $course, 'location' => (string) ($item['location'] ?? ''),
        'importance' => (string) ($item['importance'] ?? 'normal'), 'localDate' => $local->format('Y-m-d'),
        'startsAt' => (string) ($timing['startsAt'] ?? ''), 'endsAt' => (string) ($timing['endsAt'] ?? ''),
        'dueAt' => (string) ($timing['dueAt'] ?? ''), 'timeLabel' => '',
        'sortAt' => gmdate('c', $timestamp), 'overdue' => $overdue,
    ];
}
function classops_bot_ui_term7_record(
    array $event,
    DateTimeImmutable $date,
    string $kind,
    string $period,
    string $rotation,
    array $assignment
): array {
    $slug = (string) ($event['slug'] ?? 'schedule');
    $start = trim((string) ($event['start'] ?? ''));
    $end = trim((string) ($event['end'] ?? ''));
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $sessionMode = (string) ($event['sessionMode'] ?? '');
    $startsAt = $start !== '' ? new DateTimeImmutable($date->format('Y-m-d') . ' ' . $start, $timezone) : null;
    $endsAt = $end !== '' ? new DateTimeImmutable($date->format('Y-m-d') . ' ' . $end, $timezone) : null;
    $selector = (string) ($event['selector'] ?? '');
    $group = $selector === 'group10' ? ($assignment['group10'] ?? null) : ($selector === 'group8' ? ($assignment['group8'] ?? null) : ($selector === 'restorativePmSubgroup' ? ($assignment['restorativePmSubgroup'] ?? null) : null));
    $sessionNumber = isset($event['sessionNumber']) && (int) $event['sessionNumber'] > 0 ? (int) $event['sessionNumber'] : null;
    $sessionKey = trim((string) ($event['sessionKey'] ?? ''));
    if ($sessionKey === '') $sessionKey = $sessionNumber !== null ? (string) $sessionNumber : '';
    $refIdentity = $slug . '|' . $period . '|' . $sessionKey;
    $ref = 't7_' . $date->format('Ymd') . '_' . substr(hash('sha256', $refIdentity), 0, 10);
    $periodRange = dent_term7_practical_time_range($period);
    $sortHour = $startsAt?->format('H:i') ?? (($periodRange[0] ?? '') !== '' ? $periodRange[0] : '00:00');
    $fallbackTimeLabel = (($periodRange[0] ?? '') !== '' && ($periodRange[1] ?? '') !== '')
        ? $periodRange[0] . '–' . $periodRange[1]
        : (in_array($sessionMode, ['virtual', 'offline'], true) ? ((string) ($event['sessionModeLabel'] ?? '') ?: 'مجازی') : '');
    $sortAt = new DateTimeImmutable($date->format('Y-m-d') . ' ' . $sortHour, $timezone);
    return [
        'source' => 'term7', 'ref' => $ref, 'type' => $kind, 'status' => 'active',
        'title' => (string) ($event['title'] ?? ''), 'description' => '',
        'courseTitle' => (string) ($event['courseTitle'] ?? ''),
        'location' => (string) ($event['location'] ?? ''), 'importance' => 'normal',
        'localDate' => $date->format('Y-m-d'), 'startsAt' => $startsAt?->format('c') ?? '',
        'endsAt' => $endsAt?->format('c') ?? '', 'dueAt' => '',
        'timeLabel' => $startsAt !== null ? '' : $fallbackTimeLabel,
        'sortAt' => $sortAt->setTimezone(new DateTimeZone('UTC'))->format('c'), 'overdue' => false,
        'rotation' => $rotation, 'rotationLabel' => dent_term7_bot_service_rotation_label($rotation),
        'sessionKey' => $sessionKey,
        'sessionNumber' => $sessionNumber,
        'sessionNumbers' => is_array($event['sessionNumbers'] ?? null) ? $event['sessionNumbers'] : [],
        'sessionLabel' => (string) ($event['sessionLabel'] ?? ''),
        'sessionTitle' => (string) ($event['sessionTitle'] ?? ''),
        'sessionDetails' => (string) ($event['sessionDetails'] ?? ''),
        'instructor' => (string) ($event['instructor'] ?? ''),
        'resident' => (string) ($event['resident'] ?? ''),
        'sessionMode' => $sessionMode,
        'sessionModeLabel' => (string) ($event['sessionModeLabel'] ?? ''),
        'references' => is_array($event['references'] ?? null) ? $event['references'] : [],
        'segments' => is_array($event['segments'] ?? null) ? $event['segments'] : [],
        'sourceFile' => (string) ($event['sourceFile'] ?? ''),
        'sourcePage' => max(0, (int) ($event['sourcePage'] ?? 0)),
        'sourceDate' => (string) ($event['sourceDate'] ?? ''),
        'assessmentPart' => (string) ($event['assessmentPart'] ?? ''),
        'quizTitle' => (string) ($event['quizTitle'] ?? ''),
        'quizInstructor' => (string) ($event['quizInstructor'] ?? ''),
        'quizSourceLabel' => (string) ($event['quizSourceLabel'] ?? ''),
        'applicability' => [
            'selector' => $selector,
            'group' => is_int($group) ? $group : null,
            'groupLabel' => $selector === 'group10' ? 'گروه صبح' : ($selector === 'group8' ? 'گروه عصر' : ($selector === 'restorativePmSubgroup' ? 'گروه ترمیمی عصر' : '')),
        ],
    ];
}

/** Same event, independent assessment row. Preserve exact audience and time. */
function classops_bot_ui_term7_add_assessment(array &$records, array $record): void
{
    $quiz = trim((string) ($record['quizTitle'] ?? ''));
    if ($quiz === '') return;
    $assessment = $record;
    $assessment['type'] = 'exam';
    $assessment['importance'] = 'high';
    $assessment['title'] = $quiz . ' — ' . (string) ($record['courseTitle'] ?? '');
    $assessment['instructor'] = trim((string) ($record['quizInstructor'] ?? $record['instructor'] ?? ''));
    $sourceLabel = trim((string) ($record['quizSourceLabel'] ?? ''));
    if ($sourceLabel !== '') $assessment['description'] = '📖 ' . $sourceLabel;
    $assessment['ref'] = 't7q_' . substr(hash('sha256', (string) ($record['ref'] ?? '') . '|quiz'), 0, 20);
    $assessment['quizTitle'] = '';
    $records[] = $assessment;
}

function classops_bot_ui_term7_records(array $user, DateTimeImmutable $date, ?array $term7State = null): array
{
    if (dent_user_cohort_key($user) !== DENT_TERM7_COHORT) return [];
    $student = dent_normalize_student_number((string) ($user['studentNumber'] ?? ''));
    if ($student === '') return [];
    $state = $term7State ?? dent_term7_state_read();
    if (classops_stage2_is_owner($user) && !isset($state['assignments'][$student])) return [];
    $assignment = dent_term7_assignment_for_student($student, $state);
    $resolved = dent_term7_resolve_date($date, $assignment);
    $rotation = (string) ($resolved['rotation'] ?? '');
    $presentationState = dent_term7_oral_disease_presentation_state_read();
    $personalPresentation = dent_term7_oral_disease_public_presentation_on_date(
        $student,
        (string) ($resolved['date'] ?? ''),
        $presentationState
    );
    $out = [];
    $groups = dent_term7_enriched_event_groups($resolved);
    $theory = $groups['theory'];
    $morning = $groups['practicalMorning'];
    $afternoon = $groups['practicalAfternoon'];
    foreach ($theory as $event) {
        if (!is_array($event)) continue;
        $record = classops_bot_ui_term7_record($event, $date, 'theory', 'theory', $rotation, $assignment);
        $out[] = $record;
        classops_bot_ui_term7_add_assessment($out, $record);
    }
    foreach ($morning as $event) {
        if (!is_array($event)) continue;
        $record = classops_bot_ui_term7_record($event, $date, 'practical', 'morning', $rotation, $assignment);
        if ((string) ($event['slug'] ?? '') === 'oral-disease-practical-1' && is_array($personalPresentation)) {
            $record['presentation'] = [
                'label' => 'شما ارائه دارید',
                'topic' => (string) ($personalPresentation['topic'] ?? ''),
                'partners' => is_array($personalPresentation['partners'] ?? null) ? $personalPresentation['partners'] : [],
                'partnerLabel' => (string) ($personalPresentation['partnerLabel'] ?? 'انفرادی'),
            ];
        }
        $out[] = $record;
        classops_bot_ui_term7_add_assessment($out, $record);
    }
    foreach ($afternoon as $event) {
        if (!is_array($event)) continue;
        $record = classops_bot_ui_term7_record($event, $date, 'practical', 'afternoon', $rotation, $assignment);
        if ((string) ($event['slug'] ?? '') === 'oral-disease-practical-1' && is_array($personalPresentation)) {
            $record['presentation'] = [
                'label' => 'شما ارائه دارید',
                'topic' => (string) ($personalPresentation['topic'] ?? ''),
                'partners' => is_array($personalPresentation['partners'] ?? null) ? $personalPresentation['partners'] : [],
                'partnerLabel' => (string) ($personalPresentation['partnerLabel'] ?? 'انفرادی'),
            ];
        }
        $out[] = $record;
        classops_bot_ui_term7_add_assessment($out, $record);
    }
    return $out;
}
/** Shared official exam projection; independent of practical assignment. */
function classops_bot_ui_final_exam_day(array $user, DateTimeImmutable $date): array
{
    if (!dent_term7_user_is_eligible($user)) return ['upcomingFinalExams' => [], 'items' => []];
    $upcoming = dent_term7_upcoming_final_exams($date);
    $items = [];
    foreach ($upcoming as $exam) {
        if ($exam['localDate'] !== $date->format('Y-m-d')) continue;
        $items[] = [
            'source' => $exam['typeLabel'] === 'میان‌ترم نظری' ? 'term7-midterm-exam' : 'term7-final-exam', 'ref' => 't7f_' . $exam['id'],
            'type' => 'exam', 'status' => 'active', 'importance' => 'high',
            'title' => $exam['title'] . ' · ' . $exam['typeLabel'], 'description' => $exam['typeLabel'],
            'localDate' => $exam['localDate'], 'startsAt' => $exam['startsAt'],
            'sortAt' => $exam['startsAt'], 'location' => $exam['location'],
            'timeLabel' => $exam['start'] === '' ? 'اعلام نشده' : '',
            'endsAt' => '', 'dueAt' => '', 'overdue' => false,
        ];
    }
    return ['upcomingFinalExams' => $upcoming, 'items' => $items];
}

function classops_bot_ui_timeline(array $request, array $user): array
{
    $timezone = new DateTimeZone(DENT_TERM7_TIMEZONE);
    $start = classops_bot_ui_local_start($request);
    $days = max(1, min(31, (int) ($request['days'] ?? 1)));
    $buckets = [];
    for ($index = 0; $index < $days; $index++) {
        $date = $start->modify('+' . $index . ' days');
        $buckets[$date->format('Y-m-d')] = [
            'localDate' => $date->format('Y-m-d'),
            'jalaliDate' => dent_term7_jalali_key($date),
            'weekdayLabel' => dent_term7_weekday_label((int) $date->format('N')),
            'practicalClosureReason' => dent_user_cohort_key($user) === DENT_TERM7_COHORT
                ? dent_term7_practical_closure_reason(dent_term7_jalali_key($date)) : '',
            'items' => [],
        ];
    }
    foreach (classops_bot_ui_visible_items($user) as $item) {
        $record = classops_bot_ui_classops_record($item, $timezone);
        if ($record === null || !isset($buckets[$record['localDate']])) continue;
        $buckets[$record['localDate']]['items'][] = $record;
    }
    foreach ($buckets as $dateKey => &$bucket) {
        $date = new DateTimeImmutable($dateKey . ' 00:00:00', $timezone);
        $bucket['items'] = array_merge($bucket['items'], classops_bot_ui_term7_records($user, $date));
        $finalDay = classops_bot_ui_final_exam_day($user, $date);
        if ($finalDay['upcomingFinalExams'] !== []) {
            $bucket['upcomingFinalExams'] = $finalDay['upcomingFinalExams'];
            $bucket['items'] = array_merge($bucket['items'], $finalDay['items']);
        }
    }
    unset($bucket);
    foreach ($buckets as &$bucket) {
        usort($bucket['items'], static function (array $left, array $right): int {
            $a = strtotime((string) ($left['sortAt'] ?? '')) ?: PHP_INT_MAX;
            $b = strtotime((string) ($right['sortAt'] ?? '')) ?: PHP_INT_MAX;
            if ($a !== $b) return $a <=> $b;
            $leftSession = (int) ($left['sessionNumber'] ?? 0);
            $rightSession = (int) ($right['sessionNumber'] ?? 0);
            if ($leftSession > 0 && $rightSession > 0 && $leftSession !== $rightSession) return $leftSession <=> $rightSession;
            return strcmp((string) ($left['title'] ?? ''), (string) ($right['title'] ?? ''));
        });
    }
    unset($bucket);
    return [
        'success' => true,
        'role' => classops_stage2_is_owner($user) ? 'owner' : 'student',
        'timezone' => DENT_TERM7_TIMEZONE,
        'startDate' => $start->format('Y-m-d'),
        'days' => array_values($buckets),
    ];
}

function classops_bot_ui_notification_status(array $request, array $owner): array
{
    $base = classops_bot_service_notification_status($request, $owner);
    $state = classops_stage2_read_state();
    $deliveries = [];
    foreach (($state['deliveryIntents'] ?? []) as $entry) {
        if (!is_array($entry) || !is_array($entry['intent'] ?? null)) continue;
        $intent = $entry['intent'];
        $message = is_array($entry['message'] ?? null) ? $entry['message'] : [];
        $deliveries[] = [
            'itemTitle' => (string) ($message['title'] ?? 'آیتم امور کلاس'),
            'scheduledAt' => (string) ($intent['occurrence']['scheduledAt'] ?? ''),
            'status' => (string) ($entry['status'] ?? 'unknown'),
            'destination' => (string) ($intent['resolvedDestinationAlias'] ?? $intent['requestedDestinationAlias'] ?? ''),
            'platform' => (string) ($intent['platform'] ?? ''),
            'attempts' => max(0, (int) ($entry['attempts'] ?? 0)),
            'updatedAt' => (string) ($entry['updatedAt'] ?? ''),
        ];
    }
    usort($deliveries, static fn(array $a, array $b): int => strcmp(
        (string) ($b['updatedAt'] ?? ''),
        (string) ($a['updatedAt'] ?? '')
    ));
    $base['deliveries'] = array_slice($deliveries, 0, 20);
    return $base;
}

function classops_bot_ui_ack_status(array $owner): array
{
    $listed = classops_list_items([
        'cohortKey' => dent_user_cohort_key($owner),
        'type' => 'critical_notice',
        'status' => '',
        'limit' => CLASSOPS_BOT_SERVICE_MAX_LIST,
        'cursor' => '',
    ]);

    $eligible = 0;
    $acked = 0;
    $pending = 0;
    $notices = [];
    foreach (($listed['items'] ?? []) as $item) {
        if (!is_array($item) || empty($item['requireAck']) || ($item['status'] ?? '') === 'archived') {
            continue;
        }
        $stats = classops_stage2_owner_ack_stats($owner, $item);
        $eligible += (int) ($stats['eligible'] ?? 0);
        $acked += (int) ($stats['acked'] ?? 0);
        $pending += (int) ($stats['pending'] ?? 0);
        $notices[] = [
            'title' => (string) ($item['title'] ?? 'اطلاعیه مهم'),
            'status' => (string) ($item['status'] ?? 'unknown'),
            'revision' => (int) ($item['revision'] ?? 0),
            'eligible' => (int) ($stats['eligible'] ?? 0),
            'acked' => (int) ($stats['acked'] ?? 0),
            'pending' => (int) ($stats['pending'] ?? 0),
        ];
    }

    return [
        'success' => true,
        'ack' => [
            'eligible' => $eligible,
            'acked' => $acked,
            'pending' => $pending,
            'noticeCount' => count($notices),
        ],
        'notices' => array_slice($notices, 0, 12),
    ];
}

function classops_bot_ui_dispatch(array $request): array
{
    $action = trim((string) ($request['action'] ?? ''));
    $user = classops_bot_service_linked_user($request);
    if ($action === 'classopsTimelineV3') {
        return classops_bot_ui_timeline($request, $user);
    }
    if ($action === 'classopsNotificationStatusV3') {
        if (!classops_stage2_is_owner($user)) {
            classops_domain_error('CLASSOPS_OWNER_REQUIRED', 'Owner status required.', 403);
        }
        return classops_bot_ui_notification_status($request, $user);
    }
    if ($action === 'classopsAckStatusV2') {
        if (!classops_stage2_is_owner($user)) {
            classops_domain_error('CLASSOPS_OWNER_REQUIRED', 'Owner status required.', 403);
        }
        return classops_bot_ui_ack_status($user);
    }
    classops_domain_error('CLASSOPS_BOT_UI_ACTION_UNKNOWN', 'ClassOps bot UI action is not recognized.', 404);
}

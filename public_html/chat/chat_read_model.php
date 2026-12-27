<?php
declare(strict_types=1);

// Read-side helpers for the messenger: polling never takes the write lock or rewrites the store,
// and each open thread can tell cheaply whether something inside it has changed.

/**
 * Store for requests that only read. Falls back to the locked, repairing load when the file still
 * needs a one-time repair, or when this viewer has no saved-messages conversation yet.
 */
function chat_load_store_for_read(string $viewerStudentNumber = ''): array
{
    if (($GLOBALS['chat_store_lock_acquired'] ?? false) !== true) {
        $rawStore = chat_read_store_file();
        if (is_array($rawStore)
            && (int) ($rawStore['schemaVersion'] ?? 0) >= CHAT_SCHEMA_VERSION
            && ($rawStore['maintenance']['nonClassCleanupDone'] ?? false) === true
            && ($viewerStudentNumber === ''
                || is_array($rawStore['conversations'][chat_saved_conversation_id($viewerStudentNumber)] ?? null))) {
            return chat_normalize_store($rawStore);
        }
    }

    $store = chat_load_store();
    if ($viewerStudentNumber !== '') {
        $changed = false;
        chat_ensure_saved_conversation($store, $viewerStudentNumber, $changed);
        if ($changed) {
            chat_save_store($store);
        }
    }
    chat_release_store_lock();
    return $store;
}

/** Fingerprint of everything a member sees inside messages $fromId..$toId (text, reactions, pins, poll votes, files). */
function chat_thread_window_version(array $store, array $messages, int $fromId, int $toId): string
{
    $hash = hash_init('sha256');
    foreach ($messages as $message) {
        $id = (int) ($message['id'] ?? 0);
        if ($id < $fromId || $id > $toId) {
            continue;
        }
        $parts = [
            $id,
            (string) ($message['text'] ?? ''),
            (int) ($message['editedAt'] ?? 0),
            (bool) ($message['pinned'] ?? false),
            $message['reactions'] ?? [],
        ];
        if (($message['kind'] ?? '') === 'poll') {
            $poll = chat_get_poll($store, (string) ($message['pollId'] ?? ''));
            $parts[] = $poll === null ? null : [$poll['votes'] ?? [], $poll['updatedAt'] ?? 0, chat_poll_status($poll)];
        }
        foreach ((array) ($message['attachmentIds'] ?? []) as $attachmentId) {
            $attachment = $store['attachments'][$attachmentId] ?? [];
            $parts[] = [(string) ($attachment['status'] ?? ''), (bool) ($attachment['previewExists'] ?? false)];
        }
        hash_update($hash, json_encode($parts, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES) ?: '');
    }

    return substr(hash_final($hash), 0, 20);
}

/**
 * The client reports the part of the thread it already shows (windowFrom..sinceId) with the last fingerprint.
 * When it no longer matches, the whole window is sent again so edits, deletions, reactions and votes arrive.
 *
 * @return array{messages:?array,page:array}
 */
function chat_thread_window_sync(array $store, array $allMessages, int $sinceId, int $beforeId, array $returned): array
{
    $from = max(0, (int) ($_GET['windowFrom'] ?? $_POST['windowFrom'] ?? 0));
    $clientVersion = dent_clean_text((string) ($_GET['windowVersion'] ?? $_POST['windowVersion'] ?? ''), 40);
    $to = max(0, (int) ($_GET['windowTo'] ?? $_POST['windowTo'] ?? $sinceId));
    $lastId = (int) ((chat_last_message($allMessages) ?? [])['id'] ?? 0);
    $firstReturnedId = (int) ($returned[0]['id'] ?? 0);

    if ($beforeId > 0) {
        // Older page: extend the known window only when the part already on screen is still current.
        $start = $firstReturnedId > 0 ? $firstReturnedId : $from;
        $current = $from > 0 && $clientVersion !== ''
            && hash_equals(chat_thread_window_version($store, $allMessages, $from, $to), $clientVersion);
        return ['messages' => null, 'page' => [
            'windowFrom' => $start,
            'windowVersion' => $current ? chat_thread_window_version($store, $allMessages, $start, $to) : '',
        ]];
    }

    if ($sinceId > 0 && $from > 0) {
        $refresh = $clientVersion === ''
            || !hash_equals(chat_thread_window_version($store, $allMessages, $from, $sinceId), $clientVersion);
        $window = null;
        if ($refresh) {
            $window = array_values(array_filter($allMessages, static fn(array $message): bool => (int) ($message['id'] ?? 0) >= $from));
        }
        return ['messages' => $window, 'page' => [
            'windowRefresh' => $refresh,
            'windowFrom' => $from,
            'windowVersion' => chat_thread_window_version($store, $allMessages, $from, $lastId),
        ]];
    }

    return ['messages' => null, 'page' => [
        'windowFrom' => $firstReturnedId,
        'windowVersion' => $firstReturnedId > 0 ? chat_thread_window_version($store, $allMessages, $firstReturnedId, $lastId) : '',
    ]];
}

/** Eight sends in ten seconds per conversation, counted from the stored messages; one forward of many messages is one send. */
function chat_apply_rate_limit(array $store, string $conversationId, string $studentNumber): void
{
    $messages = chat_get_messages($store, $conversationId);
    $threshold = time() - 10;
    $recent = 0;
    $forwardBatches = [];
    for ($index = count($messages) - 1; $index >= 0; $index--) {
        if ((int) ($messages[$index]['ts'] ?? 0) <= $threshold) {
            break;
        }
        if (dent_normalize_student_number((string) ($messages[$index]['senderStudentNumber'] ?? '')) !== $studentNumber) {
            continue;
        }
        if (empty($messages[$index]['forwardedFrom'])) {
            $recent++;
        } else {
            $forwardBatches[(int) $messages[$index]['ts']] = true;
        }
    }
    if ($recent + count($forwardBatches) >= 8) {
        dent_error('تعداد ارسال پیام بیش از حد مجاز است. چند لحظه بعد دوباره تلاش کن.', 429, ['retryAfterSeconds' => 10]);
    }
}

/** A poll posted in a private group and not addressed to a wider audience belongs to that group. */
function chat_poll_is_members_only(array $store, array $poll): bool
{
    if (chat_clean_poll_audience((string) ($poll['audience'] ?? CHAT_POLL_AUDIENCE_LINK)) !== CHAT_POLL_AUDIENCE_LINK) {
        return false;
    }
    $conversation = chat_get_conversation($store, (string) ($poll['conversationId'] ?? ''));
    return $conversation !== null && (string) ($conversation['type'] ?? '') === 'group'
        && chat_clean_group_visibility((string) ($conversation['settings']['visibility'] ?? '')) !== 'public';
}

/** Deleting the message of a poll ends the poll: it can no longer be reached, so it must not stay "active". */
function chat_close_polls_of_deleted_messages(array &$store, array $messages, array $user): void
{
    foreach ($messages as $message) {
        if (($message['kind'] ?? '') !== 'poll') {
            continue;
        }
        $poll = chat_get_poll($store, (string) ($message['pollId'] ?? ''));
        if ($poll === null || (int) ($poll['messageId'] ?? 0) !== (int) ($message['id'] ?? 0)) {
            continue;
        }
        if (chat_poll_status($poll) !== 'closed') {
            chat_close_poll($poll, $user);
        }
        $poll['messageId'] = null;
        chat_put_poll($store, $poll);
    }
}

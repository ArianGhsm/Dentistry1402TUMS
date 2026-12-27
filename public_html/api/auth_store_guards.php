<?php
declare(strict_types=1);

// Login throttling, session renewal/revocation and the auth metadata lock. Loaded from auth_store.php.

/**
 * PHP sends the session cookie only when it creates the session, so even daily users were signed out
 * 30 days after signing in. Re-send the same session id about once a day; the id itself never changes.
 */
function dent_auth_session_extend_cookie(): void
{
    $now = time();
    if (($now - (int) ($_SESSION['auth_cookie_sent_at'] ?? 0)) < 86400 || headers_sent() || !ini_get('session.use_cookies')) {
        return;
    }
    $params = session_get_cookie_params();
    $lifetime = (int) ($params['lifetime'] ?? 0);
    if ($lifetime <= 0) {
        return;
    }
    $_SESSION['auth_cookie_sent_at'] = $now;
    setcookie(session_name(), session_id(), [
        'expires' => $now + $lifetime,
        'path' => (string) ($params['path'] ?? '/'),
        'domain' => (string) ($params['domain'] ?? ''),
        'secure' => (bool) ($params['secure'] ?? false),
        'httponly' => (bool) ($params['httponly'] ?? true),
        'samesite' => (string) (($params['samesite'] ?? '') ?: 'Lax'),
    ]);
}

/** After a password change by reset or by an administrator, older sign-ins of that account must end. */
function dent_auth_session_revoke_all_for(string $studentNumber, string $reason, string $exceptId = ''): void
{
    $studentNumber = dent_normalize_student_number($studentNumber);
    if ($studentNumber === '') {
        return;
    }
    dent_auth_sessions_with_lock(static function (array &$store) use ($studentNumber, $reason, $exceptId): array {
        foreach ($store['sessions'] as $id => $record) {
            if (!is_array($record) || (string) ($record['userKey'] ?? '') !== $studentNumber
                || (string) ($record['status'] ?? '') !== 'active' || (string) $id === $exceptId) {
                continue;
            }
            $record['status'] = 'revoked';
            $record['revokedAt'] = dent_iso_now();
            $record['revokedReason'] = $reason;
            $store['sessions'][$id] = $record;
        }
        return [];
    });
}

function dent_login_throttle_limits(): array
{
    return ['window' => 900, 'accountAndNetwork' => 8, 'account' => 40, 'network' => 120];
}

/** @return array<string,int> throttle key => allowed failures inside the window */
function dent_login_throttle_keys(string $studentNumber): array
{
    $limits = dent_login_throttle_limits();
    $ip = trim((string) ($_SERVER['REMOTE_ADDR'] ?? ''));
    $key = static fn(string $scope, string $value): string => substr(hash_hmac('sha256', 'login-throttle|' . $scope . '|' . $value, dent_auth_secret_key()), 0, 40);
    return [
        $key('account-network', $studentNumber . '|' . $ip) => $limits['accountAndNetwork'],
        $key('account', $studentNumber) => $limits['account'],
        $key('network', $ip) => $limits['network'],
    ];
}

function dent_login_throttle_update(callable $callback): array
{
    $path = dent_storage_path('auth/login_throttle.json');
    dent_ensure_directory(dirname($path));
    $lock = @fopen($path . '.lock', 'c');
    if ($lock === false || !@flock($lock, LOCK_EX)) {
        return [];
    }
    try {
        $raw = is_file($path) ? json_decode((string) @file_get_contents($path), true) : null;
        $failures = is_array($raw['failures'] ?? null) ? $raw['failures'] : [];
        $before = $failures;
        $oldest = time() - dent_login_throttle_limits()['window'];
        foreach ($failures as $key => $times) {
            $times = array_values(array_filter(is_array($times) ? $times : [], static fn($at): bool => (int) $at > $oldest));
            if ($times === []) {
                unset($failures[$key]);
            } else {
                $failures[$key] = $times;
            }
        }
        $result = $callback($failures);
        if ($failures !== $before) {
            $temp = $path . '.tmp.' . bin2hex(random_bytes(6));
            if (@file_put_contents($temp, json_encode(['schemaVersion' => 1, 'failures' => $failures])) !== false) {
                @rename($temp, $path);
            }
        }
        return is_array($result) ? $result : [];
    } finally {
        @flock($lock, LOCK_UN);
        @fclose($lock);
    }
}

/** Seconds until another password attempt is allowed, or 0. */
function dent_login_throttle_wait_seconds(string $studentNumber): int
{
    $keys = dent_login_throttle_keys($studentNumber);
    $result = dent_login_throttle_update(static function (array &$failures) use ($keys): array {
        $wait = 0;
        foreach ($keys as $key => $limit) {
            $times = $failures[$key] ?? [];
            if (count($times) >= $limit) {
                $wait = max($wait, (int) $times[count($times) - $limit] + dent_login_throttle_limits()['window'] - time());
            }
        }
        return ['wait' => $wait];
    });
    return max(0, (int) ($result['wait'] ?? 0));
}

function dent_login_throttle_record(string $studentNumber, bool $success): void
{
    $keys = dent_login_throttle_keys($studentNumber);
    dent_login_throttle_update(static function (array &$failures) use ($keys, $success): array {
        $index = 0;
        foreach ($keys as $key => $limit) {
            if ($success) {
                // A correct password clears this person's own mistakes, not the network's.
                if ($index === 0) {
                    unset($failures[$key]);
                }
            } else {
                $failures[$key] = array_slice(array_merge($failures[$key] ?? [], [time()]), -$limit);
            }
            $index++;
        }
        return [];
    });
}

function &dent_auth_meta_update_lock_ref()
{
    static $lock = null;
    return $lock;
}

/** Serialize read-modify-write cycles on auth/meta.json; dent_save_auth_meta_store() releases the lock. */
function dent_auth_meta_begin_update(): void
{
    $lock = &dent_auth_meta_update_lock_ref();
    if (is_resource($lock)) {
        return;
    }
    $lockPath = dent_storage_path('auth/meta.update.lock');
    dent_ensure_directory(dirname($lockPath));
    $handle = @fopen($lockPath, 'c');
    if ($handle === false || !@flock($handle, LOCK_EX)) {
        throw new DentJsonPersistenceException('AUTH_META_LOCK_FAILED', 'Unable to lock authentication metadata');
    }
    $lock = $handle;
}

function dent_auth_meta_end_update(): void
{
    $lock = &dent_auth_meta_update_lock_ref();
    if (is_resource($lock)) {
        @flock($lock, LOCK_UN);
        @fclose($lock);
    }
    $lock = null;
}

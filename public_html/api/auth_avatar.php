<?php
declare(strict_types=1);

/**
 * A photo stored inside the account (a data URI of up to hundreds of KB) is
 * handed out by address. Inline it made every answer that carries the user,
 * such as the exam list, too large for slow or cut connections.
 */
function dent_avatar_display_url(array $user): string
{
    $stored = (string) (($user['profile']['avatarUrl'] ?? '') ?: '');
    $studentNumber = dent_normalize_student_number((string) ($user['studentNumber'] ?? ''));
    if ($studentNumber === '' || preg_match('/^data:image\//i', $stored) !== 1) {
        return $stored;
    }

    return '/api/auth_api.php?' . http_build_query([
        'action' => 'avatar',
        'user' => $studentNumber,
        'v' => substr(md5($stored), 0, 12),
    ]);
}

function dent_user_can_view_avatar(array $viewer, array $target): bool
{
    $viewerNumber = dent_normalize_student_number((string) ($viewer['studentNumber'] ?? ''));
    if ($viewerNumber !== '' && $viewerNumber === dent_normalize_student_number((string) ($target['studentNumber'] ?? ''))) {
        return true;
    }

    return dent_user_can_manage_target_user($viewer, $target);
}

/** @return array{mime: string, binary: string}|null */
function dent_avatar_image(string $stored, int $maxBytes = 18432): ?array
{
    if (preg_match('/^data:(image\/(?:png|jpe?g|webp));base64,(.+)$/is', $stored, $matches) !== 1) {
        return null;
    }
    $binary = base64_decode(preg_replace('/\s+/', '', $matches[2]) ?? '', true);
    if ($binary === false || $binary === '') {
        return null;
    }
    $mime = strtolower($matches[1]);
    if (strlen($binary) <= $maxBytes || !function_exists('imagecreatefromstring')) {
        return ['mime' => $mime, 'binary' => $binary];
    }

    $info = @getimagesizefromstring($binary);
    if (!is_array($info) || $info[0] < 1 || $info[1] < 1 || $info[0] * $info[1] > 4000000) {
        return ['mime' => $mime, 'binary' => $binary];
    }
    $source = @imagecreatefromstring($binary);
    if ($source === false) {
        return ['mime' => $mime, 'binary' => $binary];
    }
    foreach ([[320, 80], [256, 78], [192, 72], [128, 65]] as [$edge, $quality]) {
        $scale = min(1, $edge / max($info[0], $info[1]));
        $width = max(1, (int) round($info[0] * $scale));
        $height = max(1, (int) round($info[1] * $scale));
        $canvas = imagecreatetruecolor($width, $height);
        imagefill($canvas, 0, 0, (int) imagecolorallocate($canvas, 255, 255, 255));
        imagecopyresampled($canvas, $source, 0, 0, 0, 0, $width, $height, $info[0], $info[1]);
        ob_start();
        imagejpeg($canvas, null, $quality);
        $smaller = (string) ob_get_clean();
        if ($smaller !== '' && strlen($smaller) <= $maxBytes) {
            return ['mime' => 'image/jpeg', 'binary' => $smaller];
        }
    }

    return ['mime' => $mime, 'binary' => $binary];
}

function dent_stream_avatar(?array $user): void
{
    $stored = (string) (($user['profile']['avatarUrl'] ?? '') ?: '');
    $etag = '"' . md5('small-1:' . $stored) . '"';
    if ($stored !== '' && trim((string) ($_SERVER['HTTP_IF_NONE_MATCH'] ?? '')) === $etag) {
        http_response_code(304);
        header('Cache-Control: private, max-age=86400');
        header('ETag: ' . $etag);
        exit;
    }

    $image = dent_avatar_image($stored);
    if ($image === null) {
        http_response_code(404);
        header('Cache-Control: private, max-age=60');
        exit;
    }

    http_response_code(200);
    header('Cache-Control: private, max-age=86400');
    header('ETag: ' . $etag);
    header('X-Content-Type-Options: nosniff');
    header('Content-Type: ' . $image['mime']);
    header('Content-Length: ' . (string) strlen($image['binary']));
    echo $image['binary'];
    exit;
}

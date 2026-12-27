<?php
declare(strict_types=1);

// Delivery of messenger files: safe content types, readable download names and byte ranges.

/** Types a browser would run as a page or script. */
function chat_is_active_document_mime(string $mime): bool
{
    $mime = strtolower(trim(explode(';', $mime)[0]));
    return in_array($mime, ['text/html', 'application/xhtml+xml', 'image/svg+xml', 'multipart/related', 'message/rfc822'], true)
        || str_contains($mime, 'javascript');
}

/** Only passive media opens inside the site; everything else is downloaded. */
function chat_media_opens_inline(string $mime): bool
{
    $mime = strtolower(trim(explode(';', $mime)[0]));
    if (str_starts_with($mime, 'audio/') || str_starts_with($mime, 'video/')) {
        return true;
    }
    return in_array($mime, [
        'image/jpeg', 'image/pjpeg', 'image/png', 'image/gif', 'image/webp', 'image/bmp', 'image/x-ms-bmp',
        'image/avif', 'image/heic', 'image/heif', 'application/pdf', 'text/plain',
    ], true);
}

function chat_content_disposition(string $fileName, bool $download): string
{
    $fallback = preg_replace('/[^A-Za-z0-9._-]+/', '_', $fileName) ?: 'file';
    if (trim($fallback, '_.') === '') {
        $fallback = 'file';
    }
    return ($download ? 'attachment' : 'inline')
        . '; filename="' . $fallback . '"; filename*=UTF-8\'\'' . rawurlencode($fileName);
}

/** @return array{0:int,1:int}|null|false first and last byte; null for the whole file; false when it cannot be satisfied */
function chat_parse_byte_range(string $header, int $size): array|null|false
{
    if ($size <= 0 || preg_match('/^bytes=(\d*)-(\d*)$/', trim($header), $match) !== 1 || ($match[1] === '' && $match[2] === '')) {
        return null;
    }
    if ($match[1] === '') {
        $length = (int) $match[2];
        return $length <= 0 ? false : [max(0, $size - $length), $size - 1];
    }
    $start = (int) $match[1];
    $end = $match[2] === '' ? $size - 1 : min($size - 1, (int) $match[2]);
    return $start >= $size || $end < $start ? false : [$start, $end];
}

/** iPhone players ask for byte ranges and refuse to play or seek without them. */
function chat_send_media_file(string $path, string $mime, string $fileName, bool $download, int $size): never
{
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    $range = chat_parse_byte_range((string) ($_SERVER['HTTP_RANGE'] ?? ''), $size);
    header('Content-Type: ' . $mime . ($mime === 'text/plain' ? '; charset=UTF-8' : ''));
    header('X-Content-Type-Options: nosniff');
    if ($mime !== 'application/pdf') {
        header("Content-Security-Policy: default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox");
    }
    header('Content-Disposition: ' . chat_content_disposition($fileName, $download));
    header('Cache-Control: private, max-age=86400');
    header_remove('Pragma');
    header_remove('Expires');
    header('Accept-Ranges: bytes');
    if ($range === false) {
        http_response_code(416);
        header('Content-Range: bytes */' . $size);
        exit;
    }
    [$start, $end] = $range ?? [0, max(0, $size - 1)];
    $remaining = $size > 0 ? $end - $start + 1 : 0;
    http_response_code($range === null ? 200 : 206);
    if ($range !== null) {
        header("Content-Range: bytes {$start}-{$end}/{$size}");
    }
    header('Content-Length: ' . $remaining);

    $handle = fopen($path, 'rb');
    if ($handle !== false) {
        fseek($handle, $start);
        while ($remaining > 0 && !connection_aborted()) {
            $chunk = fread($handle, min(262144, $remaining));
            if ($chunk === false || $chunk === '') {
                break;
            }
            echo $chunk;
            flush();
            $remaining -= strlen($chunk);
        }
        fclose($handle);
    }
    exit;
}

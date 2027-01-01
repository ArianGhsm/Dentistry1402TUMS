<?php
declare(strict_types=1);

/* A large exam leaves the server in several answers, each small enough for a
   connection that is cut after about 32 KB. The browser asks with pieces=1,
   then with from=<questionsNext> until questionsNext is null. */

const DENT_EXAMS_PIECE_BYTES = 20000;

function dent_exams_compressed_size(array $value): int
{
    $json = (string) json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE);
    $compressed = gzencode($json, 5);

    return is_string($compressed) ? strlen($compressed) : strlen($json);
}

function dent_exams_piece_of_answer(array $answer, int $from): array
{
    $questions = is_array($answer['exam']['questions'] ?? null) ? array_values($answer['exam']['questions']) : [];
    $total = count($questions);
    $from = max(0, min($from, $total));
    if ($from > 0) {
        /* The rest of the answer went out with the first piece. */
        $answer = ['success' => true, 'exam' => []];
    }

    $count = $total - $from;
    while (true) {
        $answer['exam']['questions'] = array_slice($questions, $from, $count);
        $size = dent_exams_compressed_size($answer);
        if ($size <= DENT_EXAMS_PIECE_BYTES || $count <= 1) {
            break;
        }
        $count = max(1, min($count - 1, (int) floor($count * DENT_EXAMS_PIECE_BYTES / $size)));
    }

    $next = $from + $count;
    $answer['exam']['questionsTotal'] = $total;
    $answer['exam']['questionsNext'] = $next < $total ? $next : null;

    return $answer;
}

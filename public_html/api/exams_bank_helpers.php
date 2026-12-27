<?php
declare(strict_types=1);

function dent_exams_sync_bank_question_counts(array $bank): array
{
    $catalogs = $bank['catalogs'] ?? null;
    if (!is_array($catalogs)) {
        return $bank;
    }

    foreach ($catalogs as $catalogKey => $catalog) {
        $courses = $catalog['courses'] ?? null;
        if (!is_array($courses)) {
            continue;
        }

        foreach ($courses as $courseSlug => $course) {
            $exams = $course['exams'] ?? null;
            if (!is_array($exams)) {
                continue;
            }

            foreach ($exams as $examIndex => $exam) {
                if (!is_array($exam)) {
                    continue;
                }

                $questions = $exam['questions'] ?? null;
                if (!is_array($questions)) {
                    continue;
                }

                $exam['questionCount'] = count($questions);
                $exams[$examIndex] = $exam;
            }

            $course['exams'] = $exams;
            $courses[$courseSlug] = $course;
        }

        $catalog['courses'] = $courses;
        $catalogs[$catalogKey] = $catalog;
    }

    $bank['catalogs'] = $catalogs;

    return $bank;
}

/**
 * Binary (serialize) caches of the compiled bank: the full bank (~15 MB) and an index of the same
 * catalogs without the question arrays (~1 MB) for pages that only list courses and exams.
 */
function dent_exams_bank_cache_path(bool $indexOnly = false): string
{
    return dent_storage_path('cache/exams_bank_v2_' . ($indexOnly ? 'index_' : '') . dent_exams_bank_cache_context_key() . '.bin');
}

/** The compiled bank has exactly two variants; anything else in ?cohort= must not create another file. */
function dent_exams_bank_cache_context_key(): string
{
    return function_exists('dent_requested_cohort_key')
        && function_exists('dent_is_prosthesis_cohort_key')
        && dent_is_prosthesis_cohort_key(dent_requested_cohort_key())
            ? 'prosthesis'
            : 'shared';
}

/**
 * Files that influence the compiled exam bank. Their mtimes form the cache
 * signature so edits to exam content/overrides invalidate the cache.
 */
function dent_exams_bank_source_files(): array
{
    $dir = __DIR__;
    $files = [
        $dir . '/exams_bank.php',
        $dir . '/exams_bank_helpers.php',
        $dir . '/exams_modules.php',
        $dir . '/answer_sheet_parser.php',
    ];

    foreach (['/exams_*_overrides.php', '/exams_*_data.php', '/exams_*_questions.php', '/exams_term6_reference_data/*.php', '/data/*.txt', '/data/*.md', '/data/*/*.txt', '/data/*/*.md'] as $pattern) {
        $matches = glob($dir . $pattern);
        if (is_array($matches)) {
            $files = array_merge($files, $matches);
        }
    }

    $files = array_unique($files);
    sort($files);

    return $files;
}

function dent_exams_bank_source_signature(): string
{
    static $signature = null;
    if ($signature !== null) {
        return $signature;
    }

    $parts = [];
    foreach (dent_exams_bank_source_files() as $file) {
        $mtime = @filemtime($file);
        $parts[] = basename($file) . ':' . ($mtime !== false ? (string) $mtime : '0');
    }

    return $signature = md5(implode('|', $parts));
}

function dent_exams_bank_load_from_cache(bool $indexOnly = false): ?array
{
    $path = dent_exams_bank_cache_path($indexOnly);
    if (!is_file($path)) {
        return null;
    }

    $raw = @file_get_contents($path);
    if ($raw === false || $raw === '') {
        return null;
    }

    // Pure arrays/scalars only — never instantiate objects from the cache file.
    $cached = @unserialize($raw, ['allowed_classes' => false]);
    if (!is_array($cached)) {
        return null;
    }

    $signature = $cached['signature'] ?? null;
    $bank = $cached['bank'] ?? null;
    if (!is_string($signature) || !is_array($bank) || $signature !== dent_exams_bank_source_signature()) {
        return null;
    }

    return $bank;
}

/** Same catalogs with questionCount kept and the question arrays marked as omitted. */
function dent_exams_bank_strip_questions(array $bank): array
{
    foreach (is_array($bank['catalogs'] ?? null) ? $bank['catalogs'] : [] as $catalogKey => $catalog) {
        foreach (is_array($catalog['courses'] ?? null) ? $catalog['courses'] : [] as $courseSlug => $course) {
            foreach (is_array($course['exams'] ?? null) ? $course['exams'] : [] as $examIndex => $exam) {
                if (!is_array($exam) || !is_array($exam['questions'] ?? null)) {
                    continue;
                }
                $exam['questionCount'] = count($exam['questions']);
                $exam['questionsOmitted'] = true;
                unset($exam['questions']);
                $bank['catalogs'][$catalogKey]['courses'][$courseSlug]['exams'][$examIndex] = $exam;
            }
        }
    }

    return $bank;
}

/** The catalogs without question arrays; compiles both caches when the sources changed. */
function dent_exams_bank_index(): array
{
    static $index = null;
    if ($index === null) {
        $index = dent_exams_bank_load_from_cache(true) ?? dent_exams_bank_strip_questions(dent_exams_bank());
    }

    return $index;
}

/** One request compiles after a release; the others wait for it instead of compiling the same bank. */
function dent_exams_bank_build_lock()
{
    $path = dent_storage_path('cache/exams_bank_build.lock');
    dent_ensure_directory(dirname($path));
    $lock = @fopen($path, 'c');
    if ($lock !== false) {
        @flock($lock, LOCK_EX);
    }

    return $lock;
}

function dent_exams_bank_save_to_cache(array $bank): void
{
    $signature = dent_exams_bank_source_signature();
    foreach ([[false, $bank], [true, dent_exams_bank_strip_questions($bank)]] as [$indexOnly, $payload]) {
        $path = dent_exams_bank_cache_path($indexOnly);
        $temp = $path . '.tmp.' . bin2hex(random_bytes(6));
        if (@file_put_contents($temp, serialize(['signature' => $signature, 'bank' => $payload])) === false
            || !@rename($temp, $path)) {
            @unlink($temp);
            return;
        }
    }

    // Earlier releases left one full copy per requested cohort text, plus a JSON copy. All are rebuildable caches.
    $cacheDir = dirname(dent_exams_bank_cache_path());
    foreach (@glob($cacheDir . '/exams_bank_*.bin') ?: [] as $stale) {
        if (!str_starts_with(basename($stale), 'exams_bank_v2_')) {
            @unlink($stale);
        }
    }
    if (is_file($cacheDir . '/exams_bank.json')) {
        @unlink($cacheDir . '/exams_bank.json');
    }
}

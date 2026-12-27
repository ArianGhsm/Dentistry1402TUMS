<?php
declare(strict_types=1);

/**
 * Session-by-session ENT exams, assembled from the questions of the other sets.
 *
 * A question is listed under one session only when its scored answer cites that
 * session alone or its subject clearly belongs to it. Unscored, option-less and
 * mixed-session questions are left out. Numbers are question numbers in the source set.
 */
const DENT_EXAMS_ENT_SOURCE_LABELS = [
    'class-group-52' => 'گروه کلاسی',
    'pardis-prediction' => 'پیش‌بینی پردیس',
    'dentistry-95' => 'دندانپزشکی دی ۹۵',
    'medicine-97' => 'پزشکی شهریور ۹۷',
    'online-20' => 'آزمون ۲۰ سؤالی',
    'medical-main-54' => 'پزشکی، آزمون اصلی',
    'medical-practice-131' => 'پزشکی، آزمون تمرینی',
];

const DENT_EXAMS_ENT_SESSIONS = [
    1 => [
        'topic' => 'اصول معاینه در گوش و حلق و بینی',
        'professor' => 'دکتر گل‌پروران',
        'questions' => [
            'class-group-52' => [5, 36, 40],
            'pardis-prediction' => [1],
            'online-20' => [1, 10],
            'medical-practice-131' => [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20],
        ],
    ],
    2 => [
        'topic' => 'اپیستاکسی',
        'professor' => 'دکتر موسوی اصل',
        'questions' => [
            'class-group-52' => [19, 20],
            'pardis-prediction' => [15, 16],
            'dentistry-95' => [8],
            'medicine-97' => [25, 26],
            'online-20' => [5, 13],
            'medical-practice-131' => [21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35],
        ],
    ],
    3 => [
        'topic' => 'آنومالی‌های مادرزادی گردن',
        'professor' => 'دکتر رهاوی',
        'questions' => [
            'pardis-prediction' => [2],
            'medicine-97' => [18],
            'online-20' => [2],
            'medical-main-54' => [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14],
        ],
    ],
    4 => [
        'topic' => 'عفونت‌های عمقی سر و گردن',
        'professor' => 'دکتر کریمی',
        'questions' => [
            'pardis-prediction' => [10, 12],
            'dentistry-95' => [20, 21],
            'medical-main-54' => [15, 16, 17, 18, 19, 20, 21, 22],
        ],
    ],
    5 => [
        'topic' => 'بیماری‌های حفرهٔ دهان',
        'professor' => 'دکتر حسن‌زاده',
        'questions' => [
            'class-group-52' => [6],
            'pardis-prediction' => [7],
            'dentistry-95' => [14, 15],
            'medicine-97' => [22],
            'medical-practice-131' => [36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48],
        ],
    ],
    6 => [
        'topic' => 'ترومای سر و صورت',
        'professor' => 'دکتر علیپور',
        'questions' => [
            'class-group-52' => [1, 12, 30],
            'pardis-prediction' => [13, 14],
            'dentistry-95' => [6, 12],
            'medicine-97' => [11, 12],
            'online-20' => [7, 19],
            'medical-main-54' => [23, 24, 25, 26, 28, 29, 30, 31, 32, 33, 34],
            'medical-practice-131' => [49, 50, 51, 52, 53, 54, 55, 56, 57],
        ],
    ],
    7 => [
        'topic' => 'اختلالات تنفسی حین خواب',
        'professor' => 'دکتر عالی‌زاده',
        'questions' => [
            'class-group-52' => [18, 52],
            'pardis-prediction' => [8],
            'medical-practice-131' => [58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74],
        ],
    ],
    8 => [
        'topic' => 'بیماری‌های حنجره و راه هوایی',
        'professor' => 'دکتر مهدیه محبی',
        'questions' => [
            'class-group-52' => [7, 10, 25, 26, 27, 31, 32, 47, 48, 49],
            'pardis-prediction' => [5],
            'dentistry-95' => [24, 25, 27],
            'medicine-97' => [3, 4],
            'online-20' => [9, 11],
            'medical-main-54' => [35, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 51, 52, 54],
        ],
    ],
    9 => [
        'topic' => 'بیماری‌های تومورال و التهابی گوش',
        'professor' => 'دکتر اسلامی‌پناه',
        'questions' => [
            'class-group-52' => [2, 38, 43, 44],
            'pardis-prediction' => [6],
            'dentistry-95' => [16, 17],
            'medicine-97' => [8, 20],
            'online-20' => [8, 12],
            'medical-practice-131' => [76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96],
        ],
    ],
    10 => [
        'topic' => 'برخورد با اتالژی',
        'professor' => 'دکتر فرح‌بخش',
        'questions' => [
            'pardis-prediction' => [3],
            'medical-practice-131' => [97],
        ],
    ],
    11 => [
        'topic' => 'بیماری‌های التهابی سینوس',
        'professor' => 'دکتر فیروزی‌فر',
        'questions' => [
            'class-group-52' => [3, 11, 14, 15, 21, 22],
            'dentistry-95' => [3, 9],
            'medicine-97' => [6],
            'medical-practice-131' => [98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 109, 110, 111, 112, 113, 114, 115, 116, 117, 119, 120, 121, 122],
        ],
    ],
    12 => [
        'topic' => 'تومورهای بینی و سینوس',
        'professor' => 'دکتر شیرین ایرانی',
        'questions' => [
            'class-group-52' => [33],
            'pardis-prediction' => [9, 11],
            'medical-practice-131' => [123, 124, 126, 127, 128, 129, 130, 131],
        ],
    ],
];

/** @return array<string,array{session:int,topic:string,professor:string,count:int}> */
function dent_exams_ent_session_exams(): array
{
    $exams = [];
    foreach (DENT_EXAMS_ENT_SESSIONS as $number => $session) {
        $exams[sprintf('session-%02d', $number)] = [
            'session' => $number,
            'topic' => $session['topic'],
            'professor' => $session['professor'],
            'count' => array_sum(array_map('count', $session['questions'])),
        ];
    }
    return $exams;
}

/** @param array<string,array<int,array<string,mixed>>> $sets questions of the source sets by exam slug */
function dent_exams_ent_by_session_source(array $sets): array
{
    $result = [];
    foreach (DENT_EXAMS_ENT_SESSIONS as $number => $session) {
        $questions = [];
        foreach ($session['questions'] as $sourceSlug => $sourceNumbers) {
            foreach ($sourceNumbers as $sourceNumber) {
                $question = $sets[$sourceSlug][$sourceNumber - 1] ?? null;
                if (!is_array($question) || ($question['number'] ?? null) !== $sourceNumber) {
                    return [];
                }
                $label = DENT_EXAMS_ENT_SOURCE_LABELS[$sourceSlug]
                    . '، سؤال ' . dent_exams_ent_fa_number($sourceNumber);
                $question['number'] = count($questions) + 1;
                $question['sourceLabel'] = $label;
                $question['answerMeta'][] = ['label' => 'این سؤال از کجا آمده', 'value' => $label, 'tone' => 'info'];
                $questions[] = $question;
            }
        }
        $result[sprintf('session-%02d', $number)] = $questions;
    }
    return $result;
}

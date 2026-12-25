#!/usr/bin/env python3
"""Build the three ENT sample-question sets from the answered transcripts."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'scripts/data'
OUTPUT = ROOT / 'public_html/api/exams_ent_sample_questions.php'

LETTERS = ['الف', 'ب', 'ج', 'د']
PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
DIGIT_TO_LETTER = dict(zip('۱۲۳۴', LETTERS))
MARK_HEADING = 'گزینه علامت زده شده در فایل اسکن شده نمونه سوالات:'
NOT_FOUND = 'در هیچ یک از جزوه‌ها یا فایل‌های موجود پاسخ این سؤال یافت نشد.'
NO_KEY = 'بدون گزینهٔ صحیح (سؤال ایراد دارد)'
UNSCORED_NOTICE = (
    'به‌دلیل ابهام صورت سؤال یا نبود پاسخ قطعی، این سؤال فقط برای مرور آموزشی است '
    'و در نمره لحاظ نمی‌شود.'
)
TOPICS = {
    'G': 'گوش و شنوایی',
    'S': 'سینوزیت و رینیت',
    'N': 'بینی و اپیستاکسی',
    'T': 'ترومای سر و صورت',
    'H': 'حنجره و راه هوایی',
    'D': 'حفرهٔ دهان و لوزه',
    'B': 'غدد بزاقی',
    'Y': 'تیروئید',
    'C': 'توده‌ها و عفونت‌های گردن',
}
# slug: (source file, topic code of each question, numbers excluded from scoring)
SETS = {
    'dentistry-95': ('ent_dentistry_95_source.txt', 'GGSSSTNNSHGTDDDGGBBCCSSHHYH', {4, 5}),
    'medicine-97': ('ent_medicine_97_source.txt', 'YYHHSSGGGGTTNSBBCCGGDDGGNN', {1, 5, 21}),
    'online-20': ('ent_online_20_source.txt', 'DCBBNBTGHCHGNSDYSYTC', {14, 20}),
}


def section(label, value, tone='info'):
    return {'label': label, 'value': value, 'tone': tone}


def line_value(text, label, optional=False):
    match = re.search(r'^' + re.escape(label) + r'[ \t]*(.+)$', text, re.M)
    if not match and not optional:
        raise ValueError(label)
    return match[1].strip() if match else ''


def with_letters(text):
    """The site labels options by letter; the online set was numbered ۱ to ۴."""
    text = re.sub(
        r'گزینه‌های ([۱-۴]) و ([۱-۴])(?![۰-۹])',
        lambda m: f'گزینه‌های {DIGIT_TO_LETTER[m[1]]} و {DIGIT_TO_LETTER[m[2]]}',
        text,
    )
    text = re.sub(
        r'(گزینهٔ|انتخاب|پاسخ) ([۱-۴])(?= )',
        lambda m: f'{m[1]} {DIGIT_TO_LETTER[m[2]]}',
        text,
    )
    return re.sub(
        r'(^|علامت‌خورده: )([۱-۴])\) ',
        lambda m: f'{m[1]}{DIGIT_TO_LETTER[m[2]]}) ',
        text,
        flags=re.M,
    )


def parse_question(number, body, topic, unscored):
    head, separator, _ = body.partition(MARK_HEADING)
    assert separator, number
    options = re.findall(r'^(الف|ب|ج|د)\) (.+)$', head, re.M)
    assert [label for label, _ in options] == LETTERS, number
    options = [text.strip() for _, text in options]
    stem = re.split(r'^الف\) ', head, maxsplit=1, flags=re.M)[0].strip()
    printed = re.match(r'\(شمارهٔ چاپ‌شده در فایل: (.+)\)\n', stem)
    if printed:
        stem = stem[printed.end():].strip()

    reading_notes = []
    underline = re.search(r'\s*\(([^()]*کشیده شده[^()]*)\)$', stem)
    if underline:
        stem = stem[:underline.start()].strip()
        reading_notes.append(underline[1] + '.')
    scan_note = line_value(body, 'توضیح خوانش:', True)
    if scan_note:
        reading_notes.append(scan_note)

    answer = re.search(r'^پاسخ مستقل:\n(.+)$', body, re.M)[1].strip()
    answer_index = None
    if answer != NO_KEY:
        answer_index = LETTERS.index(answer.split(')')[0])
        assert answer.split(') ', 1)[1] == options[answer_index], number

    from_key = 'کلید فایل:' in body
    marked = line_value(body, 'کلید فایل:' if from_key else 'گزینهٔ علامت‌خورده:')
    status = line_value(body, 'نتیجهٔ تطبیق:')
    status_note = line_value(body, 'توضیح تطبیق:')
    ambiguity = line_value(body, 'ابهام:', True)

    source = re.search(
        r'^(منبع:|نزدیک‌ترین مطلب مرتبط در جزوه‌ها[^\n]*:)\n(.+?)\n\n', body, re.M | re.S
    )
    reference = source[2].strip()
    if NOT_FOUND in body:
        reference = NOT_FOUND + '\nنزدیک‌ترین مطلب مرتبط در جزوه‌ها:\n' + reference
    external = body.partition('منبع علمی خارج از جزوه:')[2].strip()
    if external:
        reference += '\nمنبع علمی خارج از جزوه:\n' + re.sub(r'\n\s+', '\n', external)

    analysis = body.partition('تحلیل گزینه‌ها:')[2].partition('مرور آموزشی مبحث:')[0]
    rationales = re.findall(r'^   (?:پاسخ منتخب|رد می‌شود|پاسخ نیست): (.+)$', analysis, re.M)
    assert len(rationales) == 4, number
    review = body.partition('مرور آموزشی مبحث:')[2].partition('منبع علمی خارج از جزوه:')[0].strip()
    assert review, number

    assert answer_index is not None or number in unscored, number
    explanation = rationales[answer_index] if answer_index is not None else ambiguity
    assert explanation, number
    sections = [section('پاسخ تشریحی', explanation), section('مرور آموزشی مبحث', review)]
    if ambiguity and answer_index is not None:
        sections.append(section('نکته و محدودیت پاسخ', ambiguity, 'warning'))
    if reading_notes:
        sections.append(section('توضیح خوانش فایل', '\n'.join(reading_notes)))
    if number in unscored:
        sections.append(section('وضعیت نمره‌دهی', UNSCORED_NOTICE, 'warning'))

    warn = status != 'موافق' or bool(ambiguity) or number in unscored
    original_number = str(number).translate(PERSIAN_DIGITS)
    if printed:
        original_number = printed[1]
    return {
        'number': number,
        'topic': TOPICS[topic],
        'question': stem,
        'options': options,
        'correctIndex': None if number in unscored else answer_index,
        'answerMeta': [
            section('شماره در فایل اصلی', original_number),
            section('کلید دست‌نویس فایل' if from_key else 'گزینهٔ علامت‌خورده در فایل', marked),
            section('پاسخ بررسی مستقل', answer, 'warning' if warn else 'success'),
            {**section('تطبیق با فایل', f'{status}؛ {status_note}'), 'wide': True},
            {**section('منبع و استناد', reference), 'wide': True},
        ],
        'answerSections': sections,
        'optionRationales': rationales,
        'explanation': explanation,
        'reference': reference,
    }


def build_set(name, topics, unscored):
    source = with_letters((DATA / name).read_text(encoding='utf-8-sig'))
    source = source.split('\nگزارش نهایی کنترل\n')[0]
    blocks = re.split(r'^سؤال ([۰-۹]+)(?=[ \n])', source, flags=re.M)
    questions = []
    for number, body in zip(blocks[1::2], blocks[2::2]):
        body = re.split(r'^-{20,}', body, flags=re.M)[0].strip() + '\n'
        questions.append(parse_question(int(number), body, topics[len(questions)], unscored))
    assert [question['number'] for question in questions] == list(range(1, len(topics) + 1)), name
    return questions


def build():
    return {slug: build_set(*config) for slug, config in SETS.items()}


def render(payload):
    return (
        '<?php\ndeclare(strict_types=1);\n\n'
        '// Generated by scripts/build_ent_sample_data.py; do not edit directly.\n'
        'function dent_exams_ent_sample_source(): array\n{\n'
        "    return json_decode(<<<'QUESTION_JSON'\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + '\nQUESTION_JSON, true, 512, JSON_THROW_ON_ERROR);\n}\n'
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    payload = build()
    output = render(payload)
    if args.check:
        assert OUTPUT.read_text(encoding='utf-8') == output, 'generated ENT data is stale'
    else:
        OUTPUT.write_text(output, encoding='utf-8')
    print('PASS: ' + str({slug: len(questions) for slug, questions in payload.items()}))

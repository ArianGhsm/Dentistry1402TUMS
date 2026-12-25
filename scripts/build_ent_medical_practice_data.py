#!/usr/bin/env python3
"""Build the ENT practice sets matched from medical-school question banks."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'scripts/data/ent_medical_practice_source.txt'
ANSWERS = ROOT / 'scripts/data/ent_medical_practice_answers.txt'
OUTPUT = ROOT / 'public_html/api/exams_ent_medical_practice_questions.php'

LETTERS = ['الف', 'ب', 'ج', 'د']
PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
LATIN_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789')
NOT_FOUND = 'در هیچ یک از جزوه‌ها یا فایل‌های موجود پاسخ این سؤال یافت نشد.'
SOURCE_COUNT = 185
MAIN_COUNT = 54
RECALL_COUNT = 26
# Two defensible answers, a disputed key, or an incomplete stem.
UNSCORED = {84, 109, 111, 125, 128, 162, 172, 179}
UNSCORED_NOTICE = (
    'به‌دلیل ابهام صورت سؤال یا اختلاف کلیدها، این سؤال فقط برای مرور آموزشی است '
    'و در نمره لحاظ نمی‌شود.'
)

GENERAL_KNOWLEDGE = 'دانش عمومی و استاندارد ENT؛ مرجع صفحه‌دار مشخصی برای این بخش باز نشده است.'
REFERENCES = {
    'neck': ('AAO-HNSF, Clinical Practice Guideline: Evaluation of the Neck Mass in Adults', 'https://bulletin.entnet.org/article/clinical-practice-guidelineevaluation-of-neck-mass-in-adults/'),
    'pedneck': ('American Family Physician 2014, Evaluation and Management of Neck Masses in Children', 'https://www.aafp.org/pubs/afp/issues/2014/0301/p353.html'),
    'bcinf': ('PMC6684145', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC6684145'),
    'bcinf2': ('Ento Key, Infected Congenital Neck Lesions', 'https://entokey.com/infected-congenital-neck-lesions/'),
    'nf': ('StatPearls, Necrotizing Fasciitis', 'https://www.ncbi.nlm.nih.gov/books/NBK430756/'),
    'ang': ('StatPearls, Angular Cheilitis', 'https://www.statpearls.com/point-of-care/32719'),
    'nasal': ('American Family Physician 2004, Management of Acute Nasal Fractures', 'https://www.aafp.org/pubs/afp/issues/2004/1001/p1315.html'),
    'cric': ('StatPearls, Cricothyroidotomy', 'https://www.ncbi.nlm.nih.gov/books/NBK537350/'),
    'aom': ('American Family Physician 2013, Otitis Media: Diagnosis and Treatment', 'https://www.aafp.org/afp/2013/1001/p435.html'),
    'moe': ('StatPearls, Necrotizing (Malignant) Otitis Externa', 'https://www.statpearls.com/point-of-care/24674'),
    'chol': ('StatPearls, Middle Ear Cholesteatoma', 'https://www.statpearls.com/point-of-care/25128'),
    'fung': ('StatPearls, Fungal Sinusitis', 'https://www.statpearls.com/point-of-care/29064'),
    'icc': ('PMC8023312', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC8023312'),
    'muc': ('Radiopaedia, Paranasal sinus mucocele', 'https://radiopaedia.org/articles/paranasal-sinus-mucocele-1'),
    'dys': ('American Family Physician 2018, Dysphonia (Hoarseness) Guideline', 'https://www.aafp.org/pubs/afp/issues/2018/1115/p606.html'),
    'ome': ('American Family Physician 2016, Otitis Media with Effusion Guideline', 'https://www.aafp.org/pubs/afp/issues/2016/1101/p747.html'),
    'ess': ('PMC9240462', 'https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9240462/'),
    'lmal': ('StatPearls, Laryngomalacia', 'https://statpearls.com/point-of-care/24056'),
    'nod': ('American Family Physician 2020, Thyroid Nodules', 'https://www.aafp.org/pubs/afp/issues/2020/0901/p298.html'),
    'oto': ('MSD Manual Professional, Otosclerosis', 'https://www.msdmanuals.com/professional/ear-nose-and-throat-disorders/middle-ear-and-tympanic-membrane-disorders/otosclerosis'),
    'bppv': ('MSD Manual Professional, Benign Paroxysmal Positional Vertigo', 'https://msdmanuals.com/professional/ear-nose-and-throat-disorders/inner-ear-disorders/benign-paroxysmal-positional-vertigo'),
}


def section(label, value, tone='info'):
    return {'label': label, 'value': value, 'tone': tone}


def persian(text):
    return text.translate(PERSIAN_DIGITS)


def with_letters(text):
    """The site labels options by letter; some source exams number them 1 to 4."""
    def replace(match):
        return 'گزینه ' + LETTERS[int(match[1].translate(LATIN_DIGITS)) - 1]
    text = re.sub(r'گزینه ([1-4۱-۴])(?![0-9۰-۹])', replace, text)
    return text.replace('گزینه الف و ۴', 'گزینه الف و د')


def line_value(body, label, optional=False):
    match = re.search(r'^' + re.escape(label) + r': (.+)$', body, re.M)
    if not match and not optional:
        raise ValueError(label)
    return match[1].strip() if match else ''


def load_answers():
    answers = {}
    for line in ANSWERS.read_text(encoding='utf-8').splitlines():
        if line.startswith('#') or not line.strip():
            continue
        if line.startswith('@'):
            entry = answers.setdefault(int(line[1:]), {'options': [''] * 4, 'review': [], 'references': []})
            continue
        label, value = line.split('=', 1)
        if label == 'R':
            entry['review'].append(value)
        elif label == 'E':
            entry['explanation'] = value
        elif label == 'F':
            entry['references'] = value.split(',')
        else:
            entry['options'][int(label) - 1] = value
    assert sorted(answers) == list(range(1, SOURCE_COUNT + 1))
    for number, entry in answers.items():
        assert all(entry['options']) and len(entry['review']) >= 2, number
    return answers


def parse_question(number, topic, body, answer):
    stem, options_text = re.split(r'^(?=(?:الف|1)\) )', body, maxsplit=1, flags=re.M)
    options = re.findall(r'^(الف|ب|ج|د|[1-4])\) (.+)$', options_text, re.M)
    labels = [label for label, _ in options]
    assert labels in (LETTERS, ['1', '2', '3', '4']), number
    options = [text.strip() for _, text in options]
    label, answer_text = re.match(r'گزینه (\S+) - (.+)', line_value(body, 'پاسخ')).groups()
    key = labels.index(label)
    assert answer_text == options[key], number

    explanation = answer.get('explanation') or with_letters(line_value(body, 'توضیح'))
    note = with_letters(line_value(body, 'توجه', True))
    file_key = with_letters(line_value(body, 'کلید فایل'))
    reference = persian(line_value(body, 'منبع'))
    unscored = number in UNSCORED
    review = '\n'.join('• ' + item for item in answer['review'])
    if answer['references']:
        external = '\n'.join('{}: {}'.format(*REFERENCES[item]) for item in answer['references'])
    else:
        external = GENERAL_KNOWLEDGE if 'خارج از جزوه' in review or NOT_FOUND in reference else ''
    if external:
        reference += '\nمنبع خارج از جزوه: ' + external
    sections = [section('پاسخ تشریحی', explanation), section('مرور آموزشی مبحث', review)]
    if note:
        sections.append(section('نکته و محدودیت پاسخ', note, 'warning'))
    if unscored:
        sections.append(section('وضعیت نمره‌دهی', UNSCORED_NOTICE, 'warning'))
    warn = unscored or file_key != 'مطابق پاسخ'
    return {
        'topic': topic,
        'question': stem.strip(),
        'options': options,
        'correctIndex': None if unscored else key,
        'answerMeta': [
            section('پاسخ', f'{LETTERS[key]}) {options[key]}', 'warning' if warn else 'success'),
            section('کلید فایل اصلی', file_key),
            {**section('آمده در', persian(line_value(body, 'آمده در'))), 'wide': True},
            {**section('منبع و استناد', reference), 'wide': True},
        ],
        'answerSections': sections,
        'optionRationales': answer['options'],
        'explanation': explanation,
        'reference': reference,
    }


def parse_recall(number, stem, answer, lecture):
    topic = re.match(r'جلسه \d+ \((.+?)\)', lecture)[1]
    reference = persian(lecture)
    return {
        'number': number,
        'topic': topic,
        'question': stem,
        'options': [],
        'correctIndex': None,
        'answerSummary': answer,
        'answerCardLabel': 'پاسخ ثبت‌شده',
        'answerMeta': [
            section('نوع سؤال', 'بازنویسی از حافظهٔ دانشجوها؛ گزینه‌های اصلی در دسترس نیستند.', 'warning'),
            {**section('منبع و استناد', reference), 'wide': True},
        ],
        'answerSections': [section('مبحث', topic)],
        'optionRationales': [],
        'explanation': answer,
        'reference': reference,
    }


def build():
    choices, recall = SOURCE.read_text(encoding='utf-8').split('بخش دوم: سوال‌های بدون گزینه')
    answers = load_answers()
    main, practice, numbers = [], [], []
    for lecture in re.split(r'^(?=جلسه \d+: )', choices, flags=re.M)[1:]:
        topic = re.match(r'جلسه \d+: (.+?) - استاد', lecture)[1]
        blocks = re.split(r'^سوال (\d+)([ ★]*)$', lecture, flags=re.M)
        for number, star, body in zip(blocks[1::3], blocks[2::3], blocks[3::3]):
            body = re.split(r'^={20,}', body, flags=re.M)[0]
            number = int(number)
            numbers.append(number)
            # Starred questions match both the lecture and the professor of our own course.
            exam = main if '★' in star else practice
            exam.append({'number': len(exam) + 1, **parse_question(number, topic, body, answers[number])})
    items = re.findall(r'^(\d+)\. (.+)\nپاسخ: (.+)\n(جلسه .+)$', recall, re.M)
    recalled = [parse_recall(int(item[0]), *item[1:]) for item in items]
    assert numbers == list(range(1, SOURCE_COUNT + 1)) and len(main) == MAIN_COUNT
    assert [q['number'] for q in recalled] == list(range(1, RECALL_COUNT + 1))
    return {'medical-main-54': main, 'medical-practice-131': practice, 'medical-recall-26': recalled}


def render(payload):
    return (
        '<?php\ndeclare(strict_types=1);\n\n'
        '// Generated by scripts/build_ent_medical_practice_data.py; do not edit directly.\n'
        'function dent_exams_ent_medical_practice_source(): array\n{\n'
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
        assert OUTPUT.read_text(encoding='utf-8') == output, 'generated ENT practice data is stale'
    else:
        OUTPUT.write_text(output, encoding='utf-8')
    print('PASS: ' + str({slug: len(questions) for slug, questions in payload.items()}))

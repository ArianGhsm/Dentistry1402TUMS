#!/usr/bin/env python3
"""Build the perio theory 1 sample sets and session exams from the answered source.

Source blocks: "@ ID | session tag or - | topic", "? stem", four "- option" lines,
then "field value" lines. "src" holds session:printed pages (booklets are cited by
PDF page, one more than the printed number); "= ID" repeats another question.
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'scripts/data/perio1_sample_source.txt'
OUTPUT = ROOT / 'public_html/api/exams_perio1_sample_questions.php'
IMAGES = 'assets/images/exams/perio1/'
LETTERS = ['الف', 'ب', 'ج', 'د']
NOT_IN_BOOKLETS = 'در هیچ یک از جزوه‌ها یا فایل‌های موجود پاسخ این سؤال یافت نشد.'
SET_LABELS = {
    'final-96': 'پایان‌ترم ۱۳۹۶',
    'sample-1': 'نمونه‌سؤال اول',
    'sample-2': 'نمونه‌سؤال دوم',
    'midterm-96': 'میان‌ترم ۱۳۹۶',
}
SESSIONS = {
    1: ('آناتومی انساج پریودنتال ۱', 'دکتر همتیان'),
    2: ('آناتومی انساج پریودنتال ۲', 'دکتر همتیان'),
    3: ('پلاک میکروبی و نقش جرم و سایر عوامل موضعی', 'دکتر دولت‌آبادی'),
    4: ('میکروبیولوژی پریودنتال', 'دکتر کدخدا'),
    5: ('علائم و نشانه‌های بیماری پریودنتال', 'دکتر اکبری'),
    6: ('پاتوژنز بیماری پریودنتال', 'دکتر یعقوبی'),
    7: ('پاکت‌های پریودنتال و الگوی تخریب استخوان', 'دکتر مسلمی'),
    8: ('روش‌های مکانیکی کنترل پلاک', 'دکتر خورسند'),
    9: ('کنترل شیمیایی بیوفیلم', 'دکتر حیدری'),
    10: ('ترومای اکلوزالی', 'دکتر مهدی‌پور'),
    11: ('بیماری‌های سیستمیک ۱', 'دکتر هوشیار'),
    12: ('بیماری‌های سیستمیک ۲', 'دکتر هوشیار'),
    13: ('ارزیابی خطر بالینی', 'دکتر حیدری'),
    14: ('بوی بد دهان و علل و درمان آن', 'دکتر اصل‌روستا'),
    15: ('اپیدمیولوژی بیماری‌های پریودنتال', 'دکتر راعی'),
}
# Book page minus PDF page of the two scanned references.
REFERENCE_OFFSET = {9: 285, 13: 58}
EXTERNAL = {
    'PLAQUE': ('Plaque Biofilm Control for the Periodontal Patient, Pocket Dentistry', 'https://pocketdentistry.com/45-plaque-biofilm-control-for-the-periodontal-patient/'),
    'POCKET': ('The Periodontal Pocket, Pocket Dentistry', 'https://pocketdentistry.com/20-the-periodontal-pocket/'),
    'ANAT': ('Anatomy of the Periodontium, Pocket Dentistry', 'https://pocketdentistry.com/1-anatomy-of-the-periodontium-2/'),
    'INDICES': ('Indices, Pocket Dentistry', 'https://pocketdentistry.com/indices/'),
    'OXY': ('Oxytalan, Wikipedia', 'https://en.wikipedia.org/wiki/Oxytalan'),
    'HYP': ('Hypercementosis (PMC5397204)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5397204'),
    'NERVE': ('PDL Blood & Nerve Supply, Prezi', 'https://prezi.com/bixhecgxrrpw/pdl-blood-nerve-supply'),
    'CEMAGE': ('PMC4265544', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC4265544'),
    'CEMPERM': ('Cementum, SlideShare', 'https://www.slideshare.net/slideshow/cementum-252055583/252055583'),
    'UW': ('Treating Adults with Type 2 Diabetes, University of Washington School of Dentistry', 'https://dental.washington.edu/dept-oral-med/special-needs/dental-professionals-treating-adults-with-type2-diabetes/'),
    'HPT': ('PMC9813191', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC9813191'),
    'BDJ': ('British Dental Journal (s41415-019-1053-5)', 'https://www.nature.com/articles/s41415-019-1053-5'),
    'ADAHEP': ('Hepatitis Viruses, American Dental Association', 'https://www.ada.org/resources/ada-library/oral-health-topics/hepatitis-viruses'),
    'IRHBV': ('Hepatitis B in Iran, PubMed 27257428', 'https://pubmed.ncbi.nlm.nih.gov/27257428/'),
    'WHOHEP': ('WHO calls for urgent action to curb hepatitis, 2015', 'https://www.who.int/news/item/23-07-2015-who-calls-for-urgent-action-to-curb-hepatitis'),
    'UNAIDS': ('Miles to go, UNAIDS 2018', 'https://www.unaids.org/sites/default/files/20180718_PR_miles-to-go_en.pdf'),
    'IRHIV': ('Iran AIDS Progress Report 2015, UNAIDS', 'https://www.unaids.org/sites/default/files/country/documents/IRN_narrative_report_2015.pdf'),
    'ADRENAL': ('Adrenal insufficiency in dentistry, CDEWorld', 'https://cced.cdeworld.com/courses/5306'),
    'MED': ('Medically compromised patients lecture, Al-Mustaqbal University', 'https://www.uomus.edu.iq/img/lectures21/MUCLecture_2023_21010798.pdf'),
    'TSCORE': ('NCBI Bookshelf NBK499878', 'https://www.ncbi.nlm.nih.gov/books/NBK499878/'),
    'CTX': ('PMC6839407', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC6839407'),
    'KDIGO': ('How to Classify CKD, National Kidney Foundation', 'https://www.kidney.org/professionals/explore-your-knowledge/how-to-classify-ckd'),
    'PLS': ('PMC3118082', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC3118082'),
    'SMOKE': ('core.ac.uk 152656855', 'https://core.ac.uk/works/152656855'),
    'TONGUE': ('PMC10463974', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC10463974/'),
    'GEN': ('دانش عمومی پریودنتولوژی؛ برای این نکته منبع خارجی جداگانه‌ای کنترل نشد.', ''),
    'CROSSED': ('رفرنس جلسه ۹، صفحهٔ ۲۹۶ کتاب (صفحهٔ ۱۱ PDF)، در بخش خط‌خورده و حذف‌شده از درس.', ''),
}


def fa(value):
    return str(value).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))


def pages(raw, shift=0):
    parts = []
    for part in raw.split(','):
        parts.append(' تا '.join(fa(int(number) + shift) for number in part.split('-')))
    return ' و '.join(parts)


def references(raw):
    """Return one citation line per cited session, or an empty list."""
    lines = []
    for item in [] if raw == 'none' else raw.split(';'):
        code, cited = item.strip().split(':')
        number = int(code.rstrip('b'))
        topic, professor = SESSIONS[number]
        label = fa(number)
        if number == 1:
            label, topic = '۱ و ۲', 'آناتومی انساج پریودنتال ۱ و ۲'
        where = f'جلسه شماره {label} درس {topic} - استاد {professor}'
        if number in REFERENCE_OFFSET:
            lines.append(f'رفرنس {where}، صفحهٔ {pages(cited)} کتاب (صفحهٔ {pages(cited, -REFERENCE_OFFSET[number])} PDF)')
        elif code == '14':
            lines.append(f'پاورپوینت {where}، اسلاید {pages(cited)}')
        else:
            lines.append(f'جزوهٔ {where}، صفحهٔ {pages(cited, 1)} PDF')
    return lines


def parse():
    """Return {set slug: [question, ...]} with every source field."""
    sets, by_id = {}, {}
    chunks = re.split(r'^== (\S+)\n', SOURCE.read_text(encoding='utf-8'), flags=re.M)
    for slug, text in zip(chunks[1::2], chunks[2::2]):
        questions = sets[slug] = []
        for block in re.split(r'^@ ', text, flags=re.M)[1:]:
            header, _, body = block.partition('\n')
            name, tag, topic = (part.strip() for part in header.split('|'))
            if body.startswith('= '):
                raw = {**by_id[body[2:].strip()], 'repeats': body[2:].strip()}
            else:
                stem = re.match(r'\? (.*?)\n(?=- )', body, re.S)[1].strip()
                fields = {}
                for line in body[body.index('\n- ') + 1:].splitlines():
                    field, _, value = line.partition(' ')
                    if field:
                        fields.setdefault(field, []).append(value.strip())
                unknown = set(fields) - {'-', 'mark', 'key', 'src', 'img', 'scan', 'exp', 'w', 'note', 'ext', 'rev'}
                assert not unknown and len(fields['-']) == len(fields['w']) == 4, (name, unknown)
                # Q10 prints options 1 and 4 with the same text; the scan is kept as is.
                assert len(set(fields['-'])) == 4 or name == 'Q10', name
                key = fields['key'][0]
                raw = {
                    'topic': topic, 'question': stem, 'options': fields['-'],
                    'marks': [int(mark) - 1 for mark in fields['mark'][0].split(',')],
                    'key': None if key == 'null' else int(key) - 1,
                    'reference': references(fields['src'][0]),
                    'external': [EXTERNAL[code] for code in fields.get('ext', [])],
                    'image': [part.strip() for part in fields['img'][0].split('|')] if 'img' in fields else None,
                    'scan': fields.get('scan', []), 'notes': fields.get('note', []),
                    'explanation': fields['exp'][0], 'rationales': fields['w'],
                    'review': [item.strip() for item in fields['rev'][0].split('||')],
                }
                assert raw['reference'] or raw['external'], name
            raw = {**raw, 'id': name, 'number': len(questions) + 1, 'session': None if tag == '-' else int(tag[1:])}
            questions.append(raw)
            by_id[name] = raw
    return sets


def option(raw, index):
    return f"{LETTERS[index]}) {raw['options'][index]}"


def section(label, value, tone='info'):
    return {'label': label, 'value': value, 'tone': tone}


def external_line(source):
    return ': '.join(part for part in ('منبع خارج از جزوه', *source) if part)


def match(raw):
    if raw['key'] is None:
        return 'به علت نبود پاسخ قطعی مقایسه نشد.', 'info'
    if len(raw['marks']) > 1:
        return 'در فایل دو گزینه علامت خورده؛ پاسخ مستقل یکی از آن‌هاست.', 'warning'
    if raw['marks'] == [raw['key']]:
        return 'پاسخ مستقل با علامت فایل یکی است.', 'success'
    return 'پاسخ مستقل با علامت فایل فرق دارد؛ دلیل در توضیح آمده است.', 'warning'


def convert(raw):
    key = raw['key']
    reference = '\n'.join([*(raw['reference'] or [NOT_IN_BOOKLETS]), *map(external_line, raw['external'])])
    text, tone = match(raw)
    answer = section('پاسخ', option(raw, key), 'success') if key is not None else section('پاسخ', 'پاسخ قطعی ندارد', 'warning')
    result = {
        'number': raw['number'],
        'topic': raw['topic'],
        'question': raw['question'],
        'options': raw['options'],
        'correctIndex': key,
        'answerMeta': [
            answer,
            section('گزینهٔ علامت‌خورده در فایل', '\n'.join(option(raw, mark) for mark in raw['marks'])),
            section('نتیجهٔ تطبیق', text, tone),
            {**section('منبع و استناد', reference), 'wide': True},
        ],
        'answerSections': [
            *([section('وضعیت نمره‌دهی', 'این سؤال پاسخ قطعی ندارد؛ فقط برای مرور است و نمره ندارد.', 'warning')] if key is None else []),
            section('پاسخ تشریحی', raw['explanation']),
            *(section('وضعیت متن در فایل', note, 'warning') for note in raw['scan']),
            *(section('نکته و محدودیت پاسخ', note, 'warning') for note in raw['notes']),
            section('مرور آموزشی مبحث', '\n'.join('• ' + item for item in raw['review'])),
        ],
        'optionRationales': raw['rationales'],
        'explanation': raw['explanation'],
        'reference': reference,
    }
    if raw['image']:
        file, alt = raw['image']
        assert (ROOT / 'public_html' / IMAGES / file).is_file(), file
        result['media'] = [{'src': '/' + IMAGES + file, 'alt': alt}]
    return result


def build():
    sets = parse()
    assert set(sets) == set(SET_LABELS)
    sessions = []
    for number, (topic, professor) in SESSIONS.items():
        # Repeated and unscored questions are left out; the midterm comes last.
        chosen = [
            [slug, raw['number']]
            for slug in SET_LABELS for raw in sets[slug]
            if raw['session'] == number and raw['key'] is not None and 'repeats' not in raw
        ]
        sessions.append({'session': number, 'topic': topic, 'professor': professor, 'questions': chosen})
    return {
        'labels': SET_LABELS,
        'sets': {slug: [convert(raw) for raw in sets[slug]] for slug in SET_LABELS},
        'sessions': sessions,
    }


def render(payload):
    return (
        '<?php\ndeclare(strict_types=1);\n\n'
        '// Generated by scripts/build_perio1_sample_data.py; do not edit directly.\n'
        'function dent_exams_perio1_sample_source(): array\n{\n'
        "    return json_decode(<<<'QUESTION_JSON'\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + '\nQUESTION_JSON, true, 512, JSON_THROW_ON_ERROR);\n}\n'
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    text = render(build())
    if args.check:
        assert OUTPUT.read_text(encoding='utf-8') == text, 'perio1 sample data is stale'
    else:
        OUTPUT.write_text(text, encoding='utf-8')

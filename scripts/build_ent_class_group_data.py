#!/usr/bin/env python3
"""Build the ENT set shared in the class group from its answered transcript."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'scripts/data/ent_class_group_source.txt'
OUTPUT = ROOT / 'public_html/api/exams_ent_class_group_questions.php'
SLUG = 'class-group-52'
LETTERS = ['الف', 'ب', 'ج', 'د']
NOT_IN_BOOKLETS = 'در هیچ یک از جزوه‌ها یا فایل‌های موجود پاسخ این سؤال یافت نشد.'

SESSIONS = {
    '۱': ('اصول معاینه در گوش و حلق و بینی', 'دکتر گل‌پروران'),
    '۲': ('اپیستاکسی', 'دکتر موسوی اصل'),
    '۴': ('عفونت‌های عمقی سر و گردن', 'دکتر کریمی'),
    '۵': ('بیماری‌های حفرهٔ دهان', 'دکتر حسن‌زاده'),
    '۶': ('ترومای سر و صورت', 'دکتر علیپور'),
    '۷': ('اختلالات تنفسی حین خواب', 'دکتر عالی‌زاده'),
    '۸': ('بیماری‌های حنجره و راه هوایی', 'دکتر مهدیه محبی'),
    '۹': ('بیماری‌های تومورال و التهابی گوش', 'دکتر اسلامی‌پناه'),
    '۱۱': ('بیماری‌های التهابی سینوس', 'دکتر فیروزی‌فر'),
    '۱۲': ('تومورهای بینی و سینوس', 'دکتر شیرین ایرانی'),
}

EXTERNAL = {
    'NASAL': ('Nasal Fracture, StatPearls', 'https://www.ncbi.nlm.nih.gov/books/NBK538299/'),
    'ADENO': ('Adenovirus Infections, Merck Manual', 'https://www.merckmanuals.com/professional/infectious-diseases/respiratory-viruses/adenovirus-infections'),
    'CDCSTREP': ('Clinical Guidance for Group A Streptococcal Pharyngitis, CDC', 'https://www.cdc.gov/group-a-strep/hcp/clinical-guidance/strep-throat.html'),
    'OME': ('Otitis Media With Effusion, StatPearls', 'https://www.ncbi.nlm.nih.gov/books/NBK538293/'),
    'AMINO': ('Aminoglycosides-Related Ototoxicity (PMC10610175)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC10610175/'),
    'LARFX': ('Laryngeal Fracture, StatPearls', 'https://www.ncbi.nlm.nih.gov/books/NBK562276/'),
    'LTT': ('Management of laryngotracheal trauma (PMC5900084)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5900084'),
    'MALLAM': ('Mallampati score, Wikipedia', 'https://en.wikipedia.org/wiki/Mallampati_score'),
    'MUCOR': ('Imaging Findings of Rhinocerebral Mucormycosis (PMC2671302)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC2671302'),
    'FESS': ('Functional Endoscopic Sinus Surgery, AAFP 1998', 'https://www.aafp.org/pubs/afp/issues/1998/0901/p707.html'),
    'CLEFT': ('Cleft palate only, Frontiers in Physiology 2016 (PMC4771933)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC4771933'),
    'FB': ('Foreign body inhalation, RCH Melbourne guideline', 'https://www.rch.org.au/clinicalguide/guideline_index/Foreign_body_inhalation/'),
    'EPI': ('Clinical Practice Guideline: Nosebleed (Epistaxis)', 'https://journals.sagepub.com/doi/10.1177/0194599819890327'),
    'UBC': ('Pediatric Neck Mass, UBC Learn Pediatrics', 'https://learn.pediatrics.ubc.ca/body-systems/general-pediatrics/pediatric-neck-mass'),
    'NECK': ('The Adult Neck Mass, AAFP 2002', 'https://www.aafp.org/pubs/afp/issues/2002/0901/p831.html'),
    'WARTHIN': ('Parotid gland neoplasms in a veteran population (PMC8486690)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC8486690'),
    'FREY': ('Auriculotemporal Syndrome (Frey Syndrome) (PMC5457802)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5457802'),
    'LARYNG': ('Laryngitis, MSD Manual', 'https://www.msdmanuals.com/professional/ear,-nose,-and-throat-disorders/laryngeal-disorders/laryngitis'),
    'BCC': ('Morpheaform Basal Cell Carcinoma: A Systematic Review (PMC10670319)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC10670319'),
    'GRAD': ('Gradenigo Syndrome, EyeWiki', 'https://eyewiki.org/Gradenigo_Syndrome'),
    'MENIERE': ("Ménière's Disease, Geeky Medics", 'https://geekymedics.com/menieres-disease/'),
    'FISTULA': ('Labyrinthine fistula in cholesteatoma (PMC8039292)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC8039292'),
    'CMAJ': ('Labyrinthine fistula with cholesteatoma, CMAJ 2019', 'https://www.cmaj.ca/content/191/4/E104'),
    'ATRESIA': ('Congenital aural atresia (PMC3312153)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC3312153'),
    'ATRESIA2': ('Current Treatments for Congenital Aural Atresia (PMC7575916)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC7575916'),
    'ANSD': ('Auditory Neuropathy Spectrum Disorder in Pediatric Population (PMC4899353)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC4899353'),
    'TYMP': ('Issues in the audiological assessment of otosclerosis', 'https://www.actaitalica.it/article/view/1337'),
    'TEMP': ('Temporal Bone Fractures, MSD Manual', 'https://www.msdmanuals.com/professional/injuries-poisoning/facial-trauma/temporal-bone-fractures'),
    'CHOL': ('Cholesteatoma Pearls (PMC6081285)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC6081285'),
    'ASHA': ('Guidelines for the Audiologic Assessment of Children From Birth to 5 Years, ASHA', 'https://www.infanthearing.org/coordinator_toolkit/section3/10_asha_guidelines.pdf'),
    'VPI': ('Velopharyngeal insufficiency after cleft palate repair (PMC8371190)', 'https://pmc.ncbi.nlm.nih.gov/articles/PMC8371190'),
}


def section(label, value, tone='info'):
    return {'label': label, 'value': value, 'tone': tone}


def values(body, label):
    return re.findall(r'^' + re.escape(label) + r': (.+)$', body, re.M)


def booklet_reference(raw):
    if raw == 'ندارد':
        return NOT_IN_BOOKLETS
    lines = []
    for item in raw.split(' ؛ '):
        session, pages = (part.strip() for part in item.split('|'))
        topic, professor = SESSIONS[session]
        lines.append(f'جلسه شماره {session} ({topic}) - استاد {professor}، صفحه {pages}')
    return '\n'.join(lines)


def mark_and_match(mark, options, key):
    if mark == 'ندارد':
        return 'در عکس گزینه‌ای علامت نخورده بود.', 'کلیدی برای مقایسه وجود نداشت.', 'info'
    if mark == 'تشریحی':
        return 'سؤال اصلی تشریحی بود؛ گزینه‌ها طراحی شده‌اند.', 'پاسخ تشریحی کامل در توضیح آمده است.', 'info'
    index = LETTERS.index(mark)
    marked = f'{mark}) {options[index]}'
    if index == key:
        return marked, 'پاسخ مستقل با علامت عکس یکی است.', 'success'
    return marked, 'پاسخ مستقل با علامت عکس فرق دارد؛ دلیل در توضیح آمده است.', 'warning'


def parse_blocks():
    """Yield the raw fields of every question; the answer-booklet files are built from these too."""
    blocks = re.split(r'^سؤال (\d+) \| (.+)$', SOURCE.read_text(encoding='utf-8'), flags=re.M)
    group = ''
    for number, topic, body in zip(blocks[1::3], blocks[2::3], blocks[3::3]):
        stem, rest = re.split(r'^(?=الف\) )', body, maxsplit=1, flags=re.M)
        options = re.findall(r'^(الف|ب|ج|د)\) (.+)$', rest, re.M)
        assert [label for label, _ in options] == LETTERS, number
        group = (values(rest, 'بخش') or [group])[0]
        (answer,), (mark,), (reference,), (explanation,) = (
            values(rest, label) for label in ('پاسخ', 'علامت', 'منبع', 'توضیح')
        )
        review = values(rest, 'مرور')
        assert len(review) >= 2, number
        yield {
            'number': int(number),
            'topic': topic,
            'group': group,
            'question': stem.strip(),
            'options': [text for _, text in options],
            'key': LETTERS.index(answer),
            'mark': mark,
            'reference': booklet_reference(reference),
            'external': [EXTERNAL[code] for code in values(rest, 'خارجی')],
            'photo': values(rest, 'متن عکس'),
            'explanation': explanation,
            'rationales': [values(rest, 'تحلیل ' + letter)[0] for letter in LETTERS],
            'notes': values(rest, 'نکته'),
            'review': review,
        }


def convert(raw):
    key = raw['key']
    options = raw['options']
    marked, match, tone = mark_and_match(raw['mark'], options, key)
    reference = '\n'.join(
        [raw['reference'], *(f'منبع خارج از جزوه: {title}: {url}' for title, url in raw['external'])]
    )
    return {
        'number': raw['number'],
        'topic': raw['topic'],
        'question': raw['question'],
        'options': options,
        'correctIndex': key,
        'answerMeta': [
            section('پاسخ', f'{LETTERS[key]}) {options[key]}', 'success'),
            section('گزینهٔ علامت‌خورده در عکس', marked),
            section('نتیجهٔ تطبیق', match, tone),
            {**section('منبع و استناد', reference), 'wide': True},
        ],
        'answerSections': [
            section('پاسخ تشریحی', raw['explanation']),
            *(section('وضعیت متن در عکس', note, 'warning') for note in raw['photo']),
            *(section('نکته و محدودیت پاسخ', note, 'warning') for note in raw['notes']),
            section('مرور آموزشی مبحث', '\n'.join('• ' + item for item in raw['review'])),
        ],
        'optionRationales': raw['rationales'],
        'explanation': raw['explanation'],
        'reference': reference,
    }


def build():
    questions = [convert(raw) for raw in parse_blocks()]
    assert [q['number'] for q in questions] == list(range(1, len(questions) + 1)) and questions
    return {SLUG: questions}


def render(payload):
    return (
        '<?php\ndeclare(strict_types=1);\n\n'
        '// Generated by scripts/build_ent_class_group_data.py; do not edit directly.\n'
        'function dent_exams_ent_class_group_source(): array\n{\n'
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
        assert OUTPUT.read_text(encoding='utf-8') == output, 'generated ENT class-group data is stale'
    else:
        OUTPUT.write_text(output, encoding='utf-8')
    print('PASS: ' + str({slug: len(questions) for slug, questions in payload.items()}))

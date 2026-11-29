#!/usr/bin/env python3
"""Reproduce the second owner-supplied orthodontics question set."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'scripts/data/orthodontics_final_24_source.txt'
OUTPUT = ROOT / 'public_html/api/exams_orthodontics_final_sample_questions.php'
KEY = [3,4,3,4,3,1,2,1,1,1,3,3,1,4,1,3,2,2,None,1,1,4,1,2]
UNSCORED = {8,10,16,19}
TOPICS = ['معاینات کلینیکی','رشد و بلوغ','معاینات کلینیکی','زیبایی دندان‌ها','طبقه‌بندی مال‌اکلوژن','معاینات کلینیکی','سفالومتری','سفالومتری','سفالومتری','رشد و تکامل صورت','رادیوگرافی','سفالومتری','سفالومتری','سفالومتری','سفالومتری','فتوگرافی','رشد و بلوغ','رشد و بلوغ','تکامل اکلوژن','اتیولوژی مال‌اکلوژن','اتیولوژی مال‌اکلوژن','رشد و تکامل صورت','رشد و تکامل صورت','اتیولوژی مال‌اکلوژن']

def field(block, label, optional=False):
    m = re.search(r'^'+re.escape(label)+r'\s*(.+)$', block, re.M)
    if not m and not optional:
        raise ValueError('Missing '+label)
    return m.group(1).strip() if m else ''

def build(source):
    result = []
    for block in re.split(r'(?m)^={10,}\s*$', source):
        block = block.strip()
        m = re.match(r'^سؤال (\d+) \(صفحه \d+\):\s*([^\n]+)', block)
        if not m:
            continue
        n = int(m[1])
        assert n == len(result)+1
        pre, sep, post = block.partition('پاسخ تشریحی:')
        explanation, sep2, post = post.partition('تحلیل تک‌تک گزینه‌ها:')
        analysis, sep3, review = post.partition('مرور آموزشی مبحث:')
        assert sep and sep2 and sep3 and explanation.strip() and review.strip()
        opts = re.findall(r'^([1-4])\)\s*(.+)$', pre, re.M)
        rats = re.findall(r'^گزینه ([1-4]) — (.+)$', analysis, re.M)
        assert [int(x[0]) for x in opts] == [1,2,3,4]
        assert [int(x[0]) for x in rats] == [1,2,3,4]
        answer = field(pre,'پاسخ مستقل:')
        scan = field(pre,'گزینه علامت زده شده در فایل اسکن شده نمونه سوالات:')
        status = field(pre,'نتیجه تطبیق:')
        reference = field(pre,'منبع و رفرنس:')
        note = field(pre,'یادداشت استخراج:',True)
        expected = KEY[n-1]
        if expected is not None:
            assert int(re.match(r'[۱-۴]',answer)[0].translate(str.maketrans('۱۲۳۴','1234'))) == expected
        else:
            assert 'تعیین نشد' in answer
        scan_idx = int(re.match(r'گزینه ([1-4])',scan)[1])
        assert (expected != scan_idx) == (n in {17,19})
        caution = n in {4,6,8,10,14,16,17,19,20} or 'در هیچ یک' in reference
        sections = [
            {'label':'پاسخ تشریحی','value':explanation.strip(),'tone':'info'},
            {'label':'مرور آموزشی','value':review.strip(),'tone':'info'},
        ]
        if note:
            sections.append({'label':'یادداشت استخراج','value':note,'tone':'warning'})
        if n in {8,10,16}:
            sections.append({'label':'محدودیت تصویر','value':'تصویر اصلی در فایل متنی تحویلی وجود ندارد؛ این سؤال برای مرور آموزشی نمایش داده می‌شود و در نمره محاسبه نمی‌شود.','tone':'warning'})
        if n == 19:
            sections.append({'label':'محدودیت کلید','value':'پاسخ یکتای قابل اتکا تعیین نشده؛ سؤال در نمره محاسبه نمی‌شود.','tone':'warning'})
        result.append({'number':n,'topic':TOPICS[n-1],'question':m[2],
            'options':[x[1] for x in opts],'correctIndex':None if n in UNSCORED else expected-1,
            'answerMeta':[
                {'label':'گزینهٔ علامت‌خورده در اسکن','value':scan,'tone':'info'},
                {'label':'پاسخ بررسی مستقل','value':answer,'tone':'warning' if caution else 'success'},
                {'label':'تطبیق با اسکن','value':status,'tone':'warning' if caution else 'info'},
                {'label':'منبع و استناد','value':reference,'tone':'info','wide':True},
            ],'answerSections':sections,'optionRationales':[x[1] for x in rats],
            'explanation':explanation.strip(),'reference':reference})
    assert len(result)==24
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    data=build(SOURCE.read_text(encoding='utf-8-sig'))
    out="<?php\ndeclare(strict_types=1);\n\n// Generated from the owner-provided transcript. Do not edit directly.\nfunction dent_exams_orthodontics_final_sample_source(): array\n{\n    return json_decode(<<<'QUESTION_JSON'\n"+json.dumps(data,ensure_ascii=False,indent=2)+"\nQUESTION_JSON, true, 512, JSON_THROW_ON_ERROR);\n}\n"
    if args.check:
        assert OUTPUT.read_text(encoding='utf-8')==out
    else:
        OUTPUT.write_text(out,encoding='utf-8')
    print('PASS: 24 questions, 96 rationales; images unavailable and Q19 unscored; Q17 independent key')

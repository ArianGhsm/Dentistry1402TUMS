#!/usr/bin/env python3
"""Build the three Endodontics I sets from the supplied source transcripts."""
import argparse
import json
import re
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'scripts/data'
OUTPUT=ROOT/'public_html/api/exams_endo1_sample_questions.php'
def section(label,value,tone='info'):
    return {'label':label,'value':value,'tone':tone}
def field(text,label,optional=False):
    m=re.search(r'^'+re.escape(label)+r'[ \t]*(.+)$',text,re.M)
    if not m and not optional: raise ValueError(label)
    return m[1].strip() if m else ''
def mcq(name,expected,unscored):
    source=(DATA/name).read_text(encoding='utf-8-sig')
    blocks=re.split(r'(?m)^سؤال (\d+)\.\s*',source)
    result=[]
    for n,body in zip(blocks[1::2],blocks[2::2]):
        n=int(n)
        body=re.split(r'(?m)^─{5,}',body)[0].strip()
        head,sep,tail=body.partition('گزینه علامت زده شده در فایل اسکن شده نمونه سوالات:')
        assert sep
        opts=list(re.finditer(r'(?m)^([1-4])\)[ \t]*(.+)$',head))
        assert [int(m[1]) for m in opts]==[1,2,3,4],n
        stem=head[:opts[0].start()].strip()
        options=[m[2].strip() for m in opts]
        assert stem and all(options)
        scan=field(body,'پاسخ علامت‌خورده/کلید فایل:')
        answer=field(body,'پاسخ مستقل:')
        status=field(body,'نتیجه تطبیق:')
        note=field(body,'نکته:',True)
        ref=field(body,'منبع پاسخ:')
        original_ref=field(body,'منبع درج‌شده در تصویر سؤال:',True)
        if original_ref: ref+=' \nمنبع درج‌شده در تصویر: '+original_ref
        no_source='در هیچ یک از جزوه‌ها یا فایل‌های موجود پاسخ این سؤال یافت نشد.'
        if no_source in body: ref+='\n'+no_source
        pre,sep,analysis=body.partition('تحلیل تک‌تک گزینه‌ها:')
        analysis,sep2,review=analysis.partition('مرور آموزشی مبحث:')
        assert sep and sep2 and review.strip(),n
        rats=re.findall(r'(?m)^گزینه ([1-4]):[ \t]*(.+)$',analysis)
        assert [int(r[0]) for r in rats]==[1,2,3,4],n
        key=int(re.match(r'([1-4])\)',answer)[1])-1
        warn=bool(note) or 'اختلاف' in status or no_source in body
        sections=[section('پاسخ تشریحی',rats[key][1]),section('مرور آموزشی مبحث',review.strip())]
        if note: sections.append(section('نکته و محدودیت پاسخ',note,'warning'))
        if n in unscored: sections.append(section('وضعیت نمره‌دهی','به‌دلیل ابهام صورت سؤال، کلید یا نقص متن اسکن، این سؤال فقط برای مرور آموزشی است و در نمره لحاظ نمی‌شود.','warning'))
        topic=next((v for pattern,v in [('دشواری','طرح درمان و دشواری'),('مروی','بی‌حسی موضعی'),('نوری','ملاحظات سیستمیک'),('دارودرمانی','دارودرمانی'),('غبرائی','اورژانس‌های اندودانتیکس'),('شکوهی‌نژاد','موفقیت و شکست درمان'),('شست‌وشو','شست‌وشوی کانال'),('پرکردن','پرکردن کانال'),('سیلر','مواد اندودانتیک')] if pattern in ref),'اندودانتیکس')
        result.append({'number':len(result)+1,'topic':topic,'question':stem,'options':options,'correctIndex':None if n in unscored else key,'answerMeta':[section('شماره در فایل اصلی',str(n).translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹'))),section('گزینهٔ علامت‌خورده در اسکن',scan),section('پاسخ بررسی مستقل',answer,'warning' if warn else 'success'),section('تطبیق با اسکن',status,'warning' if 'اختلاف' in status else 'info'),dict(section('منبع و استناد',ref),wide=True)],'answerSections':sections,'optionRationales':[r[1] for r in rats],'explanation':rats[key][1],'reference':ref})
    assert [int(x) for x in blocks[1::2]]==expected
    return result
def reconstructed():
    source=(DATA/'endo1_reconstructed_source.txt').read_text(encoding='utf-8-sig')
    appendix=source.split('فهرست منابع جزوات و کلاس‌ها',1)[1]
    chunks=re.split(r'(?m)^منبع ([۰-۹]+(?:-الف)?):[ \t]*',appendix)
    links={key:re.findall(r'https://[^\s]+',chunk) for key,chunk in zip(chunks[1::2],chunks[2::2])}
    assert len(links)==11 and all(links.values())
    blocks=re.split(r'(?m)^سؤال (\d+)\s*$',source)
    results=[]
    for num,body in zip(blocks[1::2],blocks[2::2]):
        n=int(num)
        body=re.split(r'(?m)^━{5,}',body)[0].strip()
        answer,sep,tail=body.partition('سؤال احتمالی ۱:')
        assert sep
        answer=answer.replace('پاسخ موجود در عکس:','',1).strip()
        q1,sep,q2=tail.partition('سؤال احتمالی ۲:')
        assert sep
        match=re.search(r'(?m)^منبع(?: محتمل)?:',q2)
        assert match
        question2=q2[:match.start()].strip()
        refs=q2[match.start():].strip()
        m=re.search(r'(?m)^قابلیت پاسخ‌دهی(?: از جزوه)?:',refs)
        assert m
        ref=refs[:m.start()].strip()
        # Exact reference numbering in the supplied answer sheet, in question order.
        source_ids=['۱ ۲','۱','۱ ۲','۸','۸','۳','۳','۳','۳','۴','۴','۳ ۴','۴','۴','۶ ۶-الف','۶ ۶-الف','۶-الف','۷','۷ ۵','۷','۹','۹','۹','۵','۵','۵ ۷','۶ ۶-الف ۱۰','۱۰']
        ids=source_ids[n-1].split()
        assert all(key in links for key in ids),n
        ref+='\n'+'\n'.join(url for key in ids for url in links[key])
        status=refs[m.start():].strip()
        stem='صورت احتمالی اول: '+q1.strip()+'\n\nصورت احتمالی دوم: '+question2
        if n==27:
            scenarios=[re.sub(r' طرح درمان انتخابی: [ABC]\.$','',line) for line in answer.splitlines() if re.match(r'^حالت [۱-۵]:',line)]
            assert len(scenarios)==5
            stem='جدول طرح درمان: A: درمان مجدد ریشه؛ B: فالواپ؛ C: معاینه و تست تکمیلی.\n'+'\n'.join(scenarios)+'\n\n'+stem
        results.append({'number':n,'topic':'بازسازی از پاسخنامه','question':stem,'options':[],'correctIndex':None,'answerSummary':answer,'answerCardLabel':'پاسخ ثبت‌شده در پاسخنامه (نه کلید علمی قطعی)','answerMeta':[section('نوع سؤال','بازسازی احتمالی؛ صورت و گزینه‌های اصلی در دسترس نیستند.','warning')],'answerSections':[section('تطبیق با جزوات و نکات علمی',status,'warning' if any(x in status for x in ['مغایرت','جزئی','تأییدنشده','تاریخی']) else 'info')],'explanation':status,'reference':ref})
    assert [x['number'] for x in results]==list(range(1,29))
    return results
def build():
    return {'midterm-18':mcq('endo1_midterm_source.txt',list(range(1,19)),{1,8,13}),'final-13':mcq('endo1_final_source.txt',[1,2]+list(range(4,15)),{5,6,7}),'reconstructed-28':reconstructed()}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');a=p.parse_args()
    payload=build()
    out="<?php\ndeclare(strict_types=1);\n\n// Generated from supplied transcripts; do not edit directly.\nfunction dent_exams_endo1_sample_source(): array\n{\n    return json_decode(<<<'QUESTION_JSON'\n"+json.dumps(payload,ensure_ascii=False,indent=2)+"\nQUESTION_JSON, true, 512, JSON_THROW_ON_ERROR);\n}\n"
    if a.check: assert OUTPUT.read_text(encoding='utf-8')==out
    else: OUTPUT.write_text(out,encoding='utf-8')
    print('PASS: '+str({k:len(v) for k,v in payload.items()}))

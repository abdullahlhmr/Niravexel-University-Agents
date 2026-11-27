"""Student-facing timetable preferences backed by real local section tools."""
import re
import json

from core import enrollment as e, sections
from .schedule_edits import normalize, course_matches, clean_course
from .student_offices import registration_summary


def respond(message, chat_id, sid, ar):
    text = normalize(message)
    db = e._init()
    key = (sid, chat_id, e._period(sid))
    if text in {'الغاء المواعيد', 'الغي المواعيد'}:
        with db:
            db.execute('DELETE FROM section_dialogues WHERE student_id=? AND chat_id=? AND period=?', key)
            db.execute("UPDATE section_requests SET status='cancelled' WHERE student_id=? AND chat_id=? AND period=? AND status='pending'", key)
        return 'اتلغى طلب المواعيد المعلّق؛ جدولك زي ما هو.'
    confirm = re.fullmatch(r'(?:اكد المواعيد|confirm times)\s+([a-f0-9]{10})', text)
    if confirm:
        changed = sections.confirm(chat_id, sid, confirm[1])
        return ('تم تعديل المواعيد.' if changed else 'طلب المواعيد ده اتنفّذ قبل كده.') + '\n\n' + registration_summary({'table': e.timetable(sid)}, ar)
    if text in {'اكد المواعيد', 'confirm times'}:
        return 'انسخ أمر «أكد المواعيد» ورقم الطلب من المراجعة؛ لم يتغير جدولك.'
    prefix = r'(?:(?:انا|لو سمحت|عايز|عاوزه|عاوز|ممكن)\s+)*'
    free = re.fullmatch(prefix + r'(?:خلي\s+)?(الاحد|الاثنين|الاتنين|الثلاثاء|التلات|الاربعاء|الاربع|الخميس)\s+(?:فاضي|اجازه|من غير محاضرات)', text)
    late = re.fullmatch(prefix + r'(?:اخر|انقل|غير ميعاد)\s+(.+?)\s+(?:لوقت متاخر|لميعاد متاخر|متاخر)', text)
    view = re.fullmatch(r'(?:اعرض\s+)?(?:شعب|الشعب|شعب ماده|مواعيد|غير ميعاد)\s+(.+)', text)
    select = re.fullmatch(prefix + r'(?:انقل|حول)\s+(.+?)\s+(?:للشعبه|لشعبه|شعبه)\s+(s?[1-8])', text)
    setup = text in {'جهز مواعيد جدولي', 'ظبط مواعيد جدولي', 'جهز جدول بمواعيد'}
    if not any((free, late, view, select, setup)):
        pending = db.execute('SELECT template,choices FROM section_dialogues WHERE student_id=? AND chat_id=? AND period=?', key).fetchone()
        if pending:
            codes = json.loads(pending[1])
            pool = [c for c in e.timetable(sid)['courses'] if c['code'] in codes]
            answer = re.sub(r'^(?:اختار رقم|اختار|رقم|قصدي)\s+', '', text)
            ordinal = {'الاول': 1, 'الاولي': 1, 'التانيه': 2, 'الثانيه': 2, 'التالته': 3}.get(answer)
            if re.fullmatch(r'\d{1,2}', answer):
                ordinal = int(answer)
            if ordinal is not None:
                if not 1 <= ordinal <= len(codes):
                    return 'اختار رقمًا من قائمة المواد أو اكتب كود المادة.'
                answer = codes[ordinal - 1]
            exact, _ = course_matches(clean_course(answer), pool)
            if len(exact) == 1:
                with db:
                    db.execute('DELETE FROM section_dialogues WHERE student_id=? AND chat_id=? AND period=?', key)
                return respond(pending[0].format(code=exact[0]['code']), chat_id, sid, ar)
            if text in {'تمام', 'ايوه', 'ماشي'}:
                return 'حدد المادة بالاسم أو الكود أو رقم الاختيار؛ لم يتغير الجدول.'
        return None
    with db:
        db.execute('DELETE FROM section_dialogues WHERE student_id=? AND chat_id=? AND period=?', key)
    table = e.timetable(sid)['courses']
    if not table:
        return 'جدولك فاضي؛ سجّل مواد الأول عشان نختار الشُعب والمواعيد.'
    kwargs = {}
    if free:
        days = {'الاحد': 0, 'الاثنين': 1, 'الاتنين': 1, 'الثلاثاء': 2, 'التلات': 2,
                'الاربعاء': 3, 'الاربع': 3, 'الخميس': 4}
        kwargs['avoid_day'] = days[free[1]]
    if late or view or select:
        query = clean_course((late or view or select)[1])
        exact, suggestions = course_matches(query, table)
        if len(exact) != 1:
            choices = suggestions or table
            template = ('انقل {code} لوقت متأخر' if late else 'اعرض شعب {code}' if view else
                        'انقل {code} لشعبة ' + select[2])
            with db:
                db.execute('INSERT OR REPLACE INTO section_dialogues VALUES(?,?,?,?,?)', (*key, template, json.dumps([c['code'] for c in choices])))
            return ('أنهي مادة؟ اكتب الاسم أو الكود أو رقم الاختيار. للإلغاء اكتب «إلغاء المواعيد».\n\n' +
                    '\n'.join(f"{i}. {c['code']} — {c['name']}" for i, c in enumerate(choices, 1)))
        code = exact[0]['code']
        if view:
            rows = sections.offers(sid, code)
            return f'شُعب {code} — بيانات تجريبية:\n\n' + '\n\n'.join(
                sections.describe({'section': s}) + f" · متبقي {max(0, s['capacity'] - sections.used(sid, code, s['id']))} مقعد للطالب الحالي\n"
                + f'للمراجعة: «انقل {code} لشعبة {s["id"]}»' for s in rows)
        if late:
            kwargs['later_code'] = code
        if select:
            kwargs['chosen'] = {code: 'S' + select[2].removeprefix('s')}
    ref, before, after = sections.preview(chat_id, sid, **kwargs)
    old = {c['code']: c for c in before}
    changes = [f"**{c['code']} — {c['name']}**\nقبل: {sections.describe(old[c['code']])}\nبعد: {sections.describe(c)}"
               for c in after if old[c['code']] != c]
    return ('مراجعة المواعيد التجريبية — لم يتغير جدولك ولم تُحجز المقاعد بعد.\n\n' + '\n\n'.join(changes)
            + f'\n\nللتنفيذ اكتب `أكد المواعيد {ref}`. للإلغاء: `إلغاء الطلب {ref}`.')

"""Deterministic request tracking and cancellation, scoped to the current student."""
import json
import re

from core import enrollment, history
from .schedule_edits import normalize


def records(chat_id, sid):
    with history._lock:
        db = enrollment._init()
        p = enrollment.get_profile(sid)
        period = enrollment._period(sid)
        rows = []
        for ref, status in db.execute('SELECT ref,status FROM section_requests WHERE student_id=? AND chat_id=? AND period=? ORDER BY rowid DESC LIMIT 20', (sid, chat_id, period)):
            rows.append(dict(kind='sections', ref=ref, status=status, detail='مواعيد وشُعب'))
        for ref, cents, paid, cancelled in db.execute('SELECT ref,cents,paid,cancelled FROM tuition_payments WHERE student_id=? AND year=? AND term=? ORDER BY created DESC LIMIT 20', (sid, p['study_year'], p['term'])):
            rows.append(dict(kind='payment', ref=ref, status='cancelled' if cancelled else 'completed' if paid is not None else 'pending', detail=f'{cents / 100:,.2f} EGP'))
        for ref, status, codes, credits in db.execute('SELECT id,status,course_codes,credits FROM enrollment_plans WHERE student_id=? AND period=? ORDER BY created DESC LIMIT 20', (sid, period)):
            rows.append(dict(kind='registration', ref=ref, status={'draft': 'pending', 'confirmed': 'completed'}.get(status, status), detail=', '.join(json.loads(codes)) + f' · {credits:g} credits'))
        for ref, preview, done, cancelled, request in db.execute('SELECT ref,preview,done,cancelled,request FROM schedule_edits WHERE student_id=? AND chat_id=? AND period=?', (sid, chat_id, period)):
            data = json.loads(request)
            detail = ('− ' + data['remove'] if data.get('remove') else '') + (' + ' + data['add'] if data.get('add') else '')
            rows.append(dict(kind='edit', ref=ref, status='cancelled' if cancelled else 'completed' if done else 'pending' if preview else 'needs_details', detail=detail))
        for ref, done, cancelled, request in db.execute('SELECT ref,done,cancelled,request FROM schedule_edit_history WHERE student_id=? AND chat_id=? AND period=? ORDER BY rowid DESC LIMIT 20', (sid, chat_id, period)):
            data = json.loads(request)
            rows.append(dict(kind='edit', ref=ref, status='cancelled' if cancelled else 'completed' if done else 'superseded',
                             detail=' → '.join(data[k] for k in ('remove', 'add') if data.get(k))))
        return rows


def review_summary(item, chat_id, sid):
    """Render saved previews, never model-generated action instructions."""
    from core.sections import describe
    def courses(rows):
        return '\n'.join(f"{c['code']} — {c['name']} · {c['credits']:g} ساعة\n{describe(c)}" for c in rows)
    with history._lock:
        if item['kind'] == 'registration':
            plan = enrollment.get_plan(item['ref'], sid)
            return f"مراجعة إضافة {len(plan['courses'])} مواد · {plan['credits']:g} ساعة\n" + courses(plan['courses'])
        if item['kind'] == 'edit':
            row = enrollment._init().execute('SELECT preview FROM schedule_edits WHERE ref=? AND student_id=? AND chat_id=?', (item['ref'], sid, chat_id)).fetchone()
            preview = json.loads(row[0])
            text = f"الساعات قبل التعديل {preview['before']:g}، وبعده {preview['after']:g}."
            for key, label in [('old', 'سحب'), ('new', 'إضافة')]:
                if preview[key]:
                    text += '\n' + label + ': ' + courses([preview[key]])
            return text
        if item['kind'] == 'sections':
            row = enrollment._init().execute('SELECT after_json FROM section_requests WHERE ref=? AND student_id=? AND chat_id=?', (item['ref'], sid, chat_id)).fetchone()
            return 'المواعيد بعد التعديل:\n' + courses(json.loads(row[0]))
        return 'سداد المصاريف كاملة مرة واحدة (تجريبي): ' + item['detail']


def display(items, ar):
    if not items:
        return 'مفيش طلبات في الترم الحالي.' if ar else 'No requests in this term.'
    names = {'payment': 'سداد', 'registration': 'تسجيل', 'edit': 'تعديل جدول', 'sections': 'تعديل المواعيد'}
    statuses = {'pending': 'مستني تأكيد', 'completed': 'اتنفّذ', 'cancelled': 'ملغي', 'superseded': 'استُبدل بخطة أحدث', 'needs_details': 'محتاج تحديد المادة'}
    commands = {'payment': ('أكد الدفع', 'confirm payment'), 'registration': ('أكد التسجيل', 'confirm'), 'edit': ('أكد التعديل', 'confirm edit')}
    commands['sections'] = ('أكد المواعيد', 'confirm times')
    lines = ['طلباتك في الترم الحالي:' if ar else 'Your requests for this term:']
    for item in items:
        lines.append(f"- **{names[item['kind']] if ar else item['kind']} · {item['ref']}** — {statuses.get(item['status'], item['status']) if ar else item['status']} · {item['detail']}")
        if item['status'] == 'pending':
            command = commands[item['kind']][0 if ar else 1]
            lines.append(f"  `{command} {item['ref']}`")
    lines.append('للإلغاء اكتب «إلغاء الطلب» وبعدها رقم الطلب. كلمة «تمام» وحدها لا تنفّذ أي عملية.' if ar else
                 'To cancel, type “cancel request REF”. “OK” alone never executes an operation.')
    return '\n'.join(lines)


def respond(message, chat_id, sid, ar, allowed_kinds=None):
    text = normalize(message)
    if text in {'طلباتي', 'اعرض طلباتي', 'متابعه طلباتي', 'حاله الطلب', 'ايه اللي مستني تاكيد', 'ايه اللي اتنفذ', 'my requests', 'request status'}:
        from .workflows import summary
        return '\n\n'.join(s for s in (summary(sid, ar), display(records(chat_id, sid), ar)) if s)
    if text in {'كمل', 'كمل الطلب', 'نفذ', 'نفذ الطلب', 'اكد', 'اكد الطلب', 'continue', 'confirm request'}:
        pending = [r for r in records(chat_id, sid) if r['status'] in ('pending', 'needs_details')]
        return display(pending, ar)
    match = re.fullmatch(r'(?:الغاء الطلب|الغي الطلب|الغي التسجيل|الغاء التسجيل|الغي الدفع|الغاء الدفع|cancel request)(?:\s+([a-f0-9]{10}))?', text)
    if not match and text not in {'خلاص بلاش', 'بلاش', 'الغاء'}:
        return None
    ref = match[1] if match else None
    with history._lock:
        choices = records(chat_id, sid)
        if allowed_kinds is not None:
            choices = [r for r in choices if r['kind'] in allowed_kinds]
        if 'الدفع' in text:
            choices = [r for r in choices if r['kind'] == 'payment']
        elif 'التسجيل' in text:
            choices = [r for r in choices if r['kind'] == 'registration']
        candidates = [r for r in choices if (r['ref'].lower() == ref if ref else r['status'] in ('pending', 'needs_details'))]
        if len(candidates) != 1:
            return ('حدد رقم الطلب اللي عايز تلغيه.\n\n' if ar else 'Specify the request reference to cancel.\n\n') + display(choices, ar)
        item = candidates[0]
        if item['status'] not in ('pending', 'needs_details'):
            return ('الطلب اتنفّذ أو اتلغى قبل كده؛ لم يتم تغيير أي شيء.' if ar else 'Already completed or canceled; nothing changed.')
        with enrollment._init() as db:
            if item['kind'] == 'payment':
                db.execute('UPDATE tuition_payments SET cancelled=1 WHERE ref=? AND student_id=? AND paid IS NULL', (item['ref'], sid))
            elif item['kind'] == 'registration':
                db.execute("UPDATE enrollment_plans SET status='cancelled' WHERE id=? AND student_id=? AND status='draft'", (item['ref'], sid))
            elif item['kind'] == 'sections':
                db.execute("UPDATE section_requests SET status='cancelled' WHERE ref=? AND student_id=? AND chat_id=? AND status='pending'", (item['ref'], sid, chat_id))
            else:
                db.execute('UPDATE schedule_edits SET cancelled=1 WHERE ref=? AND student_id=? AND chat_id=? AND done=0', (item['ref'], sid, chat_id))
        from .workflows import cancel_linked
        cancel_linked(sid, item['ref'])
        return (f"تم إلغاء الطلب {item['ref']}. لم يتغير الرصيد أو الجدول." if ar else f"Request {item['ref']} canceled. Balance and schedule unchanged.")

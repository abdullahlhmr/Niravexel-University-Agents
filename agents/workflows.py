"""Durable pay -> registration review -> confirm workflow, scoped by student/term.

Only explicit reference-bearing confirmations commit operations. Continuation
reconciles saved references with the actual ledger, so retries and restarts do
not repeat payment or silently register courses.
"""
import re
import uuid
import json

from core import enrollment, history, student_services
from .schedule_edits import normalize
from .student_offices import money, registration_summary


def db():
    conn = enrollment._init()
    conn.execute('''CREATE TABLE IF NOT EXISTS student_workflows(
        student_id INTEGER, period TEXT, ref TEXT NOT NULL, state TEXT NOT NULL,
        payment_ref TEXT, plan_ref TEXT, error TEXT,
        PRIMARY KEY(student_id,period))''')
    history._ensure_column(conn, 'student_workflows', 'request_spec', "TEXT NOT NULL DEFAULT '{}'")
    return conn


def current(sid):
    row = db().execute('SELECT ref,state,payment_ref,plan_ref,error,request_spec FROM student_workflows WHERE student_id=? AND period=?',
                       (sid, enrollment._period(sid))).fetchone()
    return dict(zip(('ref', 'state', 'payment_ref', 'plan_ref', 'error', 'request_spec'), row)) if row else None


def update(sid, **fields):
    if set(fields) - {'state', 'payment_ref', 'plan_ref', 'error', 'request_spec'}:
        raise ValueError('Invalid workflow field')
    with db() as conn:
        conn.execute('UPDATE student_workflows SET ' + ','.join(k + '=?' for k in fields) + ' WHERE student_id=? AND period=?',
                     (*fields.values(), sid, enrollment._period(sid)))


DAYS = {'الاحد': 0, 'الاثنين': 1, 'الاتنين': 1, 'الثلاثاء': 2, 'التلات': 2,
        'الاربعاء': 3, 'الاربع': 3, 'الخميس': 4}


def parse_request(message):
    text = normalize(message)
    text = re.sub(r'^لو سمحت\s+', '', text)
    conditional = bool(re.search(r'(?:لو|اذا)\s+(?:انا\s+)?(?:مسدد|دافع)', text))
    text = re.sub(r'(?:و?لو|اذا)\s+(?:انا\s+)?(?:مسدد|دافع)', '', text)
    if re.search(r'\b(?:مش|بلاش|لا|ازاي|كيف|هل|لو|how|not|dont)\b', text):
        return None
    registering = bool(re.search(r'(?:^|\s|و)(?:ا?سجل|تسجيل|register|enroll)\b', text))
    pay = bool(re.search(r'(?:^|\s|و)(?:ا?دفع|ا?سدد|pay)\b', text))
    timing = bool(re.search(r'فاضي|اجازه|مواعيد|محاضرات|متاخر|بدري', text))
    if not registering or not (pay or conditional or timing or 'مصاريف' in text):
        return None
    spec = {'pay': pay and not conditional}
    target = re.search(r'(?:^|\s|و)(?:ا?سجل|register|enroll)\s+(.+)', text)
    if target:
        body = re.split(r'\s+(?:و?خلي|ب?مواعيد|و?محاضرات|و?بعدين|then|and)\b', target[1], maxsplit=1)[0]
        words = set(body.split())
        allowed = {'لي', 'ليا', 'المواد', 'مواد', 'موادي', 'المناسبه', 'المناسب', 'الاجباريه', 'كل', 'المقررات', 'مقررات', 'دلوقتي', 'courses', 'suitable', 'my'}
        if words - allowed:
            spec['clarify'] = 'تقصد تجهيز المواد الإجبارية المناسبة كلها، ولا مواد محددة؟ اكتب «سجل المناسب» مع تفضيل المواعيد، أو اطلب الأكواد المحددة منفصلة.'
    if timing:
        day = re.search(r'(' + '|'.join(DAYS) + r')\s+(?:فاضي|اجازه)', text)
        if day:
            spec['avoid_day'] = DAYS[day[1]]
        elif re.search(r'(?:يوم|اليوم)\s+(?:فاضي|اجازه)', text):
            spec['needs_day'] = True
        if re.search(r'(?:مواعيد|محاضرات).*?متاخر', text):
            spec['min_start'] = 14 * 60
        if not any(k in spec for k in ('avoid_day', 'needs_day', 'min_start')):
            spec['clarify'] = 'حدد تفضيل المواعيد: مثل «سجل المناسب وخلي الخميس فاضي» أو «سجل المناسب بمواعيد متأخرة» (من ٢ ظهرًا).'
        if len({DAYS[d] for d in DAYS if re.search(r'\b' + d + r'\b', text)}) > 1 or 'بدري' in text:
            spec['clarify'] = 'حدد تفضيلًا مدعومًا: يوم واحد فاضي، أو مواعيد متأخرة من ٢ ظهرًا. لم يتم إنشاء دفع أو تسجيل.'
    if re.search(r'\b[a-z]{2,8}\d+\b|\b(?:احذف|اسحب|بدل|شيل)\b', text):
        spec['clarify'] = 'الطلب المركب الحالي يجهّز المواد الإجبارية المناسبة. لتحديد مواد بعينها أو سحبها، اطلب العملية منفصلة بأكواد المواد.'
    return spec


def is_start(message):
    return parse_request(message) is not None


def summary(sid, ar=True):
    with history._lock:
        flow = current(sid)
        if not flow:
            return ''
        states = {'payment': 'مستني تأكيد الدفع؛ بعدها هجهز خطة التسجيل',
                  'planning': 'السداد متراجع؛ باقي تجهيز خطة التسجيل — اكتب «كمل»',
                  'registration': 'مستني تأكيد خطة التسجيل', 'completed': 'اكتمل الدفع والتسجيل',
                  'cancelled': 'توقف الطلب؛ العمليات المنفذة سابقًا لم تُلغَ',
                  'blocked': 'التسجيل محتاج مراجعة: ' + (flow['error'] or '')}
        return (f"الطلب المركّب {flow['ref']}: {states[flow['state']]}" if ar else
                f"Combined request {flow['ref']}: {flow['state']}. " + (flow['error'] or ''))


def cancel_linked(sid, reference):
    """Called after cancellation of one of the underlying pending requests."""
    flow = current(sid)
    if flow and reference.lower() in {(flow['payment_ref'] or '').lower(), (flow['plan_ref'] or '').lower()}:
        if flow['state'] not in ('completed', 'cancelled'):
            update(sid, state='cancelled')


def advance(sid, ar):
    from .tool_runner import render
    flow = current(sid)
    spec = json.loads(flow['request_spec'])
    if flow['state'] in ('cancelled', 'completed'):
        return summary(sid, ar) + ('\n\n' + registration_summary({'table': enrollment.timetable(sid)}, ar) if flow['state'] == 'completed' else '')
    if spec.get('needs_day'):
        return 'أنهي يوم عايزه فاضي؟ الأحد، الاثنين، الثلاثاء، الأربعاء، ولا الخميس؟ لم يتم تنفيذ دفع أو تسجيل.'
    if flow['payment_ref']:
        payment = db().execute('SELECT paid,cancelled FROM tuition_payments WHERE ref=? AND student_id=?', (flow['payment_ref'], sid)).fetchone()
        if not payment or payment[1]:
            update(sid, state='cancelled')
            return summary(sid, ar)
    account = student_services.balance(sid)
    if account['due']:
        if not spec.get('pay', True):
            update(sid, state='blocked', error='المصاريف غير مسدّدة')
            return (f"راجعت المصاريف: المتبقي {money(account['due'])} جنيه تجريبي. شرط السداد غير متحقق، لذلك لم أسجل مواد ولم أبدأ دفعًا. لو عايز تسدد اكتب «ادفع المصاريف»، وبعد تأكيد الدفع اكتب «كمل». تفضيلات المواعيد محفوظة.")
        ref, cents = student_services.payment_preview(sid, None)
        update(sid, state='payment', payment_ref=ref, error=None)
        return (f"خطوة ١/٣: مراجعة سداد {money(cents)} جنيه تجريبي. بعد تأكيد الدفع هجهّز خطة التسجيل تلقائيًا، وهتحتاج تأكيدًا منفصلًا. اكتب `أكد الدفع {ref}`." if ar else
                f"Step 1/3: review EGP {money(cents)} payment. Confirmation prepares a registration preview requiring separate approval. Type `confirm payment {ref}`.")
    if flow['plan_ref']:
        plan = enrollment.get_plan(flow['plan_ref'], sid)
        if not plan or plan['status'] not in ('draft', 'confirmed'):
            update(sid, state='cancelled')
            return summary(sid, ar)
        if plan['status'] == 'confirmed':
            update(sid, state='completed', error=None)
            return ('خطوة ٣/٣: اكتمل الطلب. ده جدولك الحالي المحفوظ:\n\n' if ar else 'Step 3/3: completed. Your saved schedule:\n\n') + registration_summary({'table': enrollment.timetable(sid)}, ar)
    else:
        marker = 'workflow:' + flow['ref']
        # Recover a preview created just before an interrupted state update.
        row = db().execute('SELECT id FROM enrollment_plans WHERE student_id=? AND period=? AND note=? ORDER BY created DESC LIMIT 1',
                           (sid, enrollment._period(sid), marker)).fetchone()
        if row:
            update(sid, plan_ref=row[0], state='registration')
            return advance(sid, ar)
        update(sid, state='planning')
        try:
            plan = enrollment.prepare_required(sid, note=marker, preferences={k: spec[k] for k in ('avoid_day', 'min_start') if k in spec})
        except ValueError as exc:
            update(sid, state='blocked', error=str(exc))
            from .course_advice import explain
            return ('الدفع مسدّد، لكن لم أسجّل أي مواد. ' if ar else 'Tuition is paid, but no courses were registered. ') + explain(sid, exc, ar=ar) + (
                '\nاكتب «اعرض المواد المتاحة» لمعرفة المتطلبات، وبعد مراجعتها اكتب «كمل».' if ar else '\nReview available courses, then type “continue”.')
    update(sid, state='registration', plan_ref=plan['id'], error=None)
    preference = ('اليوم المطلوب فاضي: ' + next(k for k, v in DAYS.items() if v == spec['avoid_day']) + '.\n' if 'avoid_day' in spec else '')
    if 'min_start' in spec:
        preference += 'المواعيد من ٢ ظهرًا أو بعده.\n'
    return ('خطوة ٢/٣: السداد مسدّد. راجعت المواد والساعات والمقاعد والتعارض. باقي تأكيد خطة التسجيل.\n\n' if ar else 'Step 2/3: paid. Review and confirm registration.\n\n') + preference + render('prepare_registration', plan, ar)


def respond(message, chat_id, sid, ar):
    text = normalize(message)
    with history._lock:
        flow = current(sid)
        spec = parse_request(message)
        if spec is not None:
            if spec.get('clarify'):
                return spec['clarify']
            if not flow or flow['state'] == 'cancelled' or json.loads(flow['request_spec']) != spec:
                with db() as conn:
                    if flow:
                        conn.execute("UPDATE enrollment_plans SET status='cancelled' WHERE id=? AND student_id=? AND status='draft'", (flow['plan_ref'], sid))
                        conn.execute('UPDATE tuition_payments SET cancelled=1 WHERE ref=? AND student_id=? AND paid IS NULL', (flow['payment_ref'], sid))
                    conn.execute('INSERT OR REPLACE INTO student_workflows(student_id,period,ref,state,request_spec) VALUES(?,?,?,?,?)',
                                 (sid, enrollment._period(sid), uuid.uuid4().hex[:10], 'planning', json.dumps(spec)))
            return advance(sid, ar)
        if not flow:
            return None
        spec = json.loads(flow['request_spec'])
        if spec.get('needs_day') and flow['state'] not in ('cancelled', 'completed'):
            answer = re.sub(r'^(?:يوم|خلي|عايز)\s+', '', text)
            answer = re.sub(r'\s+(?:فاضي|اجازه)$', '', answer)
            if answer in DAYS:
                spec.pop('needs_day')
                spec['avoid_day'] = DAYS[answer]
                update(sid, request_spec=json.dumps(spec))
                return advance(sid, ar)
        if text in {'كمل', 'كمل الطلب', 'استكمل', 'استكمل الطلب', 'continue', 'resume request'}:
            return advance(sid, ar)
        if text in {'الغي الطلب المركب', 'الغاء الطلب المركب', 'cancel combined request'}:
            if flow['state'] == 'completed':
                return summary(sid, ar)
            with db() as conn:
                conn.execute('UPDATE tuition_payments SET cancelled=1 WHERE ref=? AND student_id=? AND paid IS NULL', (flow['payment_ref'], sid))
                conn.execute("UPDATE enrollment_plans SET status='cancelled' WHERE id=? AND student_id=? AND status='draft'", (flow['plan_ref'], sid))
            update(sid, state='cancelled')
            return summary(sid, ar)
        payment = re.fullmatch(r'(?:اكد الدفع|تاكيد الدفع|confirm payment)\s+([a-f0-9]{10})', text)
        registration = re.fullmatch(r'(?:اكد التسجيل|تاكيد التسجيل|confirm)\s+([a-f0-9]{10})', text)
        if payment and payment[1].upper() == flow['payment_ref'] and flow['state'] not in ('cancelled', 'completed'):
            result = student_services.confirm_payment(sid, payment[1])
            receipt = f"PAY-{payment[1].upper()} · {money(result['cents'])} EGP\n\n"
            return receipt + advance(sid, ar)
        if registration and registration[1] == flow['plan_ref'] and flow['state'] not in ('cancelled', 'completed'):
            enrollment.confirm_plan(registration[1], sid)
            return advance(sid, ar)
    return None

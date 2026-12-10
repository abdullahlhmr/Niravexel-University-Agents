"""Fictional cohort sections; previews never reserve seats or change registrations."""
import copy
import json
import uuid

from . import curriculum

DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']


def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS course_sections(
        period TEXT, code TEXT, id TEXT, meetings TEXT NOT NULL,
        capacity INTEGER NOT NULL CHECK(capacity >= 0), active INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY(period,code,id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS section_requests(
        ref TEXT PRIMARY KEY, student_id INTEGER, chat_id TEXT, period TEXT,
        before_json TEXT, after_json TEXT, status TEXT NOT NULL)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS section_dialogues(
        student_id INTEGER, chat_id TEXT, period TEXT, template TEXT, choices TEXT,
        PRIMARY KEY(student_id,chat_id,period))''')


def offers(sid, code):
    from . import enrollment as e
    db, period = e._init(), e._period(sid)
    if code not in curriculum.COURSES:
        return []
    plan = e.active_semester(sid)
    sequence = plan['required'] + plan['options']
    if code not in sequence:
        return []
    # Elective alternatives occupy one timetable position. All timings are
    # synthetic, and rooms are unique to a cohort/course/section.
    index = min(sequence.index(code), len(plan['required']))
    if not db.execute('SELECT 1 FROM course_sections WHERE period=? AND code=?', (period, code)).fetchone():
        own_transaction = not db.in_transaction
        for n in range(8):
            day = (index % 5 + (n // 2) % 2) % 5
            start = 9 * 60 + (index // 5) * 180 + (n // 4) * 300
            room = f'{period}-{code}-{n + 1}'
            meetings = [dict(day=day, start=start, end=start + 120, kind='محاضرة', room='L-' + room),
                        dict(day=day, start=start + 120, end=start + 180, kind='سكشن', room='T-' + room)]
            db.execute('INSERT OR IGNORE INTO course_sections VALUES(?,?,?,?,100,1)',
                       (period, code, f'S{n + 1}', json.dumps(meetings)))
        if own_transaction:
            db.commit()
    return [dict(id=r[0], meetings=json.loads(r[1]), capacity=r[2]) for r in db.execute(
        'SELECT id,meetings,capacity FROM course_sections WHERE period=? AND code=? AND active=1 ORDER BY id', (period, code))]


def used(sid, code, section_id):
    from . import enrollment as e
    rows = e._init().execute('''SELECT course_snapshot FROM student_registrations
        WHERE period=? AND code=? AND withdrawn=0 AND student_id<>?''', (e._period(sid), code, sid))
    return sum(json.loads(row[0]).get('section', {}).get('id') == section_id for row in rows)


def clashes(left, right):
    return any(a['day'] == b['day'] and a['start'] < b['end'] and b['start'] < a['end']
               for a in left for b in right)


def assign(sid, courses, remaining=(), fixed=None, avoid_day=None, later=None, min_start=None):
    """Bounded backtracking across available seats and real time intervals.

    fixed pins reviewed section IDs on confirmation. `later` maps course codes
    to their old earliest start; every replacement must be strictly later.
    """
    from . import enrollment as e
    fixed, later = fixed or {}, later or {}
    result = copy.deepcopy(courses)
    occupied = [m for c in remaining for m in c.get('section', {}).get('meetings', [])]
    if any((avoid_day is not None and m['day'] == avoid_day) or
           (min_start is not None and m['start'] < min_start) for m in occupied):
        raise ValueError('المواعيد المسجلة حاليًا لا تحقق التفضيل. عدّل مواعيد جدولك أولًا؛ لم أسجل مواد جديدة.')
    candidates = []
    for course in result:
        if course['code'] not in curriculum.COURSES or (course.get('schedule') and not course.get('section')):
            candidates.append([None])
            continue
        choices = offers(sid, course['code'])
        old = course.get('section', {}).get('id')
        choices.sort(key=lambda s: s['id'] != old)
        choices = [s for s in choices if
                   (course['code'] not in fixed or s['id'] == fixed[course['code']]) and
                   used(sid, course['code'], s['id']) < s['capacity'] and
                   (avoid_day is None or all(m['day'] != avoid_day for m in s['meetings'])) and
                   (min_start is None or all(m['start'] >= min_start for m in s['meetings'])) and
                   (course['code'] not in later or min(m['start'] for m in s['meetings']) > later[course['code']])]
        if not choices:
            raise ValueError(f"{course['code']}: لا توجد شعبة متاحة تحقق الطلب؛ قد تكون المقاعد ممتلئة أو المواعيد غير مناسبة.")
        candidates.append(choices)
    attempts = 0

    def search(index, meetings):
        nonlocal attempts
        attempts += 1
        if attempts > 10000:
            raise ValueError('تعذّر إيجاد جدول ضمن حد البحث. جرّب تغيير مادة واحدة أو تخفيف شرط المواعيد.')
        if index == len(result):
            return True
        for section in candidates[index]:
            slots = section['meetings'] if section else []
            if clashes(meetings, slots):
                continue
            if section:
                result[index]['section'] = section
            if search(index + 1, meetings + slots):
                return True
        return False

    if not search(0, occupied):
        raise ValueError('تعارض مواعيد: لا توجد مجموعة شُعب متاحة تحقق الطلب بدون تعارض.')
    return result


def describe(course):
    section = course.get('section')
    if not section:
        return 'المواعيد لم تُحدد بعد'
    def clock(n):
        return f'{n // 60:02d}:{n % 60:02d}'
    return 'شعبة ' + section['id'] + ' · ' + '؛ '.join(
        f"{m['kind']} {DAYS[m['day']]} {clock(m['start'])}–{clock(m['end'])} · قاعة {m['room']}"
        for m in section['meetings'])


def preview(chat_id, sid, *, avoid_day=None, later_code=None, chosen=None):
    from . import enrollment as e
    with e._lock, e._init() as db:
        db.execute('BEGIN IMMEDIATE')
        e.require_paid(db, sid)
        before = e.timetable(sid)['courses']
        if not before:
            raise ValueError('سجّل مواد الأول؛ جدولك الحالي فاضي.')
        codes = {c['code'] for c in before}
        if later_code and later_code not in codes or chosen and not set(chosen) <= codes:
            raise ValueError('المادة غير مسجلة في جدولك الحالي.')
        later = {}
        if later_code:
            old = next(c for c in before if c['code'] == later_code)
            if not old.get('section'):
                raise ValueError('جهّز مواعيد جدولك الأول بكتابة «جهز مواعيد جدولي».')
            later[later_code] = min(m['start'] for m in old['section']['meetings'])
        fixed = dict(chosen or {})
        if later_code or chosen:
            for c in before:
                if c['code'] != later_code and c['code'] not in (chosen or {}) and c.get('section'):
                    fixed[c['code']] = c['section']['id']
        after = assign(sid, before, fixed=fixed, avoid_day=avoid_day, later=later)
        if before == after:
            raise ValueError('جدولك الحالي يحقق الطلب بالفعل؛ لم يتم إنشاء تعديل جديد.')
        ref = uuid.uuid4().hex[:10]
        db.execute("UPDATE section_requests SET status='superseded' WHERE student_id=? AND chat_id=? AND period=? AND status='pending'", (sid, chat_id, e._period(sid)))
        db.execute('INSERT INTO section_requests VALUES(?,?,?,?,?,?,?)',
                   (ref, sid, chat_id, e._period(sid), e._json(before), e._json(after), 'pending'))
        return ref, before, after


def confirm(chat_id, sid, ref):
    from . import enrollment as e
    with e._lock, e._init() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT before_json,after_json,status FROM section_requests WHERE ref=? AND student_id=? AND chat_id=? AND period=?',
                         (ref, sid, chat_id, e._period(sid))).fetchone()
        if not row or row[2] not in ('pending', 'completed'):
            raise ValueError('طلب المواعيد غير موجود أو ملغي؛ اطلب مراجعة جديدة.')
        if row[2] == 'completed':
            return False
        e.require_paid(db, sid)
        if e.timetable(sid)['courses'] != json.loads(row[0]):
            raise ValueError('جدولك اتغير بعد المراجعة. اطلب تعديل المواعيد من جديد.')
        after = json.loads(row[1])
        checked = assign(sid, after, fixed={c['code']: c['section']['id'] for c in after if c.get('section')})
        if checked != after:
            raise ValueError('بيانات الشعب اتغيرت؛ اطلب مراجعة جديدة.')
        for c in after:
            db.execute('UPDATE student_registrations SET course_snapshot=? WHERE student_id=? AND period=? AND code=? AND withdrawn=0',
                       (e._json(c), sid, e._period(sid), c['code']))
        db.execute("UPDATE section_requests SET status='completed' WHERE ref=?", (ref,))
        actual = {c['code']: c for c in e.timetable(sid)['courses']}
        if actual != {c['code']: c for c in after}:
            raise ValueError('تعذر التحقق من المواعيد المحفوظة. لم يكتمل التعديل؛ أعد المحاولة.')
        return True

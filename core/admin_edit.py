"""Validated, versioned admin edits; existing registration snapshots are immutable."""
import hashlib
import json
import math
import time
from . import curriculum, enrollment as e, history


def version(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def snapshot(kind, key):
    if kind == 'students':
        row = e._init().execute('SELECT id FROM students WHERE student_number=?', (key,)).fetchone()
        if not row:
            raise ValueError('الطالب غير موجود.')
        return e.get_profile(row[0]), row[0]
    record = e.get_course(key)
    if not record or record['code'] != key or key in e.LEGACY_SAMPLES:
        raise ValueError('المادة غير موجودة.')
    record['updated'] = e._init().execute('SELECT updated FROM course_catalog WHERE code=?', (key,)).fetchone()[0]
    return record, key


def codes(value):
    if not isinstance(value, list) or len(value) > 200 or any(not isinstance(v, str) for v in value):
        raise ValueError('أدخل أكواد المواد كقائمة صحيحة.')
    result = sorted({v.strip().upper() for v in value if v.strip()})
    for code in result:
        if (not e.get_course(code) and code != 'CS227') or code in e.LEGACY_SAMPLES:
            raise ValueError('كود مادة غير معروف: ' + code)
    return result


def invalidate(conn, sid=None):
    clause, args = (' AND student_id=?', (sid,)) if sid is not None else ('', ())
    conn.execute("UPDATE enrollment_plans SET status='superseded' WHERE status='draft'" + clause, args)
    conn.execute('UPDATE schedule_edits SET cancelled=1 WHERE done=0' + clause, args)
    conn.execute("UPDATE section_requests SET status='superseded' WHERE status='pending'" + clause, args)
    conn.execute('DELETE FROM section_dialogues' + (' WHERE student_id=?' if sid is not None else ''), args)


def edit(kind, key, expected, changes, commit=False):
    with history._lock:
        conn = e._init()
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            old, sid = snapshot(kind, key)
            if expected != version(old):
                raise ValueError('البيانات اتغيرت منذ فتح النموذج. أعد فتحه وراجع أحدث نسخة.')
            fields = {'name', 'cgpa', 'study_year', 'term', 'track', 'passed_courses'} if kind == 'students' else {'name', 'credits', 'prerequisites', 'active'}
            if not isinstance(changes, dict) or not changes or set(changes) - fields:
                raise ValueError('حقول التعديل غير صحيحة؛ الرقم الجامعي وكود المادة ثابتان.')
            new = old | changes
            if not isinstance(new['name'], str) or not new['name'].strip() or len(new['name']) > (120 if kind == 'students' else 200):
                raise ValueError('أدخل اسمًا صحيحًا ضمن الطول المسموح.')
            new['name'] = new['name'].strip()
            if kind == 'students':
                gpa = new['cgpa']
                if gpa is not None and (type(gpa) not in (int, float) or not math.isfinite(gpa) or not 0 <= gpa <= 4):
                    raise ValueError('المعدل التراكمي بين 0 و4.')
                plan = curriculum.semester(new['study_year'], new['term'], new['track'])
                new['track'] = plan['track']
                new['passed_courses'] = codes(new['passed_courses'])
                table = e.timetable(sid)
                period_changed = any(new[k] != old[k] for k in ('study_year', 'term', 'track'))
                if period_changed and (table['courses'] or conn.execute('SELECT 1 FROM tuition_payments WHERE student_id=? AND year=? AND term=? AND paid IS NOT NULL', (sid, old['study_year'], old['term'])).fetchone()):
                    raise ValueError('لا يمكن تغيير السنة أو الترم أو القسم مع وجود تسجيل أو سداد في الفصل الحالي. يلزم ترحيل فصل دراسي مستقل.')
                if table['credits'] > e.credit_limit(gpa) or len(table['courses']) > e.course_limit(new):
                    raise ValueError('التسجيل الحالي يتجاوز حدود المعدل الجديد. عدّل التسجيل أولًا.')
                if table['courses'] and (new['passed_courses'] != old['passed_courses'] or (e.simulated_prior_success(old) and not e.simulated_prior_success(new))):
                    raise ValueError('تغيير أهلية المتطلبات مع وجود تسجيل يحتاج مراجعة التسجيل أولًا.')
            else:
                if type(new['credits']) not in (int, float) or not math.isfinite(new['credits']) or not 0 < new['credits'] <= 12:
                    raise ValueError('ساعات المادة أكبر من صفر وحتى 12.')
                if type(new['active']) is not bool:
                    raise ValueError('حالة طرح المادة غير صحيحة.')
                new['prerequisites'] = codes(new['prerequisites'])
                def reaches(code, seen):
                    code = 'CSC227' if code == 'CS227' else code
                    if code == key:
                        return True
                    if code in seen:
                        return False
                    seen.add(code)
                    return any(reaches(p, seen) for p in (e.get_course(code) or {}).get('prerequisites', []))
                if any(reaches(p, set()) for p in new['prerequisites']):
                    raise ValueError('المتطلبات تحتوي على دورة: مادة تعتمد على نفسها مباشرة أو عبر مادة أخرى.')
                structural = any(new[k] != old[k] for k in ('credits', 'prerequisites', 'active'))
                if structural and conn.execute('SELECT 1 FROM student_registrations WHERE code=? AND withdrawn=0', (key,)).fetchone():
                    raise ValueError('المادة لها تسجيلات قائمة؛ لا يمكن تغيير ساعاتها أو متطلباتها أو طرحها قبل مراجعة التسجيلات.')
            diff = {k: {'before': old[k], 'after': new[k]} for k in sorted(fields) if old[k] != new[k]}
            if not diff:
                raise ValueError('لا توجد تغييرات للحفظ.')
            if commit:
                now = time.time()
                if kind == 'students':
                    conn.execute('UPDATE students SET name=?,cgpa=?,study_year=?,term=?,track=?,passed_courses=?,level=?,department=?,updated=? WHERE id=?', (new['name'],new['cgpa'],new['study_year'],new['term'],new['track'],e._json(new['passed_courses']),str(new['study_year']),curriculum.MAJORS.get(new['track'],'مشترك'),now,sid))
                    invalidate(conn, sid)
                    if period_changed:
                        conn.execute('UPDATE tuition_payments SET cancelled=1 WHERE student_id=? AND paid IS NULL', (sid,))
                else:
                    conn.execute('UPDATE course_catalog SET name=?,credits=?,prerequisites=?,active=?,updated=? WHERE code=?', (new['name'],new['credits'],e._json(new['prerequisites']),int(new['active']),now,key))
                    invalidate(conn)
                conn.execute('CREATE TABLE IF NOT EXISTS admin_audit(id INTEGER PRIMARY KEY, kind TEXT, record_key TEXT, changes TEXT, created REAL)')
                conn.execute('INSERT INTO admin_audit(kind,record_key,changes,created) VALUES(?,?,?,?)', (kind,key,e._json(diff),now))
            return {'changes': diff, 'saved': commit}

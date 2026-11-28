"""ID-only local demo login, server sessions and per-student conversation ownership."""
from contextvars import ContextVar
import hashlib
import secrets
import time

from . import enrollment
from .history import _lock

current_student = ContextVar('current_student', default=None)
COOKIE = 'niravexel_student'


def init_db():
    with _lock:
        conn = enrollment._init()
        with conn:
            conn.execute('CREATE TABLE IF NOT EXISTS imported_students(student_id INTEGER PRIMARY KEY, source TEXT, source_row INTEGER, imported REAL)')
            conn.execute('CREATE TABLE IF NOT EXISTS portal_flags(key TEXT PRIMARY KEY, value TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS student_sessions(token TEXT PRIMARY KEY, student_id INTEGER NOT NULL, expires REAL NOT NULL)')
            conn.execute('CREATE TABLE IF NOT EXISTS student_chat_owners(chat_id TEXT PRIMARY KEY, student_id INTEGER NOT NULL)')
        return conn


def enabled():
    from .history import _db
    with _lock:
        conn = _db()
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portal_flags'").fetchone():
            return False
        return bool(conn.execute("SELECT 1 FROM portal_flags WHERE key='login_required' AND value='1'").fetchone())


def login(number):
    number = ''.join(str(int(c)) if c.isdecimal() else c for c in str(number).strip())
    if not number.isdecimal() or len(number) > 20:
        raise ValueError('اكتب الرقم الجامعي بالأرقام فقط.')
    with _lock:
        conn = init_db()
        row = conn.execute('''SELECT s.id FROM students s JOIN imported_students i ON i.student_id=s.id
                           WHERE s.student_number=?''', (number,)).fetchone()
        if row is None:
            raise ValueError('الرقم الجامعي غير موجود في كشوف الطلبة. راجع الرقم وحاول تاني.')
        token = secrets.token_urlsafe(32)
        with conn:
            conn.execute('DELETE FROM student_sessions WHERE expires<?', (time.time(),))
            conn.execute('INSERT INTO student_sessions VALUES(?,?,?)',
                         (hashlib.sha256(token.encode()).hexdigest(), row[0], time.time() + 12 * 3600))
        return token, row[0]


def session_student(token):
    if not token:
        return None
    with _lock:
        row = init_db().execute('SELECT student_id FROM student_sessions WHERE token=? AND expires>?',
                               (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
        return row[0] if row else None


def logout(token):
    with _lock, init_db() as conn:
        conn.execute('DELETE FROM student_sessions WHERE token=?', (hashlib.sha256((token or '').encode()).hexdigest(),))


def bind_chat(cid, sid):
    with _lock, init_db() as conn:
        conn.execute('INSERT INTO student_chat_owners VALUES(?,?)', (cid, sid))
        conn.execute('INSERT OR REPLACE INTO chat_students VALUES(?,?)', (cid, sid))


def owns_chat(cid, sid):
    with _lock:
        return bool(init_db().execute('SELECT 1 FROM student_chat_owners WHERE chat_id=? AND student_id=?', (cid, sid)).fetchone())


def profile(sid):
    p = enrollment.get_profile(sid)
    gpa = p['cgpa']
    p['max_credits'] = enrollment.credit_limit(gpa)
    p['academic_data_simulated'] = True
    p['prior_requirements_assumed_passed'] = enrollment.simulated_prior_success(p)
    p['max_courses'] = enrollment.course_limit(p)
    p['min_credits'] = 9
    return p

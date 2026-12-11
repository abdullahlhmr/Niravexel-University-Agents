"""Password login, expiring sessions and per-student conversation ownership."""
from contextvars import ContextVar
import hashlib
import hmac
import secrets
import time

from . import enrollment
from .history import _lock

current_student = ContextVar('current_student', default=None)
COOKIE = 'niravexel_student'
ITERATIONS = 600_000
LOGIN_ERROR = 'الرقم الجامعي أو كلمة المرور غير صحيحة. تواصل مع الإدارة لتفعيل حسابك.'


def init_db():
    with _lock:
        conn = enrollment._init()
        with conn:
            conn.execute('CREATE TABLE IF NOT EXISTS imported_students(student_id INTEGER PRIMARY KEY, source TEXT, source_row INTEGER, imported REAL)')
            conn.execute('CREATE TABLE IF NOT EXISTS portal_flags(key TEXT PRIMARY KEY, value TEXT)')
            conn.execute('CREATE TABLE IF NOT EXISTS student_sessions(token TEXT PRIMARY KEY, student_id INTEGER NOT NULL, expires REAL NOT NULL)')
            conn.execute('CREATE TABLE IF NOT EXISTS student_credentials(student_id INTEGER PRIMARY KEY, salt TEXT, digest TEXT, must_change INTEGER, updated REAL)')
            conn.execute('CREATE TABLE IF NOT EXISTS student_login_attempts(key TEXT PRIMARY KEY, failures INTEGER, started REAL)')
            if not conn.execute("SELECT 1 FROM portal_flags WHERE key='password_login_v1'").fetchone():
                conn.execute('DELETE FROM student_sessions')
                conn.execute("INSERT INTO portal_flags VALUES('password_login_v1','1')")
            conn.execute('CREATE TABLE IF NOT EXISTS student_chat_owners(chat_id TEXT PRIMARY KEY, student_id INTEGER NOT NULL)')
        return conn


def enabled():
    from .history import _db
    with _lock:
        conn = _db()
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portal_flags'").fetchone():
            return False
        return bool(conn.execute("SELECT 1 FROM portal_flags WHERE key='login_required' AND value='1'").fetchone())


def validate_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError('كلمة المرور من 12 إلى 128 حرفًا؛ يمكنك استخدام جملة طويلة سهلة التذكر.')


def _write_password(conn, sid, password, temporary):
    validate_password(password)
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    conn.execute('INSERT OR REPLACE INTO student_credentials VALUES(?,?,?,?,?)', (sid,salt,digest,int(temporary),time.time()))
    conn.execute('DELETE FROM student_sessions WHERE student_id=?', (sid,))
    number = conn.execute('SELECT student_number FROM students WHERE id=?',(sid,)).fetchone()[0]
    conn.execute('DELETE FROM student_login_attempts WHERE key IN (?,?)',('account:'+hashlib.sha256(number.encode()).hexdigest(),'change:'+str(sid)))


def set_password(sid, password, temporary=True):
    with _lock, init_db() as conn:
        if not conn.execute('SELECT 1 FROM imported_students WHERE student_id=?', (sid,)).fetchone():
            raise ValueError('الطالب غير موجود في الكشف.')
        _write_password(conn, sid, password, temporary)


def must_change(sid):
    with _lock:
        row = init_db().execute('SELECT must_change FROM student_credentials WHERE student_id=?', (sid,)).fetchone()
    return bool(row and row[0])


def _verify(password, row):
    salt, expected = (row[0], row[1]) if row else ('00'*16, '0'*64)
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return bool(row) and hmac.compare_digest(candidate, expected)


def _rate(conn, keys):
    now = time.time()
    conn.execute('DELETE FROM student_login_attempts WHERE started<?', (now-900,))
    for key, limit in keys:
        row=conn.execute('SELECT failures FROM student_login_attempts WHERE key=?', (key,)).fetchone()
        if row and row[0] >= limit:
            conn.commit()
            raise ValueError('محاولات كثيرة. انتظر 15 دقيقة ثم حاول مرة أخرى.')


def _failed(conn, keys):
    for key, _ in keys:
        conn.execute('INSERT INTO student_login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET failures=failures+1', (key,time.time()))
    conn.commit()


def login(number, password='', peer='local'):
    number = ''.join(str(int(c)) if c.isdecimal() else c for c in str(number).strip())
    if not isinstance(password, str) or len(password)>128 or not number.isdecimal() or len(number)>20:
        raise ValueError(LOGIN_ERROR)
    with _lock, init_db() as conn:
        keys=[('account:'+hashlib.sha256(number.encode()).hexdigest(),10),('peer:'+peer,50)]
        _rate(conn, keys)
        row=conn.execute('SELECT s.id,c.salt,c.digest FROM students s JOIN imported_students i ON i.student_id=s.id LEFT JOIN student_credentials c ON c.student_id=s.id WHERE s.student_number=?',(number,)).fetchone()
        credential = row[1:] if row and row[1] else None
        if not _verify(password, credential):
            _failed(conn, keys)
            raise ValueError(LOGIN_ERROR)
        conn.execute('DELETE FROM student_login_attempts WHERE key=?',(keys[0][0],))
        token=secrets.token_urlsafe(32)
        conn.execute('DELETE FROM student_sessions WHERE expires<?',(time.time(),))
        conn.execute('INSERT INTO student_sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),row[0],time.time()+12*3600))
        return token,row[0]


def change_password(sid, old_password, new_password):
    validate_password(new_password)
    if not isinstance(old_password,str) or len(old_password)>128 or old_password==new_password:
        raise ValueError('اكتب كلمة المرور الحالية وكلمة جديدة مختلفة.')
    with _lock, init_db() as conn:
        keys=[('change:'+str(sid),10)]
        _rate(conn,keys)
        row=conn.execute('SELECT salt,digest FROM student_credentials WHERE student_id=?',(sid,)).fetchone()
        if not _verify(old_password,row):
            _failed(conn,keys)
            raise ValueError('كلمة المرور الحالية غير صحيحة.')
        _write_password(conn,sid,new_password,False)
        conn.execute('DELETE FROM student_login_attempts WHERE key=?',(keys[0][0],))


def session_student(token):
    if not token:
        return None
    with _lock:
        row = init_db().execute('SELECT student_id FROM student_sessions WHERE token=? AND expires>?',
                               (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
        return row[0] if row and init_db().execute('SELECT 1 FROM student_credentials WHERE student_id=?',(row[0],)).fetchone() else None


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

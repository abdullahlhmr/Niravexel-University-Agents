"""Local administrator credential and independent expiring sessions."""
import hashlib
import hmac
import json
import secrets
import time

from .config import ROOT
from . import history

CREDENTIAL_PATH = ROOT / '.admin-auth.json'
COOKIE = 'niravexel_admin'
ITERATIONS = 600_000


def configure(password):
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise ValueError('استخدم كلمة مرور من 12 إلى 256 حرفًا.')
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    payload = {'salt': salt, 'digest': digest, 'iterations': ITERATIONS}
    temporary = CREDENTIAL_PATH.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload), encoding='utf-8')
    temporary.replace(CREDENTIAL_PATH)


def credential():
    if not CREDENTIAL_PATH.exists():
        return None
    return json.loads(CREDENTIAL_PATH.read_text(encoding='utf-8'))


def db():
    conn = history._db()
    conn.execute('CREATE TABLE IF NOT EXISTS admin_sessions(token TEXT PRIMARY KEY, expires REAL, credential TEXT)')
    conn.execute('CREATE TABLE IF NOT EXISTS admin_attempts(peer TEXT PRIMARY KEY, failures INTEGER, started REAL)')
    return conn


def login(password, peer):
    data = credential()
    if not data:
        raise ValueError('جهّز كلمة مرور المدير أولًا بتشغيل admin_setup.py على جهازك.')
    with history._lock, db() as conn:
        now = time.time()
        attempt = conn.execute('SELECT failures,started FROM admin_attempts WHERE peer=?', (peer,)).fetchone()
        if attempt and attempt[0] >= 5 and now - attempt[1] < 300:
            raise ValueError('محاولات كثيرة. انتظر خمس دقائق قبل المحاولة مرة أخرى.')
        candidate = hashlib.pbkdf2_hmac('sha256', str(password)[:257].encode(), bytes.fromhex(data['salt']), data['iterations']).hex()
        if not hmac.compare_digest(candidate, data['digest']):
            failures = attempt[0] + 1 if attempt and now - attempt[1] < 300 else 1
            started = attempt[1] if failures > 1 else now
            conn.execute('INSERT OR REPLACE INTO admin_attempts VALUES(?,?,?)', (peer, failures, started))
            # Commit the failed-attempt counter before reporting the failure.
            conn.commit()
            raise ValueError('كلمة المرور غير صحيحة.')
        conn.execute('DELETE FROM admin_attempts WHERE peer=?', (peer,))
        conn.execute('DELETE FROM admin_sessions WHERE expires<? OR credential<>?', (now, data['digest']))
        token = secrets.token_urlsafe(32)
        conn.execute('INSERT INTO admin_sessions VALUES(?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), now + 4 * 3600, data['digest']))
        return token


def authenticated(token):
    data = credential()
    if not token or not data:
        return False
    with history._lock:
        return bool(db().execute('SELECT 1 FROM admin_sessions WHERE token=? AND expires>? AND credential=?',
                    (hashlib.sha256(token.encode()).hexdigest(), time.time(), data['digest'])).fetchone())


def logout(token):
    with history._lock, db() as conn:
        conn.execute('DELETE FROM admin_sessions WHERE token=?', (hashlib.sha256((token or '').encode()).hexdigest(),))

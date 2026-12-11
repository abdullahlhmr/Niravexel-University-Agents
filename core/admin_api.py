"""Local administration. Student cookies never authorize these endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from . import admin_auth, enrollment, history, student_auth, student_services, tuition
from . import admin_edit, web_security
import secrets


def local_only(request: Request):
    if not web_security.public_origin() and (not request.client or request.client.host not in ('127.0.0.1', '::1')):
        raise HTTPException(403, 'لوحة الإدارة متاحة من الجهاز المشغّل فقط.')
    origin = request.headers.get('origin')
    if not web_security.same_origin(request):
        raise HTTPException(403, 'مصدر الطلب غير مسموح.')


def require_admin(request: Request):
    if not admin_auth.authenticated(request.cookies.get(admin_auth.COOKIE)):
        raise HTTPException(401, 'سجّل دخول المدير أولًا.')


router = APIRouter(prefix='/api/admin', dependencies=[Depends(local_only)])


def editable(kind, key):
    if kind not in ('students', 'courses'):
        raise HTTPException(404, 'نوع البيانات غير موجود.')
    if kind == 'students':
        student(key)


@router.get('/edit/{kind}/{key}', dependencies=[Depends(require_admin)])
def edit_record(kind: str, key: str):
    with history._lock:
        editable(kind, key)
        try:
            record, _ = admin_edit.snapshot(kind, key)
            return {'record': record, 'version': admin_edit.version(record)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc


@router.post('/edit/{kind}/{key}/{action}', dependencies=[Depends(require_admin)])
def edit_record_action(kind: str, key: str, action: str, body: dict):
    if action not in ('preview', 'save'):
        raise HTTPException(404, 'الإجراء غير موجود.')
    with history._lock:
        editable(kind, key)
        try:
            return admin_edit.edit(kind, key, body.get('version'), body.get('changes'), commit=action == 'save')
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


@router.get('/me')
def me(request: Request):
    return {'configured': admin_auth.credential() is not None,
            'authenticated': admin_auth.authenticated(request.cookies.get(admin_auth.COOKIE))}


@router.post('/login')
def login(request: Request, body: dict):
    try:
        token = admin_auth.login(body.get('password', ''), request.client.host if request.client else "proxy")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    response = JSONResponse({'ok': True})
    response.set_cookie(admin_auth.COOKIE, token, httponly=True, samesite='strict', secure=bool(web_security.public_origin()) or request.url.scheme == 'https', max_age=14400)
    return response


@router.post('/logout')
def logout(request: Request):
    admin_auth.logout(request.cookies.get(admin_auth.COOKIE))
    response = JSONResponse({'ok': True})
    response.delete_cookie(admin_auth.COOKIE)
    return response


def population():
    student_auth.init_db()
    return 'EXISTS (SELECT 1 FROM imported_students i WHERE i.student_id=s.id)' if student_auth.enabled() else '1=1'


@router.get('/overview', dependencies=[Depends(require_admin)])
def overview():
    with history._lock:
        conn = enrollment._init()
        where = population()
        total, paid = conn.execute(f'''SELECT COUNT(*), COALESCE(SUM(CASE WHEN
            (SELECT COALESCE(SUM(p.cents),0) FROM tuition_payments p WHERE p.student_id=s.id
             AND p.year=s.study_year AND p.term=s.term AND p.paid IS NOT NULL)>=? THEN 1 ELSE 0 END),0)
             FROM students s WHERE {where}''', (tuition.TERM_FEE,)).fetchone()
        registered = conn.execute(f'''SELECT COUNT(*) FROM students s WHERE {where} AND EXISTS
            (SELECT 1 FROM student_registrations r WHERE r.student_id=s.id AND r.withdrawn=0
             AND r.period=CAST(s.study_year AS TEXT)||':'||CAST(s.term AS TEXT)||':'||s.track)''').fetchone()[0]
        return {'students': total, 'paid': paid, 'unpaid': total-paid, 'registered': registered,
                'courses': conn.execute("SELECT COUNT(*) FROM course_catalog WHERE active=1 AND code NOT IN ('MAS101','MAS102','MAS103','MAS201')").fetchone()[0],
                'term_fee': tuition.TERM_FEE / 100}


@router.get('/students', dependencies=[Depends(require_admin)])
def students(q: str = Query('', max_length=100), year: int = Query(0, ge=0, le=4), track: str = '', page: int = Query(1, ge=1)):
    if track not in ('', 'COMMON', 'AI', 'SEC', 'BIO'):
        raise HTTPException(400, 'القسم غير صحيح.')
    with history._lock:
        conn = enrollment._init()
        where = population() + ' AND (s.name LIKE ? OR s.student_number LIKE ?)'
        args = ['%' + q.strip() + '%'] * 2
        if year:
            where += ' AND s.study_year=?'
            args.append(year)
        if track:
            where += ' AND s.track=?'
            args.append(track)
        total = conn.execute('SELECT COUNT(*) FROM students s WHERE ' + where, args).fetchone()[0]
        rows = conn.execute('SELECT s.id FROM students s WHERE ' + where + ' ORDER BY s.student_number LIMIT 25 OFFSET ?', (*args, (page-1)*25))
        items = []
        for row in rows.fetchall():
            p = enrollment.get_profile(row[0])
            items.append({k: p[k] for k in ('student_number', 'name', 'study_year', 'term', 'track', 'cgpa')} | {'due': student_services.balance(row[0])['due']/100})
        return {'items': items, 'total': total, 'page': page, 'page_size':25}


@router.get('/students/{number}', dependencies=[Depends(require_admin)])
def student(number: str):
    with history._lock:
        conn = enrollment._init()
        row = conn.execute('SELECT s.id FROM students s WHERE s.student_number=? AND ' + population(), (number,)).fetchone()
        if not row:
            raise HTTPException(404, 'الطالب غير موجود.')
        return {'profile': student_auth.profile(row[0]), 'schedule': enrollment.timetable(row[0]), 'account': student_services.balance(row[0])}


@router.get('/courses', dependencies=[Depends(require_admin)])
def courses(q: str = Query('', max_length=100), page: int = Query(1, ge=1)):
    with history._lock:
        conn = enrollment._init()
        args = ('%' + q.strip() + '%',) * 2
        where = "(code LIKE ? OR name LIKE ?) AND code NOT IN ('MAS101','MAS102','MAS103','MAS201')"
        total = conn.execute('SELECT COUNT(*) FROM course_catalog WHERE ' + where, args).fetchone()[0]
        rows = conn.execute('SELECT code FROM course_catalog WHERE ' + where + ' ORDER BY code LIMIT 25 OFFSET ?', (*args, (page-1)*25)).fetchall()
        return {'items': [enrollment.get_course(r[0]) for r in rows], 'total':total, 'page':page, 'page_size':25}


@router.post('/students/{number}/password-reset', dependencies=[Depends(require_admin)])
def reset_student_password(number: str):
    with history._lock:
        student(number)
        sid=student_services.find_student(number)
        password=secrets.token_urlsafe(18)
        student_auth.set_password(sid,password,temporary=True)
        return {'temporary_password':password,'student_number':number}

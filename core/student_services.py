"""Student affairs and the local tuition ledger at Niravexel University."""
from __future__ import annotations

import re
import time
import uuid
from decimal import Decimal

from .enrollment import _init, get_profile
from .history import _lock
from . import tuition


def directory() -> list[dict]:
    from .student_auth import current_student
    if current_student.get() is not None:
        p = get_profile(current_student.get())
        return [{"student_number": p["student_number"], "name": p["name"]}]
    with _lock:
        rows = _init().execute("SELECT student_number,name FROM students ORDER BY id").fetchall()
        return [{"student_number": number, "name": name} for number, name in rows]


def find_student(number: str) -> int:
    number = number.strip()
    if not number.isdecimal() or len(number) > 20:
        raise ValueError("اكتب الرقم الجامعي بالأرقام فقط / Enter a numeric student ID")
    row = _init().execute("SELECT id FROM students WHERE student_number=?", (str(int(number)),)).fetchone()
    if row is None:
        raise ValueError("الرقم الجامعي غير موجود / Unknown student ID")
    return row[0]


def chat_student(chat_id: str) -> int:
    from .student_auth import current_student
    if current_student.get() is not None:
        return current_student.get()
    row = _init().execute("SELECT student_id FROM chat_students WHERE chat_id=?", (chat_id,)).fetchone()
    return row[0] if row else 1  # Existing conversations keep the original demo student.


def select_student(chat_id: str, number: str) -> int:
    with _lock, _init() as conn:
        sid = find_student(number)
        from .student_auth import current_student
        if current_student.get() is not None and sid != current_student.get():
            raise ValueError("أنت داخل بملفك الجامعي. لتغيير الحساب سجّل خروج ثم ادخل بالرقم الآخر.")
        conn.execute("DELETE FROM schedule_edits WHERE chat_id=? AND student_id<>?", (chat_id, sid))
        conn.execute("""INSERT INTO chat_students VALUES(?,?) ON CONFLICT(chat_id)
                     DO UPDATE SET student_id=excluded.student_id""", (chat_id, sid))
        return sid


def add_student(name: str) -> dict:
    from .student_auth import current_student
    if current_student.get() is not None:
        raise ValueError("إضافة الطلبة تتم من كشوف الإدارة فقط.")
    name = " ".join(name.split())
    if not 2 <= len(name) <= 120 or not any(ch.isalpha() for ch in name):
        raise ValueError("اكتب اسم الطالب من حرفين إلى 120 حرفًا / Enter a student name")
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        sid = conn.execute("SELECT COALESCE(MAX(id),0)+1 FROM students").fetchone()[0]
        row = conn.execute("""INSERT INTO students(id,student_number,name,level,department,updated)
                           VALUES(?,?,?,'1','مشترك',?)""", (sid, str(sid + 999), name, time.time()))
        return get_profile(row.lastrowid)


def statement(sid: int) -> str:
    with _lock, _init() as conn:
        p = get_profile(sid)
        key = (sid, p["study_year"], p["term"], p["track"])
        conn.execute("""INSERT INTO student_statements(ref,student_id,year,term,track,created)
                     VALUES(?,?,?,?,?,?) ON CONFLICT(student_id,year,term,track) DO NOTHING""",
                     ("ST-" + uuid.uuid4().hex[:10].upper(), *key, time.time()))
        return conn.execute("SELECT ref FROM student_statements WHERE student_id=? AND year=? AND term=? AND track=?", key).fetchone()[0]


def balance(sid: int) -> dict:
    with _lock:
        return tuition.account(_init(), sid)


def payment_preview(sid: int, amount: str | None) -> tuple[str, int]:
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        account = balance(sid)
        if account["due"] <= 0:
            raise ValueError("مصاريف الترم مسددة بالكامل بالفعل. اكتب «إيصالاتي». / Already paid in full.")
        if amount is None:
            cents = account["due"]
        else:
            amount = amount.replace("٫", ".")
            if not re.fullmatch(r"\d{1,9}(?:\.\d{1,2})?", amount):
                raise ValueError("اكتب «ادفع المصاريف» لسداد كامل المستحق. / Use ‘pay fees’.")
            cents = int(Decimal(amount) * 100)
        if cents != account["due"]:
            raise ValueError("مصاريف الترم بتتدفع مرة واحدة بالكامل. اكتب «ادفع المصاريف». / Full payment required.")
        pending = conn.execute("""SELECT ref FROM tuition_payments WHERE student_id=? AND year=? AND term=?
                               AND cents=? AND paid IS NULL AND cancelled=0 ORDER BY created LIMIT 1""",
                               (sid, account["year"], account["term"], cents)).fetchone()
        if pending:
            return pending[0], cents
        ref = uuid.uuid4().hex[:10].upper()
        conn.execute("INSERT INTO tuition_payments(ref,student_id,year,term,cents,created) VALUES(?,?,?,?,?,?)",
                     (ref, sid, account["year"], account["term"], cents, time.time()))
        return ref, cents


def confirm_payment(sid: int, ref: str) -> dict:
    with _lock, _init() as conn:
        conn.execute("BEGIN IMMEDIATE")
        account = balance(sid)
        row = conn.execute("""SELECT cents,paid FROM tuition_payments WHERE ref=? AND student_id=?
                           AND year=? AND term=? AND cancelled=0""", (ref.upper(), sid, account["year"], account["term"])).fetchone()
        if not row:
            raise ValueError("طلب الدفع غير موجود لهذا الطالب والفصل / Payment request not found")
        if row[1] is None:
            if row[0] != account["due"]:
                raise ValueError("الطلب لا يساوي كامل المستحق الحالي. راجع «مصاريفي». / Full balance required.")
            conn.execute("UPDATE tuition_payments SET paid=? WHERE ref=?", (time.time(), ref.upper()))
        due = balance(sid)['due']
        if due != 0:
            raise ValueError('تعذر التحقق من السداد الكامل. لم يكتمل الدفع؛ أعد المحاولة.')
        return {"cents": row[0], "due": due}

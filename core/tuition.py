"""Shared per-student, per-semester payment status. All amounts are in piastres."""

TERM_FEE = 600_000


def account(conn, student_id: int) -> dict:
    term = conn.execute("SELECT study_year,term FROM students WHERE id=?", (student_id,)).fetchone()
    if term is None:
        raise ValueError("الرقم الجامعي غير موجود / Unknown student")
    receipts = conn.execute("""SELECT ref,cents FROM tuition_payments WHERE student_id=? AND year=? AND term=?
                            AND paid IS NOT NULL ORDER BY paid""", (student_id, *term)).fetchall()
    return {"year": term[0], "term": term[1], "receipts": receipts,
            "due": TERM_FEE - sum(cents for _, cents in receipts)}


def require_paid(conn, student_id: int) -> None:
    if account(conn, student_id)["due"] > 0:
        raise ValueError("سداد مصاريف الترم بالكامل مطلوب قبل التسجيل. اكتب «ادفع المصاريف». / Please pay fees first.")

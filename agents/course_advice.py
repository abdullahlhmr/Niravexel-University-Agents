"""Read-only eligibility explanations and alternatives from the live registrar."""
from core import enrollment, history, student_services


class ReviewUnavailable(ValueError):
    """A failed preview must be returned to the student, not silently substituted."""


def explain(sid, error, codes=None, remove=None, ar=True):
    with history._lock:
        attempted = list(dict.fromkeys(c.upper() for c in (codes or []) if isinstance(c, str)))
        base = []
        reasons = []
        for code in attempted:
            try:
                enrollment._validate(base + [code], sid, replacing=remove)
            except ValueError as exc:
                reasons.append(str(exc))
            else:
                base.append(code)
        # A swap substitutes exactly one outgoing and one incoming course.
        if remove:
            base = []
        table = enrollment.timetable(sid)
        withdrawn = {row[0] for row in enrollment._init().execute(
            'SELECT code FROM student_registrations WHERE student_id=? AND period=? AND withdrawn=1',
            (sid, enrollment._period(sid)))}
        old = next((c for c in table['courses'] if c['code'] == remove), None)
        alternatives = []
        for course in enrollment.list_courses(student_id=sid):
            code = course['code']
            if code in attempted or code == remove or code in withdrawn:
                continue
            if remove and old is None:
                continue
            try:
                selected = enrollment._validate(base + [code], sid, replacing=remove)
            except ValueError:
                continue
            total = table['credits'] - (old['credits'] if old else 0) + sum(c['credits'] for c in selected)
            if remove and total < enrollment.MIN_TERM_CREDITS:
                continue
            alternatives.append((course, total))
        parts = [('تعذّر تجهيز الطلب: ' if ar else 'Cannot prepare request: ') + str(error)]
        for reason in dict.fromkeys(reasons):
            if reason != str(error):
                parts.append(reason)
        if alternatives:
            parts.append('بدائل مؤهلة أكاديميًا حسب ملفك وجدولك الحالي (كل اختيار مستقل):' if ar else
                         'Academically eligible alternatives for your current record and schedule (choose individually):')
            for course, total in alternatives[:6]:
                command = (f"بدل {remove} بمادة {course['code']}" if ar else f"swap {remove} for {course['code']}") if remove else (
                    ('سجل مواد ' if ar else 'register courses ') + ' '.join(base + [course['code']]))
                note = (' · تحتاج مواد إضافية للوصول إلى 9 ساعات' if ar else ' · additional courses needed to reach 9 credits') if total < enrollment.MIN_TERM_CREDITS else ''
                parts.append(f"- **{course['code']} — {course['name']}** · {course['credits']:g} " + ('ساعة' if ar else 'credits') + note + f"\n  `{command}`")
            parts.append('اختار البديل بكتابة الأمر المقابل له. ده يجهّز مراجعة فقط، ولم تتغير تسجيلاتك.' if ar else
                         'Choose using the corresponding command. It only prepares a review; your registrations are unchanged.')
        else:
            parts.append('لا يوجد بديل إضافي مؤهّل ضمن الخطة والحدود الحالية. راجع المتطلبات أو اطلب مراجعة تعديل جدولك.' if ar else
                         'No additional eligible alternative within your current plan and limits. Review prerequisites or request a schedule change preview.')
        if student_services.balance(sid)['due']:
            parts.append('المصاريف غير مسددة بالكامل؛ لازم السداد قبل تجهيز التسجيل.' if ar else 'Tuition is still due; payment is required before registration review.')
        return '\n\n'.join(parts)

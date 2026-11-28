"""Offline student-affairs and bursar commands for the currently selected student."""
import re
import unicodedata

from core import enrollment, student_services as services, tuition


def student_label(profile):
    return f"{profile['name']} · {profile['student_number']}"


def affairs(message, chat_id, sid, ar):
    msg = message.casefold().strip()
    listing = "".join(c for c in msg if unicodedata.category(c) != "Mn")
    listing = listing.translate(str.maketrans("أإآة", "اااه")).replace("ـ", "")
    listing = " ".join(listing.split())
    if re.fullmatch(
            r"(?:(?:انا|لو سمحت|من فضلك|ممكن|عايز|عاوز|عايزه)\s+)*"
            r"(?:(?:اعرض|تعرض|وريني|توريني|اشوف|شوف|هات)\s*(?:لي\s+)?)?"
            r"(?:(?:قائمه|اسامي|اسماء|بيانات)\s+)?(?:الطلبه|الطلاب)(?:\s+كلهم)?", listing) or msg == "list students":
        lines = [f"- {student_label(p)}" for p in services.directory()]
        from core.student_auth import current_student
        tip = ("أنت داخل بملفك الجامعي." if ar else "You are signed into your own student record.") if current_student.get() is not None else ("لاختيار طالب اكتب مثلًا «اختار الطالب 1001»." if ar else "Try ‘select student 1001’.")
        return "\n".join(lines) + "\n\n" + tip
    match = re.fullmatch(r"(?:اختار الطالب|اختر الطالب|اختار طالب|select student)\s+([^\s]+)", msg)
    if not match:
        match = re.fullmatch(r"(?:(?:انا|أنا|رقمي|رقمي الجامعي|الرقم الجامعي|id|my id|student id)\s*[:：]?\s*)?(\d{4,20})", msg)
    if match:
        try:
            active = services.select_student(chat_id, match[1])
        except ValueError as exc:
            return str(exc) + ("\n\nاكتب «اعرض الطلبة» لاختيار رقم موجود، أو «أضف طالب» وبعدها الاسم لإنشاء ملف."
                               if ar else "\n\nUse ‘list students’ to choose a record, or ‘add student’ followed by a name.")
        label = student_label(enrollment.get_profile(active))
        return ("الطالب المختار في المحادثة دي: " if ar else "Selected in this chat: ") + label
    match = re.fullmatch(r"(?:[أا]ضف طالب|ضيف طالب|add student)\s*[:：]?\s+(.+)", message, re.I)
    if match:
        p = services.add_student(match[1])
        return (f"اتعمل ملف {student_label(p)}. لاختياره اكتب «اختار الطالب {p['student_number']}»." if ar else
                f"Created {student_label(p)}. Use ‘select student {p['student_number']}’.")
    if msg in {"بياناتي", "بيانات الطالب", "اعرض بياناتي", "my profile", "my student id",
               "إفادة قيد", "افادة قيد", "اطلب إفادة قيد", "اطلب افادة قيد", "enrollment statement"}:
        p = enrollment.get_profile(sid)
        info = (f"{student_label(p)} · سنة {p['study_year']} · ترم {p['term']} · {p['department']}" if ar else
                f"{student_label(p)} · Year {p['study_year']} · Term {p['term']} · {p['track']}")
        if p['cgpa'] is not None:
            info += f"\n\nGPA: {p['cgpa']:.2f} / 4 · " + (f"حد الترم {enrollment.credit_limit(p['cgpa'])} ساعة" if ar else f"Term limit: {enrollment.credit_limit(p['cgpa'])} credits")
        if enrollment.simulated_prior_success(p):
            info += ('\n\nفي المحاكاة: طلاب تالتة ورابعة بمعدل 2.00 أو أعلى يُعتبرون مجتازين المتطلبات السابقة لمواد الترم، بما فيها أهلية مشروع التخرج.' if ar else
                     '\n\nSimulation policy: year 3–4 students with GPA >= 2 are assumed to have passed prior requirements for this term, including graduation project eligibility.')
        if "قيد" in msg or "statement" in msg:
            ref = services.statement(sid)
            return (f"إفادة قيد تجريبية من {enrollment.UNIVERSITY} · {ref}\n\n{info}" if ar else
                    f"Demo enrollment statement · {enrollment.UNIVERSITY_EN} · {ref}\n\n{info}")
        return info
    return None


def money(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


def course_lines(courses, lang):
    lines = []
    for course in courses:
        info = f"{course['credits']:g} " + ("ساعة" if lang == "ar" else "credits")
        req = ", ".join(course.get("prerequisites", []))
        if req:
            info += (" · المتطلب " if lang == "ar" else " · prerequisite ") + req
        slots = "، ".join(course.get("schedule", []))
        if slots:
            info += " · " + slots
        if course.get('section'):
            from core.sections import describe
            info += ' · مواعيد تجريبية: ' + describe(course)
        lines.append(f"- **{course['code']} — {course.get('name', course['code'])}**  \n  {info}")
    return "\n\n".join(lines)


def registration_summary(result, ar):
    table = result["table"]
    count = len(table["courses"])
    if count:
        title = (f"المواد المسجّلة في جدولك · {count} مواد · {table['credits']:g} ساعة" if ar else
                 f"Your registered courses · {count} courses · {table['credits']:g} credits")
        parts = [title + "\n" + course_lines(table["courses"], "ar" if ar else "en")]
    else:
        parts = ["جدولك فاضي في الترم ده." if ar else "Your schedule is empty this term."]
    if result.get("below_minimum"):
        parts.append("المواد المؤهّل لها تلقائيًا أقل من الحد الأدنى (9 ساعات). راجع المواد المتاحة لتجهيز خطة مكتملة." if ar
                     else "Eligible required courses fall short of the 9-credit minimum. Review available courses to build a full plan.")
    if result.get("skipped"):
        parts.append(("مواد تعذّر تسجيلها" if ar else "Courses that could not be registered") +
                     "\n" + "\n".join("- " + item for item in result["skipped"]))
    if result.get("options"):
        parts.append(("اختار مادة تخصص اختيارية باستخدام «سجل مواد» وكود المادة. الاختيارات المتاحة" if ar else
                      "Choose a program elective with ‘register courses’ and its code. Options") +
                     "\n" + ", ".join(result["options"]))
    if result.get("university_elective"):
        parts.append("فيه خانة اختياري جامعة بساعتين. الدليل لم يحدد أكواد بدائلها." if ar else
                     "This term includes a 2-credit university elective. The guide does not specify its course codes.")
    return "\n\n".join(parts)


def bursar(message, sid, ar):
    msg = message.casefold().strip()
    if re.search(r"تقسيط|أقساط|اقساط|قسط|قسّط|install?ments?", msg):
        return ("مصاريف الترم بتتدفع مرة واحدة بالكامل. لعرض المبلغ اكتب «مصاريفي»، وللسداد اكتب «ادفع المصاريف»."
                if ar else "Tuition is payable in full once per semester. Use ‘my fees’ to see the amount or ‘pay fees’ to pay.")
    if msg in {"مصاريفي", "المصاريف", "اعرض مصاريفي", "عليا كام", "عليّا كام", "إيصالاتي", "ايصالاتي", "my fees", "my receipts"}:
        b = services.balance(sid)
        due, paid = money(b["due"]), money(tuition.TERM_FEE - b["due"])
        lines = [f"سنة {b['year']} · ترم {b['term']} · المدفوع {paid} جنيه · المتبقي {due} جنيه تجريبي."
                 if ar else f"Year {b['year']} · Term {b['term']} · Paid EGP {paid} · Remaining EGP {due} (simulated)."]
        lines += [f"- PAY-{ref} · {money(cents)} EGP" for ref, cents in b["receipts"]]
        if b["due"]:
            lines.append("لسداد الترم بالكامل اكتب «ادفع المصاريف»." if ar else "Type ‘pay fees’ to settle this term in full.")
        return "\n".join(lines)
    match = re.fullmatch(r"(?:[اأ]دفع|سدد|pay)(?:\s+(?:المصاريف|مصاريفي|مصاريف|fees))?(?:\s+([\d.٫]+)(?:\s+(?:جنيه|جنية|egp))?)?", msg)
    if match:
        ref, cents = services.payment_preview(sid, match[1])
        return (f"مراجعة سداد كامل المستحق لهذا الترم · {money(cents)} جنيه تجريبي. "
                f"التأكيد يسدّد المصاريف فقط. التسجيل له خطة وتأكيد منفصلان. اكتب `أكد الدفع {ref}`." if ar else
                f"Settle this term in full for EGP {money(cents)} (simulated). Registration requires a separate preview and confirmation. Type `confirm payment {ref}`.")
    match = re.fullmatch(r"(?:[أا]كّ?د الدفع|تأكيد الدفع|confirm payment)\s+([a-f0-9]{10})", msg)
    if match:
        ref = match[1].upper()
        result = services.confirm_payment(sid, ref)
        paid, due = money(result["cents"]), money(result["due"])
        receipt = (f"إيصال محلي PAY-{ref} · المدفوع {paid} جنيه · المتبقي {due} جنيه." if ar else
                   f"Local receipt PAY-{ref} · Paid EGP {paid} · Remaining EGP {due}.")
        return receipt + "\n\n" + ("لتحضير خطة المواد اكتب «سجل مواد». لم يتغير جدولك بسبب الدفع." if ar else
                                       "Type ‘register courses’ to prepare a registration preview. Payment did not change your schedule.")
    return None


HELP = {
    "affairs": ("اكتب «اعرض الطلبة»، «أضف طالب مريم حسن»، «بياناتي»، أو «اطلب إفادة قيد».",
                "Use ‘list students’, ‘add student Maya Ali’, ‘my profile’, or ‘enrollment statement’."),
    "finance": ("اكتب «مصاريفي» لعرض الرصيد، «ادفع المصاريف» لسداد الترم بالكامل، أو «إيصالاتي».",
                "Use ‘my fees’, ‘pay fees’ to pay in full, or ‘my receipts’."),
    "registrar": ("اكتب «سجل مواد» بعد السداد، «اعرض جدولي»، أو «عايز أعدل جدولي» لسحب مادة أو تبديلها.",
                  "Use ‘register courses’ after payment, ‘my schedule’, or ‘edit my schedule’ to withdraw or swap a course."),
}

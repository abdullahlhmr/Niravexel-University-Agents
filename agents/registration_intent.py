"""Conservative colloquial shortcuts; previews only, never implicit confirmation."""
import re
from core import enrollment
from .schedule_edits import normalize


def respond(message, sid, ar=True):
    text = normalize(message)
    polite = r'(?:(?:انا|ممكن|لو سمحت|من فضلك|بعد اذنك|عايز|عاوز|عايزه|عاوزه|حابب|محتاج)\s+)*'
    text = re.sub('^' + polite, '', text)
    text = re.sub(r'\s+(?:لو سمحت|من فضلك)$', '', text)
    if text in {'اشوف جدولي', 'وريني الجدول', 'هات جدولي', 'انا مسجل ايه', 'مسجل ايه', 'ايه المواد اللي سجلتها'}:
        from .student_offices import registration_summary
        return registration_summary({'table': enrollment.timetable(sid)}, ar)
    elective = re.fullmatch(r'(?:اختار|اختر|اختياري|اختار الاختياري|سجل موادي مع اختياري)\s+([a-z0-9]+)', text)
    default = re.fullmatch(r'(?:ا?سجل(?:لي)?|تسجيل|جهزلي|جهز لي)\s+(?:لي\s+|ليا\s+)?(?:كل\s+)?(?:المواد|مواد|موادي|المقررات|مقرراتي)(?:\s+(?:كلها|المتاحه|المناسبه|بتاعتي|الترم|ليا|لي|دلوقتي))*', text)
    if not default and not elective:
        return None
    from .tool_runner import render
    plan = enrollment.prepare_required(sid, elective=elective[1].upper() if elective else None)
    return render('prepare_registration', plan, ar)

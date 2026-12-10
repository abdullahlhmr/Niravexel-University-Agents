"""Offline conversational course changes for the student selected in a chat."""
import difflib
import re
import unicodedata

from core import enrollment
from .student_offices import registration_summary


# The catalogue keeps the guide's English titles. These are common Arabic names in chat.
ARABIC_NAMES = {
    "NUNI301": "مهارات جامعية|مهارات جامعيه|المهارات الجامعية",
    "GEN002": "انجليزي 1|اللغة الانجليزية 1|انجلش 1", "GEN101": "انجليزي 2|اللغة الانجليزية 2|انجلش 2",
    "BAS112": "التفاضل والتكامل|التفاضل|التكامل|كالكولس|كالكلس", "BAS113": "الجبر الخطي|الجبر",
    "BAS114": "الفيزياء|فيزيا|فيزيكس", "GEN001": "تكنولوجيا المعلومات|تقنية المعلومات",
    "CSC115": "مقدمة في نظم الحاسب|مقدمة في نظم الحاسوب|مقدمة نظم الحاسب",
    "BAS116": "اساسيات الكهرباء والالكترونيات|الكهرباء والالكترونيات",
    "BAS123": "الاحتمالات والاحصاء|الاحصاء", "CSC124": "البرمجة الهيكلية",
    "CSC125": "نظم ادارة قواعد البيانات|قواعد البيانات", "BAS126": "التراكيب المتقطعة|الرياضيات المتقطعة",
    "AI127": "مقدمة في الذكاء الاصطناعي", "CSC222": "الخوارزميات وهياكل البيانات",
    "BAS221": "النمذجة والمحاكاة", "CSC214": "شبكات الحاسب|شبكات الحاسوب",
    "CSC223": "معمارية الحاسب", "AI216": "تعلم الالة والتعرف على الانماط|تعلم الالة",
    "AI215": "التصميم المنطقي الرقمي", "CSC213": "تنقيب البيانات|التنقيب عن البيانات",
    "AI224": "برمجة الانظمة الذكية", "AI225": "معالجة اللغات الرسمية والطبيعية", "CSC227": "المشروع المهني",
    "CSC313": "رسوميات الحاسب والرؤية", "BAS212": "بحوث العمليات", "CSC322": "الحوسبة السحابية",
    "GEN211": "الملكية الفكرية", "AI314": "الانظمة القائمة على الوكلاء", "AI315": "العلوم المعرفية الحاسوبية",
    "AI324": "الاستدلال الالي", "AI325": "التفاعل بين الانسان والحاسب", "AI326": "الانظمة المدمجة والاتمتة",
    "AI323": "علم الاعصاب الحاسوبي", "CSC311": "تحليلات البيانات الضخمة", "AI424": "التعلم العميق",
    "BIO314": "مقدمة في المعلوماتية الحيوية", "BIO312": "قواعد البيانات البيولوجية",
    "BIO315": "البيولوجيا الجزيئية والخلوية", "BIO321": "علم الوراثة السكانية", "BIO322": "الكيمياء الحيوية",
    "BIO325": "علم الاحياء الحاسوبي", "CSC312": "امن الحاسب والتشفير", "SEC411": "اساسيات الامن السيبراني",
    "AI411": "مبادئ وتصميم نظم انترنت الاشياء", "AI412": "نظرية الاتوماتا واللغات الرسمية",
    "AI413": "تصميم الانظمة التفاعلية", "AI414": "الانظمة السيبرانية الفيزيائية",
    "AI415": "مشروع تخرج الذكاء الاصطناعي 1", "AI421": "المحاكاة الافتراضية لمراكز البيانات",
    "AI422": "انظمة التشغيل المدمجة وانظمة الزمن الحقيقي", "AI423": "شبكات واتصالات المستشعرات اللاسلكية",
    "AI425": "مشروع تخرج الذكاء الاصطناعي 2", "AIE31": "الحوسبة الضبابية", "AIE32": "البيئة الافتراضية",
    "SEC422": "ادارة مخاطر الامن السيبراني", "AIE431": "البنية التحتية للتخزين السحابي",
    "AIE42": "معمارية البرمجيات والتشغيل البيني", "AIE44": "تخطيط وادارة استراتيجية السحابة",
    "AIE45": "الاتجاهات الحديثة في انترنت الاشياء", "AIE46": "الاتجاهات الحديثة في الذكاء الاصطناعي",
    "BIO411": "الهندسة الوراثية", "BIO413": "تحليل التسلسلات البيولوجية", "BIO414": "علم الجينوم والبروتيوم",
    "BIO324": "برمجة المعلوماتية الحيوية", "BIO415": "مشروع تخرج المعلوماتية الحيوية 1",
    "BIO421": "اساسيات النمذجة في التكنولوجيا الحيوية", "BIO423": "القياسات الحيوية",
    "BIO422": "اكتشاف الجينات حاسوبيا وتجميع الجينوم", "BIO425": "مشروع تخرج المعلوماتية الحيوية 2",
    "BIOE31": "طرق وتطبيقات النمذجة الجزيئية", "BIOE42": "الحياة متعددة الخلايا",
    "BIOE44": "تقنيات الحمض النووي المؤتلف", "BIOE46": "الاتجاهات الحديثة في المعلوماتية الحيوية",
    "SEC412": "الاستجابة للحوادث السيبرانية والتحقيق الجنائي للشبكات", "SEC413": "تصور الشبكات واكتشاف الثغرات",
    "SEC415": "مشروع تخرج الامن السيبراني 1", "SEC421": "معمارية وتصميم الانظمة الامنة",
    "SEC423": "التحقق من الانظمة التفاعلية الرسمية", "SEC424": "الادلة الجنائية الرقمية", "SEC425": "مشروع تخرج الامن السيبراني 2",
    "SECE32": "الاختراق الاخلاقي", "SECE43": "المحاكاة الافتراضية والحوسبة السحابية",
    "SECE44": "علم الجريمة السيبرانية", "SECE45": "الامن المؤسسي وضمان المعلومات",
    "SECE46": "ادارة الانظمة وخدمات الشبكات", "SECE47": "الاستخبارات السيبرانية", "SEC48": "الاتجاهات الحديثة في الامن السيبراني",
}

_FOLD = str.maketrans("أإآٱىة٠١٢٣٤٥٦٧٨٩", "اااايه0123456789")


def normalize(text):
    text = "".join(c for c in text.casefold() if unicodedata.category(c) != "Mn").replace("ـ", "")
    return " ".join(text.translate(_FOLD).strip(" .،,!?؟").split())


def name_key(text):
    words = re.findall(r"[^\W_]+", normalize(text))
    return " ".join(w.removeprefix("ال") if len(w) > 3 else w for w in words)


def label(course):
    return course["code"] + " — " + course.get("name", course["code"])


def course_matches(query, catalog):
    """Resolve complete names/codes. Partial and near matches are suggestions only."""
    key = name_key(query)
    exact, partial, near = [], [], []
    for c in catalog:
        names = [c["code"], c.get("name", c["code"])]
        if c["code"] in ARABIC_NAMES:
            names.extend(ARABIC_NAMES[c["code"]].split("|"))
        keys = [name_key(n) for n in names]
        if key and (key in keys or key.replace(" ", "") == keys[0].replace(" ", "")):
            exact.append(c)
        elif len(key) >= 2 and any(f" {key} " in f" {n} " for n in keys):
            partial.append(c)
        elif len(key) >= 3 and difflib.get_close_matches(key, keys, n=1, cutoff=.76):
            near.append(c)
    return exact, exact or partial or near


_DROP = r"(?:[ات]?(?:سحب|حذف|مسح|شيل)|شل|الغي|تلغي|الغاء|انسحب من|withdraw from|withdraw|drop|remove)"
_SWAP = r"(?:استبدل|استبدال|[ات]?بدل|[ات]?غير|تبديل|swap|replace|switch)"
_ADD = r"(?:اضف|[ات]?ضيف|ضف|زود|[ات]?رجع|[ات]?حط|[ات]?سجل|add|restore|register)"
_NOUN = r"(?:ال)?(?:ماده|مواد|مقرر|مقررات)|(?:(?:the|a) )?course"
_POLITE = r"(?:(?:انا|لو سمحت|من فضلك|بعد اذنك|ممكن|عايز[هك]?|عاوز[هك]?|حابب|محتاج[هك]?|اريد|انني|please|i want to|can you|could you)\s+)*"
_EDIT_HELP = r"(?:[ات]?عدل|تعديل|غير|تغيير|edit|change)\s+(?:في?\s+)?(?:الجدول|جدولي|جدول المواد|my schedule)"


def clean_course(text):
    text = re.sub(r"^(?:قصدي|اقصد|كودها|اختار|i mean)\s+", "", text)
    text = re.sub(r"(?:\s+(?:من|في|علي)\s+(?:جدولي|الجدول|التسجيل)|\s+(?:لجدولي|للجدول)|\s+(?:from|to|in) my schedule|\s+(?:لو سمحت|من فضلك|please))+$", "", text)
    text = re.sub(rf"^(?:لي\s+)?(?:(?:{_NOUN})\b\s*)?(?:ب?كود\s+)?", "", text)
    return text.strip(" :،,")


def parse_request(text):
    text = re.sub("^" + _POLITE, "", text)
    if re.search(r"\b(?:حسابي|المحادثه|الشات|الملف|المصاريف|فلوس|الاسم|صوره|الرقم الجامعي|chat|file|account|fees)\b", text):
        return None
    if re.search(r"(?:ميعاد|معاد|موعد|مواعيد|سكشن|شعبه|section|time slot)", text) and re.match(_SWAP + r"|[ات]?عدل", text):
        return {"kind": "section"}
    if re.fullmatch(_EDIT_HELP, text):
        return {"kind": "help"}
    match = re.fullmatch(r"مش (?:عايزه?|عاوزه?)\s+(.+?)\s+(?:في|ف)\s+جدولي", text)
    if match:
        return {"kind": "drop", "old_text": clean_course(match[1])}
    # In “حط X بدل Y” the incoming course comes first.
    match = re.fullmatch(_ADD + r"(?:لي)?\s+(.+?)\s+(?:بدل(?:ا? من)?|مكان|instead of)\s+(.+)", text)
    if match:
        return {"kind": "swap", "old_text": clean_course(match[2]), "new_text": clean_course(match[1])}
    match = re.fullmatch(_DROP + r"(?:لي)?(?:\s+(.*))?", text)
    if match:
        body = match[1] or ""
        pair = re.split(r"\s+و\s*(?:حط|ضيف|سجل|زود)(?:لي)?\s+(?:(?:مكانها|بدالها|بدلها)\s+)?|\s+and add\s+", body, maxsplit=1)
        if len(pair) == 2:
            return {"kind": "swap", "old_text": clean_course(pair[0]),
                    "new_text": clean_course(re.sub(r"\s+(?:مكانها|بدلها|بدالها)$", "", pair[1]))}
        return {"kind": "drop", "old_text": clean_course(body)}
    match = re.fullmatch(_SWAP + r"(?:لي)?(?:\s+(.*))?", text)
    if match:
        body = match[1] or ""
        # Prefer explicit direction markers, then Arabic's attached preposition ب.
        pair = re.split(r"\s+(?:بـ?\s+|(?:الي|بماده|بمقرر|with|for|to)\s+)|\s+ب(?=ال|[a-z])", body, maxsplit=1)
        if len(pair) == 1:
            # "بدّل X بدل Y" has two common readings. Ask for both directions again.
            if re.search(r"\bبدل\b|\bمكان\b", body):
                return {"kind": "swap"}
            return {"kind": "swap", "old_text": clean_course(body)}
        return {"kind": "swap", "old_text": clean_course(pair[0]), "new_text": clean_course(pair[1])}
    # Keep the existing plural registration and catalogue-authoring commands.
    if "|" not in text and not re.match(r"(?:ا?سجل(?:\s*لي)?\s*(?:ال)?(?:مواد|موادي|مقررات)|register (?:my )?courses?\b)", text):
        match = re.fullmatch(_ADD + r"(?:لي)?\s+(.+)", text)
        if match:
            return {"kind": "add", "new_text": clean_course(match[1])}
    return None


def options_text(courses):
    return "\n".join("- " + label(c) for c in courses)


def advance(chat_id, sid, request, ar):
    for field, text_field, action in (("remove", "old_text", "drop"), ("add", "new_text", "add")):
        if request["kind"] not in (action, "swap") or field in request:
            continue
        dropping = field == "remove"
        pool = enrollment.timetable(sid)["courses"] if dropping else enrollment.list_courses(student_id=sid)
        if not pool:
            return ("جدولك فاضي في الترم ده." if ar else "Your schedule is empty this term.") if dropping else (
                "مفيش مواد مطروحة لهذا الترم." if ar else "No courses are offered this term.")
        query = request.get(text_field, "")
        exact, suggestions = course_matches(query, pool)
        if len(exact) == 1:
            request[field] = exact[0]["code"]
            continue
        request["waiting"] = text_field
        choices = suggestions or pool
        request['choices'] = [c['code'] for c in choices]
        enrollment.save_edit(chat_id, sid, request)
        question = (("أنهي مادة عايز تسحبها من جدولك؟" if dropping else "أنهي مادة عايز تضيفها لجدولك؟")
                    if ar else ("Which registered course should I withdraw?" if dropping else "Which course should I add?"))
        if query:
            if dropping and not exact and course_matches(query, enrollment.list_courses(student_id=sid))[0]:
                question = ("المادة دي مش مسجّلة في جدولك. " if ar else "That course is not registered. ") + question
                suggestions = []
            question += (" محتاج تحدد المادة بالكود." if ar else " Please specify the course code.")
        question += (' اكتب الاسم، الكود، أو رقم الاختيار.' if ar else ' Reply with a name, code, or option number.')
        return question + "\n\n" + '\n'.join(f'{i}. {label(c)}' for i, c in enumerate(choices, 1))
    request.pop("waiting", None)
    try:
        ref, preview = enrollment.save_edit(chat_id, sid, request, review=True)
    except ValueError as exc:
        from .course_advice import explain
        return explain(sid, exc, [request['add']] if request.get('add') else [], request.get('remove'), ar)
    rows = [("مراجعة تعديل جدولك" if ar else "Review your schedule change")]
    if preview["old"]:
        rows.append(("سحب " if ar else "Withdraw ") + label(preview["old"]))
    if preview["new"]:
        rows.append(("إضافة " if ar else "Add ") + label(preview["new"]))
        if preview['new'].get('section'):
            from core.sections import describe
            rows.append('مواعيد تجريبية: ' + describe(preview['new']))
    before, after = preview["before"], preview["after"]
    rows.append(f"الساعات قبل التعديل {before:g}، وبعده {after:g}." if ar else f"Credits before {before:g}, after {after:g}.")
    rows.append((f"للتنفيذ اكتب `أكد التعديل {ref}`، أو اكتب «إلغاء التعديل»." if ar else
                 f"Type `confirm edit {ref}` to apply, or ‘cancel edit’."))
    return "\n\n".join(rows)


def respond(message, chat_id, sid, ar):
    text = normalize(message)
    correction = re.fullmatch(r'(?:لا\s+)?(?:قصدي|اقصد|انا اقصد)\s+(.+)', text)
    if correction:
        old = enrollment.current_edit(chat_id, sid)
        if old and not old['done']:
            request = dict(old['request'])
            request.setdefault('kind', 'swap' if request.get('remove') and request.get('add') else 'drop' if request.get('remove') else 'add')
            target = 'old_text' if request.get('remove') else 'new_text'
            request.pop('remove' if target == 'old_text' else 'add', None)
            request[target] = clean_course(correction[1])
            enrollment.cancel_edit(chat_id, sid)
            return advance(chat_id, sid, request, ar)
    if text in {"الغاء التعديل", "الغي التعديل", "الغي الطلب", "خلاص بلاش", "cancel edit"}:
        canceled = enrollment.cancel_edit(chat_id, sid)
        return (("اتلغى طلب التعديل." if ar else "Edit canceled.") if canceled else
                ("مفيش تعديل معلّق." if ar else "No pending edit."))
    confirm = re.fullmatch(r"(?:اكد (?:التعديل|السحب|التبديل)|تاكيد التعديل|confirm edit)(?:\s+(.+))?", text)
    if confirm:
        if not re.fullmatch(r"[a-f0-9]{10}", confirm[1] or ""):
            return "انسخ أمر التأكيد برقم الطلب من رسالة المراجعة." if ar else "Copy the confirmation command with its reference."
        changed = enrollment.confirm_edit(chat_id, sid, confirm[1])
        lead = ("تم تعديل جدولك." if ar else "Schedule updated.") if changed else (
            "التعديل ده اتنفّذ قبل كده." if ar else "This change was already applied.")
        return lead + "\n\n" + registration_summary({"table": enrollment.timetable(sid)}, ar)
    help_text = ("تقدر تسحب مادة، ترجعها، أو تبدّلها بمادة مطروحة. مثلًا «شيل الفيزياء من جدولي» أو "
                 "«بدّل المادة القديمة بالمادة الجديدة». اكتب اسم المادة أو كودها."
                 if ar else "You can withdraw, add or swap a course. Try ‘drop Physics’ or ‘swap OLD for NEW’.")
    if re.search(r"\b(?:لو|ازاي|كيف|هل|ينفع|what if|how|can i)\b", text) and re.search(_DROP + "|" + _SWAP, text) and not re.match(r"(?:انا )?لو سمحت\b", text):
        return help_text
    if re.search(r"(?:مش|لا|بلاش|مات|مت|ما ت|don't|do not|don't want to)\s*(?:(?:عايزه?|عاوزه?|اريد)\s+)?(?:ا?[تح]?(?:سحب|حذف|شيل|بدل|مسح)|drop|remove|swap)", text):
        return "جدولك زي ما هو. لإلغاء طلب معلّق اكتب «إلغاء التعديل»." if ar else "Your schedule is unchanged. Use ‘cancel edit’ to discard a pending request."
    compound = re.fullmatch(_POLITE + _DROP + r'\s+(.+?)\s+و(?:حط|ضيف|سجل)\s+(?:مكانها|بدالها|بدلها)\s+(.+)', text)
    if compound:
        replacement = clean_course(compound[2])
        if re.search(r'مناسب|اي ماده|اي مقرر|بديل', replacement):
            replacement = ''  # Never choose a replacement when the student has not named it.
        return advance(chat_id, sid, {'kind': 'swap', 'old_text': clean_course(compound[1]), 'new_text': replacement}, ar)
    pronoun = re.fullmatch(_POLITE + r'(شيلها|احذفها|اسحبها|بدلها|drop it|swap it)(?:\s+(?:من جدولي|ب(?:ماده)?\s*(.+)))?', text)
    if pronoun:
        old = enrollment.current_edit(chat_id, sid)
        request = {'kind': 'swap' if pronoun[1] in ('بدلها', 'swap it') else 'drop'}
        # Only a pending, explicitly resolved outgoing course is a reliable referent.
        if old and not old['done'] and old['request'].get('remove'):
            request['remove'] = old['request']['remove']
        if pronoun[2]:
            request['new_text'] = clean_course(pronoun[2])
        return advance(chat_id, sid, request, ar)
    replacement = re.fullmatch(_POLITE + r"(?:حط|احط|ضيف|اضيف|سجل|اسجل)\s+(?:مكانها|بدالها|بدلها)\s+(.+)", text)
    if replacement:
        edit = enrollment.current_edit(chat_id, sid)
        if edit and edit["request"].get("waiting") == "new_text":
            request = edit["request"]
            request["new_text"] = clean_course(replacement[1])
            return advance(chat_id, sid, request, ar)
        return help_text
    request = parse_request(text)
    if request:
        if request["kind"] == "section":
            return ("الشُعب التجريبية متاحة. اكتب «اعرض شعب» واسم المادة، أو «انقل الفيزياء لوقت متأخر»، أو «عايز الخميس فاضي». هنعرض المراجعة قبل التأكيد."
                    if ar else "Simulated sections are available. Ask to view a course's sections or move it later; review before confirming.")
        if request["kind"] == "help":
            return help_text + "\n\n" + registration_summary({"table": enrollment.timetable(sid)}, ar)
        enrollment.cancel_edit(chat_id, sid)
        return advance(chat_id, sid, request, ar)
    if re.search(r"\b(?:تعديل|اعدل|تبديل|سحب|احذف|انسحب|اشيل)\b", text) and re.search(r"جدول|المواد|ماده|المقرر", text):
        return help_text
    return None


def clarify(message, chat_id, sid, ar):
    edit = enrollment.current_edit(chat_id, sid)
    if not edit or edit["review"] or edit["done"]:
        return None
    request = edit["request"]
    answer = normalize(message)
    # Resolve only against the choices actually shown in this conversation.
    ordinals = {'الاولي': 1, 'الاول': 1, 'اول واحده': 1, 'التانيه': 2,
                'الثانيه': 2, 'التاني': 2, 'تاني واحده': 2, 'التالته': 3, 'الثالثه': 3}
    selection = re.sub(r'^(?:بدلها ب|بدلها بال|حط مكانها |اختار رقم |اختار |اختيار |رقم |الماده رقم )', '', answer)
    if selection in {'تانيه', 'ثانيه', 'اولي', 'اول', 'تالتة', 'تالته'}:
        selection = 'ال' + selection
    index = int(selection) if re.fullmatch(r'\d{1,3}', selection) else ordinals.get(selection)
    if index is not None:
        choices = request.get('choices', [])
        if not 1 <= index <= len(choices):
            return ('الرقم ده مش ضمن الاختيارات. اكتب كود المادة أو رقمًا من القائمة.' if ar else
                    'That option is not on the list. Reply with a listed number or course code.')
        request[request['waiting']] = choices[index - 1]
        return advance(chat_id, sid, request, ar)
    # “Add X” answers the pending replacement question instead of losing
    # the already selected outgoing course and starting an unrelated addition.
    parsed = parse_request(answer)
    if parsed and parsed['kind'] == 'add' and request['waiting'] == 'new_text':
        request['new_text'] = re.sub(r'^(?:مكانها|بدالها|بدلها)\s+', '', parsed['new_text'])
        return advance(chat_id, sid, request, ar)
    if parsed:
        return None  # A distinct operation starts its own request.
    if answer in {'ايوه', 'اه', 'تمام', 'ماشي', 'yes', 'ok'}:
        return ('لسه محتاج تحدد المادة بالاسم أو الكود أو رقم الاختيار؛ ما اتنفّذش أي تعديل.' if ar else
                'Please choose a course by name, code, or option number. Nothing has changed.')
    correction = bool(re.match(r'^(?:لا\s+)?(?:قصدي|اقصد|انا اقصد)\s+', answer))
    answer = re.sub(r'^(?:لا\s+)?(?:قصدي|اقصد|انا اقصد)\s+', '', answer)
    query = clean_course(answer)
    courses = enrollment.timetable(sid)["courses"] if request["waiting"] == "old_text" else enrollment.list_courses(student_id=sid)
    exact, suggestions = course_matches(query, courses)
    explicit_answer = re.match(r"^(?:قصدي|اقصد|كودها|اختار|ماده|الماده|i mean)\b", answer)
    if not (exact or suggestions or explicit_answer or correction or re.fullmatch(r"[a-z]{1,8}\s*\d+[a-z\d]*", query)):
        return None
    request[request["waiting"]] = query
    return advance(chat_id, sid, request, ar)

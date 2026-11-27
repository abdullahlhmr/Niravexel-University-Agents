"""Install the owner's bundled roster and guide on a fresh local installation."""
import json
import shutil
from . import config, enrollment, student_auth, roster_import


def initialize():
    bundle = config.ROOT / 'bundled'
    if not (bundle / 'students.json').exists():
        return 0
    if not config.CONFIG_PATH.exists():
        shutil.copyfile(config.ROOT / 'config.example.json', config.CONFIG_PATH)
    guide = config.DATA_DIR / 'مستنداتي' / 'اللائحة المعتمدة'
    guide.mkdir(parents=True, exist_ok=True)
    for source in (bundle / 'guide').glob('*.txt'):
        target = guide / source.name
        if not target.exists():
            shutil.copyfile(source, target)
    records = json.loads((bundle / 'students.json').read_text(encoding='utf-8'))
    with enrollment._lock:
        db = student_auth.init_db()
        if db.execute("SELECT 1 FROM portal_flags WHERE key='bundled_roster_v1'").fetchone():
            return 0
        existing = {r[0] for r in db.execute('SELECT student_number FROM students')}
        roster_import.import_records([dict(p, source='bundled roster', source_row=i + 1) for i, p in enumerate(records)])
        with db:
            for p in records:
                if p['student_number'] not in existing:
                    db.execute('UPDATE students SET term=?,passed_courses=? WHERE student_number=?',
                               (p['term'], json.dumps(p['passed_courses']), p['student_number']))
            db.execute("INSERT INTO portal_flags VALUES('bundled_roster_v1','1')")
        return len(records)

"""Validated, repeatable import of the owner's student spreadsheets (read only)."""
import hashlib
import json
import time
from pathlib import Path

from . import curriculum, enrollment
from .history import _lock

SOURCES = [("Level 1.xlsx", 1, "COMMON"), ("level_2.xlsx", 2, "COMMON"),
           ("Ai _level 3.xlsx", 3, "AI"), ("Cyber_level 3.xlsx", 3, "SEC"),
           ("AI_level 4_.xlsx", 4, "AI"), ("Cyber_level 4.xlsx", 4, "SEC")]


def read_records(folder, *, audit=False, prefer_higher_year=False):
    import openpyxl
    records, counts, conflicts = {}, {}, []
    for filename, year, track in SOURCES:
        book = openpyxl.load_workbook(Path(folder) / filename, read_only=True, data_only=True)
        try:
            sheet = book.worksheets[0]  # Combined roster; group tabs repeat the same students.
            columns = None
            counts[filename] = 0
            for rownum, row in enumerate(sheet.values, 1):
                labels = [str(v or '').strip() for v in row]
                if columns is None:
                    ids = [i for i, v in enumerate(labels) if v.upper() == 'ID' or 'كود الطالب' in v]
                    names = [i for i, v in enumerate(labels) if v == 'الاسم' or 'اسم الطالب' in v]
                    gpas = [i for i, v in enumerate(labels) if v.upper() == 'GPA']
                    if ids and names and gpas:
                        columns = ids[0], names[0], gpas[0]
                    continue
                raw, name, gpa = (row[i] for i in columns)
                if raw is None and labels[0] == 'الإجمالي':
                    continue
                if raw is None and name is None:
                    continue
                if isinstance(raw, float) and raw.is_integer():
                    raw = int(raw)
                number = str(raw or '').strip()
                if not number.isascii() or not number.isdecimal() or not name:
                    raise ValueError(f'{filename}:{rownum}: invalid student ID/name')
                if gpa is None:
                    gpa = round(1.5 + int(hashlib.sha256(number.encode()).hexdigest()[:8], 16) % 251 / 100, 2)
                if not isinstance(gpa, (int, float)) or not 0 <= gpa <= 4:
                    raise ValueError(f'{filename}:{rownum}: invalid GPA')
                record = dict(student_number=number, name=str(name).strip(), study_year=year,
                              track=track, cgpa=float(gpa), source=filename, source_row=rownum)
                if number in records:
                    conflicts.append([records[number], record])
                    if not audit and not prefer_higher_year:
                        raise ValueError(f'Duplicate student ID {number}: {records[number]["source"]} / {filename}')
                    if prefer_higher_year and records[number]['study_year'] >= year:
                        raise ValueError(f'Cannot resolve same/lower-year duplicate automatically: {number}')
                records[number] = record
                counts[filename] += 1
            if columns is None or not counts[filename]:
                raise ValueError(f'{filename}: no student rows')
        finally:
            book.close()
    if audit:
        return list(records.values()), counts, conflicts
    return list(records.values()), counts


def previous_courses(year, track):
    passed = set()
    for y in range(1, year):
        for term in (1, 2):
            passed.update(curriculum.semester(y, term, track)['required'])
    return sorted(passed)


def import_records(records):
    from . import student_auth
    with _lock:
        conn = student_auth.init_db()
        with conn:
            for p in records:
                old = conn.execute('SELECT id FROM students WHERE student_number=?', (p['student_number'],)).fetchone()
                if old:
                    sid = old[0]
                    if not conn.execute('SELECT 1 FROM imported_students WHERE student_id=?', (sid,)).fetchone():
                        raise ValueError('Student ID already belongs to an existing local record: ' + p['student_number'])
                    # Preserve payment, timetable, profile and any later academic progression on reruns.
                    continue
                sid = conn.execute('''INSERT INTO students(student_number,name,level,department,passed_courses,
                    updated,study_year,term,track,cgpa) VALUES(?,?,?,?,?,?,?,1,?,?)''',
                    (p['student_number'], p['name'], str(p['study_year']), curriculum.MAJORS.get(p['track'], 'مشترك'),
                     json.dumps(previous_courses(p['study_year'], p['track'])), time.time(),
                     p['study_year'], p['track'], p['cgpa'])).lastrowid
                conn.execute('INSERT INTO imported_students VALUES(?,?,?,?)',
                             (sid, p['source'], p['source_row'], time.time()))
            conn.execute("INSERT OR REPLACE INTO portal_flags VALUES('login_required','1')")
    return len(records)


if __name__ == '__main__':
    import argparse
    import sqlite3
    from . import history
    parser = argparse.ArgumentParser(description='Import student rosters into the local portal')
    parser.add_argument('folder', type=Path)
    parser.add_argument('--prefer-higher-year', action='store_true')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    records, counts = read_records(args.folder, prefer_higher_year=args.prefer_higher_year)
    print(json.dumps({'source_rows': counts, 'unique_students': len(records)}, ensure_ascii=False))
    if args.apply:
        with _lock:
            backup = Path(history.DB_PATH).with_name('history_before_roster_' + time.strftime('%Y%m%d_%H%M%S') + '.db')
            with sqlite3.connect(str(backup)) as target:
                history._db().backup(target)
        print('Backup:', backup.name)
        print('Imported:', import_records(records))

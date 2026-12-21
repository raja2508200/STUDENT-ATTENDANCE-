from .models import *
from .repositories import rows, require, public
from .storage import UpdateOne

def audit(db, actor, action, before, after, reason='', mongo_session=None):
    db.audit_logs.insert_one(dict(auditId=uid(), actor=actor, action=action, before=before,
                                  after=after, reason=reason, createdAt=now()), **({'session':mongo_session} if mongo_session else {}))

def add_student(db, data, response_id=None, form_id=None):
    values = student_data(data)
    require(db, 'batches', 'batchId', values['batchId'])
    record = dict(values, studentId=uid(), googleResponseId=response_id, googleFormId=form_id, createdAt=now(), updatedAt=now(),
                  enrollmentHistory=[dict(batchId=values['batchId'], start=values['enrollmentDate'], end=None)])
    db.students.insert_one(record)
    return public(record)

def eligible(student, batch, date):
    return any(h['batchId'] == batch and h['start'] <= date and (not h.get('end') or date < h['end'])
               for h in student.get('enrollmentHistory', []))

def roster(db, batch, date):
    saved = {a['studentId'] for a in db.attendance.find({'batchId': batch, 'attendanceDate': date})}
    calendar = db.class_days.find_one({'batchId': batch, 'date': date}) or {}
    participants = None
    if calendar.get('kind') == 'test':
        participants = set(calendar.get('participantIds', [r['studentId'] for r in rows(db.student_test_status, {'testId': calendar.get('testId'), 'completed': True})]))
    return [s for s in rows(db.students) if (participants is None or s['studentId'] in participants) and eligible(s, batch, date) and
            (s['status'] == 'active' or s['studentId'] in saved or date < s.get('deactivatedDate', '0000'))]

def attendance_view(db, batch, date):
    require(db, 'batches', 'batchId', batch)
    day(date)
    records = rows(db.attendance, {'batchId': batch, 'attendanceDate': date})
    statuses = {r['studentId']: r['status'] for r in records}
    students = [dict(s, attendanceStatus=statuses.get(s['studentId'], 'unmarked')) for s in roster(db, batch, date)]
    present = [s for s in students if s['attendanceStatus'] == 'present']
    absent = [s for s in students if s['attendanceStatus'] == 'absent']
    marked = len(present) + len(absent)
    class_day = public(db.class_days.find_one({'batchId': batch, 'date': date}))
    return dict(students=students, present=present, absent=absent, total=len(students),
                presentCount=len(present), absentCount=len(absent), unmarked=len(students)-marked,
                percentage=round(len(present)/marked*100, 2) if marked else None,
                submittedAt=class_day.get('submittedAt') if class_day else None, classDay=class_day)

def save_attendance(db, data, actor, use_transactions=True):
    batch, date = text(data, 'batchId'), day(data.get('date'))
    require(db, 'batches', 'batchId', batch)
    if date > today():
        raise Invalid('Attendance cannot be submitted for a future date.')
    class_day = db.class_days.find_one({'batchId': batch, 'date': date})
    completed_notes = (class_day or {}).get('completedNotes', [])
    homework_required = data.get('homeworkRequired', (class_day or {}).get('homeworkRequired', False))
    if not isinstance(homework_required, bool):
        raise Invalid('Choose whether homework is required.')
    if 'completedNoteIds' in data:
        note_ids = data['completedNoteIds']
        if not isinstance(note_ids, list) or any(not isinstance(n, str) for n in note_ids) or len(note_ids) != len(set(note_ids)):
            raise Invalid('Select valid completed notes.')
        saved_notes = {n['fileId']: n for n in completed_notes}
        completed_notes = []
        for fid in note_ids:
            note = db.learning_files.find_one({'fileId': fid, 'batchId': batch, 'kind': 'notes'})
            if note:
                completed_notes.append(dict(fileId=fid, title=note.get('title') or note['filename'], filename=note['filename']))
            elif fid in saved_notes:
                completed_notes.append(saved_notes[fid])
            else:
                raise Invalid('Completed notes must belong to this batch and use the Notes category.')
    if class_day and class_day.get('kind') not in ('class', 'test'):
        raise Invalid('This is a holiday or non-class day.')
    students = roster(db, batch, date)
    marks = data.get('marks', {})
    if not students or not isinstance(marks, dict) or set(marks) != {s['studentId'] for s in students} or any(v not in ('present', 'absent') for v in marks.values()):
        raise Invalid('Mark every eligible student Present or Absent before submitting.')
    previous = rows(db.attendance, {'batchId': batch, 'attendanceDate': date})
    reason = text(data, 'reason', 500, False)
    if previous and (not reason or data.get('confirmOverwrite') is not True):
        raise Invalid('Confirm overwrite and provide a correction reason.')
    # A per-day database lease serializes writers. Failed/abandoned leases expire after 60 seconds.
    from datetime import timedelta
    stamp = now()
    db.class_days.update_one({'batchId': batch, 'date': date}, {'$setOnInsert': {'kind': 'class', 'version': 0}}, upsert=True)
    cutoff = (datetime.now(timezone.utc)-timedelta(seconds=60)).isoformat()
    lock = db.class_days.find_one_and_update({'batchId': batch, 'date': date,
        '$or': [{'lockedAt': {'$exists': False}}, {'lockedAt': {'$lt': cutoff}}]}, {'$set': {'lockedAt': stamp}})
    if lock is None:
        raise Invalid('Another submission is in progress. Reload and retry.')
    try:
        if lock.get('kind') not in ('class', 'test'):
            raise Invalid('This date was changed to a non-class day. Reload attendance.')
        # Recheck after acquiring lease to reject stale first submissions.
        if db.attendance.count_documents({'batchId': batch, 'attendanceDate': date}) and not (reason and data.get('confirmOverwrite') is True):
            raise Invalid('Attendance was already submitted. Reload and enter a correction reason.')
        operations = [UpdateOne({'batchId': batch, 'studentId': sid, 'attendanceDate': date},
            {'$set': {'status': status, 'updatedAt': stamp, 'updatedBy': actor}, '$setOnInsert': {'createdAt': stamp}}, upsert=True)
            for sid, status in marks.items()]
        def persist(mongo_session=None):
            options={'session':mongo_session} if mongo_session else {}
            db.attendance.bulk_write(operations, ordered=True, **options)
            audit(db, actor, 'attendance.save', previous, dict(batchId=batch, date=date, marks=marks, completedNotes=completed_notes, homeworkRequired=homework_required), reason, mongo_session)
            db.class_days.update_one({'batchId': batch, 'date': date}, {'$set': dict(submittedAt=stamp, completedNotes=completed_notes, homeworkRequired=homework_required, **({'participantIds': list(marks)} if lock.get('kind') == 'test' else {})), '$inc': {'version': 1}}, **options)
        if use_transactions:
            with db.transaction():
                persist()
        else:
            persist()
    finally:
        db.class_days.update_one({'batchId': batch, 'date': date}, {'$unset': {'lockedAt': ''}})
    return attendance_view(db, batch, date)

def matrix(db, batch):
    require(db, 'batches', 'batchId', batch)
    tests = rows(db.tests, {'batchId': batch})
    students = [s for s in rows(db.students) if any(h['batchId']==batch for h in s.get('enrollmentHistory',[]))]
    states = rows(db.student_test_status, {'testId': {'$in': [t['testId'] for t in tests]}})
    return dict(tests=tests, students=students, statuses=states)

def reports(db, filters):
    start, end = day(filters.get('start', '2000-01-01')), day(filters.get('end', today()))
    if start > end:
        raise Invalid('Start date must precede end date.')
    batch, sid = filters.get('batchId'), filters.get('studentId')
    status = filters.get('status', '')
    if status not in ('', 'present', 'absent'):
        raise Invalid('Attendance status must be present or absent.')
    attendance_rows = []
    student_rows = rows(db.students, {'studentId': sid} if sid else {})
    batches = {b['batchId']: b['name'] for b in rows(db.batches)}
    days = rows(db.class_days, {'date': {'$gte': start, '$lte': end}, **({'batchId': batch} if batch else {})})
    daily, absents, student_reports, test_rows = [], [], [], []
    for d in sorted(days, key=lambda x: x['date']):
        view = attendance_view(db, d['batchId'], d['date'])
        if sid:
            view['students'] = [s for s in view['students'] if s['studentId'] == sid]
        ss = view['students']
        if d['kind'] in ('class', 'test'):
            attendance_rows.extend(dict(date=d['date'], batch=batches.get(d['batchId']), batchId=d['batchId'],
                studentId=s['studentId'], fullName=s['fullName'], mobileNumber=s['mobileNumber'],
                email=s['email'], status=s['attendanceStatus'], coveredNotes=', '.join(n.get('title', '') + ' (' + n.get('filename', '') + ')' for n in d.get('completedNotes', [])), homeworkRequired=d.get('homeworkRequired', False)) for s in ss
                if s['attendanceStatus'] in ('present', 'absent') and (not status or s['attendanceStatus'] == status))
        p = sum(s['attendanceStatus'] == 'present' for s in ss)
        a = sum(s['attendanceStatus'] == 'absent' for s in ss)
        daily.append(dict(date=d['date'], batch=batches.get(d['batchId']), batchId=d['batchId'], kind=d['kind'],
            coveredNotes=', '.join(n.get('title', '') + ' (' + n.get('filename', '') + ')' for n in d.get('completedNotes', [])), homeworkRequired=d.get('homeworkRequired', False),
            total=p+a, present=p, absent=a, unmarked=len(ss)-p-a if d['kind'] in ('class', 'test') else 0,
            attendanceRate=round(100*p/(p+a), 2) if p+a and d['kind'] in ('class', 'test') else None,
            absentNames=', '.join(s['fullName'] for s in ss if s['attendanceStatus']=='absent')))
        absents.extend(dict(date=d['date'], batch=batches.get(d['batchId']), fullName=s['fullName'],
                            mobileNumber=s['mobileNumber'], email=s['email']) for s in ss if s['attendanceStatus']=='absent' and d['kind'] in ('class', 'test'))
    for s in student_rows:
        histories = s.get('enrollmentHistory', [])
        relevant_batches = {h['batchId'] for h in histories if not batch or h['batchId']==batch}
        if not relevant_batches:
            continue
        class_dates = {(d['batchId'],d['date']) for d in days if d['kind'] in ('class', 'test') and d.get('submittedAt') and eligible(s,d['batchId'],d['date']) and (d['kind'] != 'test' or any(r['studentId'] == s['studentId'] for r in roster(db,d['batchId'],d['date'])))}
        marks = [a for a in rows(db.attendance, {'studentId': s['studentId'], 'attendanceDate': {'$gte': start, '$lte': end}})
                 if (a['batchId'],a['attendanceDate']) in class_dates]
        p = sum(a['status']=='present' for a in marks)
        assigned = [t for t in rows(db.tests, {'batchId': {'$in': list(relevant_batches)}, 'scheduledDate': {'$gte': start, '$lte': end}})
                    if eligible(s,t['batchId'],t['scheduledDate'])]
        completed=0
        for t in assigned:
            state = db.student_test_status.find_one({'studentId': s['studentId'], 'testId': t['testId']}) or {}
            done = state.get('completed', False)
            completed += int(done)
            test_rows.append(dict(studentId=s['studentId'],testId=t['testId'],fullName=s['fullName'], batch=batches.get(t['batchId']), testName=t['testName'],
                                  scheduledDate=t['scheduledDate'], completed=done, completedAt=state.get('completedAt'), notes=state.get('notes',''),marks=state.get('marks'),maxMarks=state.get('maxMarks')))
        student_reports.append(dict(studentId=s['studentId'], fullName=s['fullName'], mobileNumber=s['mobileNumber'], email=s['email'],
            batch=batches.get(batch or s['batchId']), eligibleDays=len(class_dates), presentDays=p, absentDays=len(marks)-p,
            attendancePercentage=round(100*p/len(marks),2) if marks else None,
            totalTests=len(assigned), completedTests=completed, pendingTests=len(assigned)-completed,
            testPercentage=round(100*completed/len(assigned),2) if assigned else None))
    return dict(students=student_reports, daily=daily, absent=absents, attendance=attendance_rows, tests=test_rows,
                summary=[dict(students=len(student_reports), present=sum(x['present'] for x in daily), absent=sum(x['absent'] for x in daily),
                              completedTests=sum(s['completedTests'] for s in student_reports), pendingTests=sum(s['pendingTests'] for s in student_reports))])

import os
import secrets
import re
import io
import zipfile
import base64
import json
from werkzeug.utils import secure_filename
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from flask import Blueprint, current_app, request, jsonify, session, redirect, send_file
from werkzeug.security import check_password_hash, generate_password_hash
from .models import *
from .repositories import rows, require, public
from .services import *
from . import google_service
from googleapiclient.errors import HttpError
from google.auth.exceptions import GoogleAuthError
from oauthlib.oauth2 import OAuth2Error
from cryptography.fernet import InvalidToken

api = Blueprint('api', __name__)
def db(): return current_app.extensions['db']
def ok(data, status=200): return jsonify(data=data), status
def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict): raise Invalid('A JSON object is required.')
    return value

@api.get('/health')
def health():
    db().command('ping')
    return ok({'status':'ok'})

@api.get('/auth/csrf')
def csrf():
    session.setdefault('csrf', secrets.token_urlsafe(32))
    return ok({'csrfToken':session['csrf']})

@api.post('/auth/setup')
def setup_account():
    configured = os.getenv('SETUP_TOKEN', '')
    supplied = request.headers.get('X-Setup-Token', '')
    if len(configured) < 32 or not secrets.compare_digest(configured, supplied):
        return jsonify(error={'message':'Setup is disabled or the setup token is incorrect.'}), 403
    data = body()
    email = text(data, 'email').lower()
    password = str(data.get('password', ''))
    if len(password) < 12:
        raise Invalid('Use a password of at least 12 characters.')
    password_hash = generate_password_hash(password)
    with db().transaction():
        if db().users.count_documents({}):
            return jsonify(error={'message':'An account already exists. Sign in instead.'}), 409
        db().users.insert_one(dict(userId=uid(),email=email,passwordHash=password_hash,role='trainer',createdAt=now()))
    return ok({'created': True}, 201)

@api.post('/auth/login')
def login():
    data=body()
    if not secrets.compare_digest(request.headers.get('X-CSRF-Token',''),session.get('csrf','missing')):
        return jsonify(error={'message':'Refresh this page before signing in.'}),403
    email=text(data,'email').lower()
    # Persistent rate limit also works across WSGI workers.
    key=f"{request.remote_addr}:{email}"
    stamp=now()
    since=(datetime.now(timezone.utc)-timedelta(minutes=15)).isoformat()
    db().login_attempts.delete_many({'createdAt':{'$lt':since}})
    if db().login_attempts.count_documents({'key':key}) >= 10:
        return jsonify(error={'message':'Too many attempts. Retry in 15 minutes.'}),429
    db().login_attempts.insert_one({'key':key,'createdAt':stamp})
    user=db().users.find_one({'email':email})
    if not user:
        matches = rows(db().students, {'email': email, 'status': 'active'})
        if matches and all(secrets.compare_digest(s['mobileNumber'], str(data.get('password',''))) for s in matches):
            session.clear()
            session.update(userId=matches[0]['studentId'], studentId=matches[0]['studentId'], csrf=secrets.token_urlsafe(32))
            session.permanent=True
            return ok({'email':email,'role':'student','csrfToken':session['csrf']})
    valid=check_password_hash(user['passwordHash'] if user else generate_password_hash(secrets.token_hex(16)), str(data.get('password','')))
    if not user or not valid:
        return jsonify(error={'message':'Invalid email or password.'}),401
    session.clear()
    session.update(userId=user['userId'], csrf=secrets.token_urlsafe(32))
    session.permanent=True
    return ok({'email':email,'role':user.get('role'),'csrfToken':session['csrf']})

@api.get('/auth/me')
def me():
    if session.get('studentId'):
        student=require(db(),'students','studentId',session['studentId'])
        return ok({'email':student['email'],'role':'student','csrfToken':session['csrf']})
    user=require(db(),'users','userId',session['userId'])
    return ok({'email':user['email'],'role':user.get('role'),'csrfToken':session['csrf']})

@api.post('/auth/logout')
def logout():
    session.clear()
    return ok({'signedOut':True})

@api.get('/batches')
def batches(): return ok(rows(db().batches))

@api.post('/batches')
def new_batch():
    record=dict(batchId=uid(),name=text(body(),'name'),createdAt=now())
    db().batches.insert_one(record)
    return ok(public(record),201)

@api.delete('/batches/<batch_id>')
def delete_batch(batch_id):
    database = db()
    with database.transaction():
        batch = require(database, 'batches', 'batchId', batch_id)
        if body().get('confirmDelete') is not True:
            raise Invalid('Confirm permanent batch deletion.')
        students = [s for s in rows(database.students) if s['batchId'] == batch_id or
                    any(h['batchId'] == batch_id for h in s.get('enrollmentHistory', []))]
        if any(s['batchId'] != batch_id or any(h['batchId'] != batch_id for h in s.get('enrollmentHistory', [])) for s in students):
            return jsonify(error={'message': 'This batch has students transferred between batches. Deletion is blocked to preserve their history.'}), 409
        test_ids = [t['testId'] for t in rows(database.tests, {'batchId': batch_id})]
        form_ids = [f['formId'] for f in rows(database.google_forms, {'batchId': batch_id})]
        database.test_files.delete_many({'testId': {'$in': test_ids}})
        database.student_test_status.delete_many({'testId': {'$in': test_ids}})
        for collection in ('google_sync_state', 'google_response_reviews'):
            database[collection].delete_many({'formId': {'$in': form_ids}})
        for collection in ('attendance', 'class_days', 'students', 'tests', 'google_forms'):
            database[collection].delete_many({'batchId': batch_id})
        database.batches.delete_many({'batchId': batch_id})
        database.learning_files.delete_many({'batchId': batch_id})
        database.attendance_requests.delete_many({'batchId': batch_id})
        audit(database, session['userId'], 'batch.delete', batch, None)
    return ok({'deletedBatchId': batch_id})


@api.get('/students')
def students():
    query={}
    if request.args.get('batchId'): query['batchId']=request.args['batchId']
    if request.args.get('status') in ('active','inactive'): query['status']=request.args['status']
    search=request.args.get('search','').strip()
    if search:
        import re
        query['$or']=[{field:{'$regex':re.escape(search),'$options':'i'}} for field in ('fullName','email','mobileNumber')]
    try:
        page=max(1,int(request.args.get('page',1))); limit=min(500,max(1,int(request.args.get('limit',50))))
    except ValueError: raise Invalid('Invalid pagination.')
    return ok(dict(items=[public(s) for s in db().students.find(query).sort('fullName',1).skip((page-1)*limit).limit(limit)],
                   total=db().students.count_documents(query),page=page,limit=limit))

@api.post('/students')
def new_student():
    record=add_student(db(),body())
    audit(db(),session['userId'],'student.create',None,record)
    return ok(record,201)

@api.patch('/students/<sid>')
def edit_student(sid):
    old=require(db(),'students','studentId',sid)
    data=body()
    values=student_data(dict(old,**data))
    require(db(),'batches','batchId',values['batchId'])
    history=deepcopy(old.get('enrollmentHistory',[]))
    if values['enrollmentDate']!=old['enrollmentDate']:
        raise Invalid('Enrollment date is immutable once registered; use batch transfer with an effective date.')
    if values['batchId']!=old['batchId']:
        if old['status']!='active' or values['status']!='active':
            raise Invalid('Reactivate the student before transferring to another batch.')
        effective=day(data.get('effectiveDate',today()))
        if effective < today(): raise Invalid('Batch transfers cannot be backdated.')
        history[-1]['end']=effective
        history.append(dict(batchId=values['batchId'],start=effective,end=None))
    if values['status']!=old['status']:
        if values['status']=='inactive':
            values['deactivatedDate']=today()
            history[-1]['end']=(datetime.now(ZoneInfo('Asia/Kolkata')).date()+timedelta(days=1)).isoformat()
        else:
            history.append(dict(batchId=values['batchId'],start=today(),end=None))
            values['deactivatedDate']=None
    values.update(updatedAt=now(),enrollmentHistory=history)
    db().students.update_one({'studentId':sid},{'$set':values})
    audit(db(),session['userId'],'student.update',old,values)
    return ok(public(db().students.find_one({'studentId':sid})))

@api.delete('/students/<sid>')
def delete_student(sid):
    database = db()
    data = body()
    with database.transaction():
        student = require(database, 'students', 'studentId', sid)
        if data.get('confirmName') != student['fullName']:
            raise Invalid('Enter the student name to confirm deletion.')
        database.attendance.delete_many({'studentId': sid})
        database.student_test_status.delete_many({'studentId': sid})
        for calendar in rows(database.class_days):
            if sid in calendar.get('participantIds', []):
                database.class_days.update_one({'batchId': calendar['batchId'], 'date': calendar['date']},
                    {'$set': {'participantIds': [p for p in calendar['participantIds'] if p != sid]}})
        database.students.delete_many({'studentId': sid})
        database.attendance_requests.delete_many({'studentId': sid})
        audit(database, session['userId'], 'student.delete', student, None)
    return ok({'deletedStudentId': sid})

@api.get('/students/<sid>')
def profile(sid):
    student=require(db(),'students','studentId',sid)
    tests=[]
    for test in rows(db().tests):
        if eligible(student,test['batchId'],test['scheduledDate']):
            state=public(db().student_test_status.find_one({'studentId':sid,'testId':test['testId']})) or {}
            tests.append(dict(test,completed=state.get('completed',False),completedAt=state.get('completedAt'),notes=state.get('notes',''),marks=state.get('marks'),maxMarks=state.get('maxMarks')))
    return ok(dict(student=student,attendance=rows(db().attendance,{'studentId':sid}),tests=tests))

@api.get('/attendance')
@api.get('/attendance/summary')
def attendance(): return ok(attendance_view(db(),request.args.get('batchId'),request.args.get('date',today())))

@api.put('/attendance')
def submit_attendance():
    from .attendance_email import send_attendance_email
    data = body()
    result = save_attendance(db(),data,session['userId'],current_app.config['DATABASE_TRANSACTIONS'])
    result['emailNotification'] = send_attendance_email(db(),data['batchId'],data['date'],result,current_app.logger)
    return ok(result)

@api.put('/class-days')
def class_day():
    data=body(); batch=text(data,'batchId'); date=day(data.get('date')); kind=data.get('kind')
    require(db(),'batches','batchId',batch)
    if kind not in ('class','test','holiday','non-class'): raise Invalid('Invalid class day type.')
    old=public(db().class_days.find_one({'batchId':batch,'date':date}))
    if old and old.get('submittedAt'): raise Invalid('A submitted class day cannot be converted to a non-class day.')
    if old and old.get('lockedAt'): raise Invalid('Attendance submission is in progress. Retry after it completes.')
    test_id = data.get('testId') if kind == 'test' else None
    if kind == 'test':
        test = require(db(), 'tests', 'testId', test_id)
        if test['batchId'] != batch or test['scheduledDate'] != date:
            raise Invalid('Choose a test scheduled for this batch and date.')
    values=dict(testId=test_id,kind=kind,label=text(data,'label',200,False),updatedAt=now())
    db().class_days.update_one({'batchId':batch,'date':date,'lockedAt':{'$exists':False},'submittedAt':{'$exists':False}},{'$set':values},upsert=True)
    audit(db(),session['userId'],'class_day.update',old,values)
    return ok(values)

@api.post('/tests')
def new_test():
    data=body(); batch=text(data,'batchId'); require(db(),'batches','batchId',batch)
    scheduled=day(data.get('scheduledDate',today()))
    scheduled_time=text(data,'scheduledTime',5,False) or '00:00'
    opens_at=test_schedule(scheduled,scheduled_time)
    due=day(data['dueDate']) if data.get('dueDate') else None
    if due and due < scheduled: raise Invalid('Due date cannot precede the scheduled date.')
    record=dict(testId=uid(),batchId=batch,testName=text(data,'testName'),description=text(data,'description',2000,False),
                scheduledDate=scheduled,scheduledTime=scheduled_time,scheduledAt=opens_at,dueDate=due,createdAt=now())
    db().tests.insert_one(record)
    return ok(public(record),201)

def test_schedule(date_value,time_value):
    day(date_value)
    if not isinstance(time_value,str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',time_value):
        raise Invalid('Choose a valid test time in HH:MM format (IST).')
    return datetime.fromisoformat(date_value+'T'+time_value).replace(tzinfo=ZoneInfo('Asia/Kolkata')).astimezone(timezone.utc).isoformat()

@api.patch('/tests/<tid>')
def reschedule_test(tid):
    old=require(db(),'tests','testId',tid)
    data=body()
    date_value=day(data.get('scheduledDate',old['scheduledDate']))
    time_value=data.get('scheduledTime',old.get('scheduledTime','00:00'))
    opens_at=test_schedule(date_value,time_value)
    if old.get('dueDate') and old['dueDate']<date_value:
        raise Invalid('The scheduled date must be on or before the due date.')
    if db().class_days.find_one({'testId':tid,'submittedAt':{'$exists':True}}):
        raise Invalid('A test with submitted test-day attendance cannot be rescheduled.')
    values=dict(scheduledDate=date_value,scheduledTime=time_value,scheduledAt=opens_at,updatedAt=now())
    with db().transaction():
        db().tests.update_one({'testId':tid},{'$set':values})
        audit(db(),session['userId'],'test.reschedule',old,dict(old,**values))
    return ok(require(db(),'tests','testId',tid))

@api.post('/tests/<tid>/files')
def upload_test_file(tid):
    require(db(), 'tests', 'testId', tid)
    upload = request.files.get('file')
    if not upload or not upload.filename:
        raise Invalid('Select a test file to save.')
    filename = secure_filename(upload.filename)
    if not filename:
        raise Invalid('Choose a file with a valid filename.')
    content = upload.read(4*1024*1024+1)
    if not content or len(content) > 4*1024*1024:
        raise Invalid('Choose a nonempty file up to 4 MB.')
    record = dict(fileId=uid(),testId=tid,filename=filename,size=len(content),createdAt=now())
    with db().transaction():
        db().test_files.insert_one(dict(record,content=base64.b64encode(content).decode('ascii')))
        audit(db(),session['userId'],'test.file.upload',None,record)
    return ok(record,201)

@api.get('/tests/<tid>/files')
def test_files(tid):
    require(db(), 'tests', 'testId', tid)
    return ok([{k:v for k,v in f.items() if k!='content'} for f in rows(db().test_files,{'testId':tid})])

@api.get('/tests/<tid>/files/<fid>')
def download_test_file(tid,fid):
    require(db(), 'tests', 'testId', tid)
    record = require(db(), 'test_files', 'fileId', fid)
    if record['testId'] != tid:
        raise Invalid('This file does not belong to the selected test.')
    return send_file(io.BytesIO(base64.b64decode(record['content'])),mimetype='application/octet-stream',
                     as_attachment=True,download_name=record['filename'])

@api.get('/tests')
def tests(): return ok(rows(db().tests,{'batchId':request.args.get('batchId')}))

@api.get('/tests/matrix')
def test_matrix(): return ok(matrix(db(),request.args.get('batchId')))

@api.put('/tests/<tid>/students/<sid>')
def test_status(tid,sid):
    test=require(db(),'tests','testId',tid); student=require(db(),'students','studentId',sid)
    if not eligible(student,test['batchId'],test['scheduledDate']): raise Invalid('Test is not assigned to this student enrollment.')
    data=body()
    if not isinstance(data.get('completed'),bool): raise Invalid('completed must be true or false.')
    old=public(db().student_test_status.find_one({'testId':tid,'studentId':sid}))
    import math
    scores = {key: data.get(key, (old or {}).get(key)) for key in ('marks', 'maxMarks')}
    for key, value in scores.items():
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0):
            raise Invalid('Marks must be finite nonnegative numbers.')
    if scores['maxMarks'] is not None and scores['maxMarks'] <= 0:
        raise Invalid('Maximum marks must be greater than zero.')
    if scores['marks'] is not None and (scores['maxMarks'] is None or scores['marks'] > scores['maxMarks']):
        raise Invalid('Enter maximum marks greater than or equal to the student marks.')
    values=dict(completed=data['completed'],completedAt=(old.get('completedAt') if old and old.get('completed') else now()) if data['completed'] else None,
                notes=text(data,'notes',2000,False),updatedAt=now())
    values.update(scores)
    db().student_test_status.update_one({'testId':tid,'studentId':sid},{'$set':values},upsert=True)
    audit(db(),session['userId'],'test.status',old,dict(values,testId=tid,studentId=sid))
    return ok(values)

@api.get('/reports/daily')
def daily_report(): return ok(reports(db(),request.args)['daily'])

@api.get('/reports/students')
def student_report(): return ok(reports(db(),request.args)['students'])

@api.get('/reports/overview')
def overview(): return ok(reports(db(),request.args))

@api.get('/reports/export')
def export():
    import pandas as pd
    data=reports(db(),request.args)
    sheets={'Attendance Records':data['attendance'],'Students':data['students'],'Daily Attendance':data['daily'],'Absent Students':data['absent'],
            'Test Status':data['tests'],'Summary':data['summary']}
    # Neutralize spreadsheet formulas in all user-controlled strings.
    def safe(value):
        return "'"+value if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r')) else value
    frames={name:pd.DataFrame(records).map(safe) for name,records in sheets.items()}
    output=io.BytesIO()
    if request.args.get('format','xlsx')=='csv':
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
            for name,frame in frames.items(): archive.writestr(name+'.csv',frame.to_csv(index=False).encode('utf-8-sig'))
        mime='application/zip'; filename='training-reports-csv.zip'
    else:
        with pd.ExcelWriter(output,engine='openpyxl') as writer:
            for name,frame in frames.items(): frame.to_excel(writer,sheet_name=name,index=False)
        mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'; filename='training-reports.xlsx'
    output.seek(0)
    return send_file(output,mimetype=mime,as_attachment=True,download_name=filename)

@api.get('/settings')
def settings():
    record=db().users.find_one({'userId':session['userId']})
    return ok(dict(attendanceThreshold=record.get('attendanceThreshold',75),
                   googleConnected=bool(db().google_connections.find_one({'userId':session['userId']}))))

@api.patch('/settings')
def update_settings():
    value=body().get('attendanceThreshold')
    if not isinstance(value,(int,float)) or not 0<=value<=100: raise Invalid('Threshold must be between 0 and 100.')
    db().users.update_one({'userId':session['userId']},{'$set':{'attendanceThreshold':value}})
    return ok({'attendanceThreshold':value})

@api.get('/audit')
def audit_history(): return ok([public(x) for x in db().audit_logs.find().sort('createdAt',-1).limit(100)])

@api.get('/google/forms')
def google_forms():
    forms=rows(db().google_forms,{'connectionRef':session['userId']})
    for form in forms: form['sync']=public(db().google_sync_state.find_one({'formId':form['formId']}))
    return ok(forms)

@api.post('/google/connect')
def google_connect():
    flow=google_service.flow()
    url,state=flow.authorization_url(access_type='offline',prompt='consent',include_granted_scopes='true')
    session['oauthState']=state
    session['oauthVerifier']=flow.code_verifier
    session['oauthStartedAt']=now()
    return ok({'authorizationUrl':url})

@api.get('/google/callback')
def google_callback():
    expected=session.pop('oauthState',None)
    started=session.pop('oauthStartedAt',None)
    if not expected or not secrets.compare_digest(expected,request.args.get('state','')) or not started or (datetime.now(timezone.utc)-datetime.fromisoformat(started)).total_seconds()>600:
        raise Invalid('OAuth state is invalid or expired. Start Connect Google again.')
    if request.args.get('error'): raise Invalid('Google authorization was declined. Return to Registration Form and reconnect.')
    flow=google_service.flow(expected)
    flow.code_verifier=session.pop('oauthVerifier', None)
    flow.fetch_token(code=request.args.get('code',''))
    if not flow.credentials.refresh_token: raise Invalid('Google did not return offline access. Revoke the old app grant and reconnect.')
    google_service.store_credentials(db(),session['userId'],flow.credentials)
    return redirect(os.getenv('FRONTEND_URL','http://localhost:5173')+'/?google=connected')

@api.post('/google/forms/create')
def google_create(): return ok(google_service.create_form(db(),session['userId'],text(body(),'batchId')),201)

@api.post('/google/forms/<fid>/sync')
def google_sync(fid): return ok(google_service.sync(db(),session['userId'],fid))

@api.post('/google/forms/<fid>/reviews/<rid>/resolve')
def resolve_google_review(fid,rid):
    form=require(db(),'google_forms','formId',fid)
    if form['connectionRef']!=session['userId']:
        return jsonify(error={'message':'Only the connection owner can resolve responses.'}),403
    sync_state=require(db(),'google_sync_state','formId',fid)
    review=next((r for r in sync_state.get('reviews',[]) if r['responseId']==rid),None)
    if not review: raise Invalid('Review entry not found. Sync the form again.')
    data=body(); action=data.get('action'); reason=text(data,'reason',500)
    if action not in ('link','ignore'): raise Invalid('Choose link or ignore.')
    sid=data.get('studentId') if action=='link' else None
    if sid:
        student=require(db(),'students','studentId',sid)
        if not any(h['batchId']==form['batchId'] for h in student.get('enrollmentHistory',[])):
            raise Invalid('The linked student must belong to this batch enrollment history.')
    elif action=='link': raise Invalid('Select an existing student to link.')
    resolution=dict(action=action,studentId=sid,reason=reason,resolvedAt=now(),resolvedBy=session['userId'])
    db().google_response_reviews.update_one({'formId':fid,'responseId':rid},{'$set':resolution},upsert=True)
    db().google_sync_state.update_one({'formId':fid,'reviews.responseId':rid},{'$pull':{'reviews':{'responseId':rid}},'$inc':{'review':-1}})
    audit(db(),session['userId'],'google.review.resolve',review,dict(resolution,formId=fid,responseId=rid),reason)
    return ok(resolution)

@api.errorhandler(HttpError)
@api.errorhandler(GoogleAuthError)
@api.errorhandler(OAuth2Error)
@api.errorhandler(InvalidToken)
def google_error(exc):
    current_app.logger.exception('Google operation failed')
    return jsonify(error={'message':'Google rejected the operation. Reconnect your account; verify Forms API is enabled, OAuth scopes are approved, and Workspace responder restrictions allow the form. Any imported records are retained.'}),502

# Database-only learning portal. Files remain persistent on serverless hosts.
def portal_students():
    student = require(db(), 'students', 'studentId', session['studentId'])
    return rows(db().students, {'email': student['email'], 'status': 'active'})

def portal_batches():
    return {s['batchId'] for s in portal_students()}

def portal_classes():
    students = portal_students()
    return [d for d in rows(db().class_days) if d.get('submittedAt') and d.get('kind') in ('class', 'test')
            and any(eligible(s, d['batchId'], d['date']) for s in students)]

def assigned_portal_test(test,students):
    return any(s['batchId']==test['batchId'] and eligible(s,test['batchId'],test['scheduledDate']) for s in students)

def student_test_schedule(test):
    return test.get('scheduledAt') or test_schedule(test['scheduledDate'],test.get('scheduledTime','00:00'))

def portal_test_list():
    students=portal_students()
    stamp=datetime.fromisoformat(now())
    result=[]
    for test in rows(db().tests):
        if not assigned_portal_test(test,students): continue
        opens_at=student_test_schedule(test)
        available=stamp>=datetime.fromisoformat(opens_at)
        item={key:test.get(key) for key in ('testId','batchId','testName','scheduledDate','dueDate')}
        item.update(scheduledTime=test.get('scheduledTime','00:00'),scheduledAt=opens_at,available=available)
        # Do not expose paper names, IDs, sizes or descriptions before release.
        if available:
            item['description']=test.get('description','')
            item['files']=[file_metadata(f) for f in rows(db().test_files,{'testId':test['testId']})]
        result.append(item)
    return sorted(result,key=lambda t:t['scheduledAt'])

@api.get('/portal/tests')
def portal_tests():
    return ok(dict(tests=portal_test_list(),serverTime=now()))

@api.get('/portal/tests/<tid>/files/<fid>')
def portal_test_download(tid,fid):
    test=require(db(),'tests','testId',tid)
    if not assigned_portal_test(test,portal_students()):
        return jsonify(error={'message':'Test access denied.'}),403
    if datetime.fromisoformat(now())<datetime.fromisoformat(student_test_schedule(test)):
        return jsonify(error={'message':'Question papers become available at the scheduled test time.'}),403
    record=require(db(),'test_files','fileId',fid)
    if record['testId']!=tid: raise Invalid('This paper does not belong to this test.')
    return send_file(io.BytesIO(base64.b64decode(record['content'])),mimetype='application/octet-stream',as_attachment=True,download_name=record['filename'])

def file_metadata(record):
    return {k:v for k,v in record.items() if k not in ('content','_id')}

@api.post('/students/import')
def import_students():
    from openpyxl import load_workbook
    upload=request.files.get('file')
    batch=request.form.get('batchId','')
    require(db(),'batches','batchId',batch)
    if not upload or not upload.filename.lower().endswith('.xlsx'):
        raise Invalid('Upload an .xlsx workbook with fullName, email, mobileNumber columns. Format mobile numbers as text.')
    try:
        workbook=load_workbook(upload, read_only=True, data_only=True)
        sheet=workbook.active
        entries=sheet.iter_rows(values_only=True)
        headers=[str(v or '').strip() for v in next(entries)]
        if not {'fullName','email','mobileNumber'}.issubset(headers):
            raise Invalid('Required columns: fullName, email, mobileNumber.')
        imported=[]
        skipped=0
        with db().transaction():
            emails={s['email'].strip().lower() for s in db().students.find({})}
            for number, row in enumerate(entries,2):
                if number>1001: raise Invalid('Import at most 1000 students at once.')
                if not any(v is not None for v in row): continue
                data={key:str(value).strip() if value is not None else '' for key,value in zip(headers,row)}
                email=data.get('email','').strip().lower()
                if email and email in emails:
                    skipped+=1
                    continue
                try: imported.append(add_student(db(),dict(data,batchId=batch)))
                except Invalid as exc: raise Invalid(f'Row {number}: {exc}')
                emails.add(imported[-1]['email'])
        workbook.close()
    except Invalid: raise
    except (ValueError, KeyError, zipfile.BadZipFile): raise Invalid('Invalid Excel workbook.')
    return ok({'imported':len(imported),'skipped':skipped},201)

@api.get('/portal')
def portal():
    students=portal_students(); batches=portal_batches()
    return ok(dict(students=students,batches=[b for b in rows(db().batches) if b['batchId'] in batches],
        classes=portal_classes(),
        tests=portal_test_list(),
        files=[file_metadata(f) for f in rows(db().learning_files) if f['kind']=='notes' or (f['batchId'] in batches and f['kind']=='submission' and f.get('email')==students[0]['email'])],
        requests=[r for r in rows(db().attendance_requests) if r['email']==students[0]['email']],
        attendance=[a for a in rows(db().attendance) if a['studentId'] in {s['studentId'] for s in students}]))

@api.get('/homework')
def homework_submissions():
    batch=request.args.get('batchId','')
    require(db(),'batches','batchId',batch)
    students={s['email'].lower():s for s in rows(db().students)}
    submissions=[]
    for record in rows(db().learning_files,{'batchId':batch,'kind':'submission'}):
        item=file_metadata(record)
        student=students.get(record.get('email','').lower(),{})
        item['fullName']=student.get('fullName',record.get('email','Unknown student'))
        submissions.append(item)
    return ok(submissions)


@api.route('/learning/files',methods=['GET','POST'])
@api.post('/portal/files')
def learning_files():
    if request.method=='GET':
        return ok([file_metadata(f) for f in rows(db().learning_files) if f['kind']=='notes' or f.get('batchId')==request.args.get('batchId')])
    student=bool(session.get('studentId'))
    kind='submission' if student else request.form.get('kind','notes')
    batch='' if kind=='notes' else request.form.get('batchId','')
    if kind!='notes': require(db(),'batches','batchId',batch)
    if student and batch not in portal_batches(): return jsonify(error={'message':'Batch access denied.'}),403
    homework_date=None
    if student:
        homework_date=day(request.form.get('date'))
        if homework_date>today() or not any(s['batchId']==batch and eligible(s,batch,homework_date) for s in portal_students()):
            raise Invalid('Select an eligible homework date, no later than today.')
    if kind not in ('notes','questions','homework','submission'): raise Invalid('Invalid file category.')
    test_id=request.form.get('testId','')
    if kind=='notes': test_id=''
    if test_id and require(db(),'tests','testId',test_id)['batchId']!=batch: raise Invalid('Test belongs to a different batch.')
    uploads=request.files.getlist('file')
    if not uploads or len(uploads)>20: raise Invalid('Select between 1 and 20 files.')
    records=[]
    with db().transaction():
        for upload in uploads:
            filename,content=learning_upload(upload)
            record=dict(fileId=uid(),batchId=batch,kind=kind,testId=test_id,title=request.form.get('title','')[:200] or filename,filename=filename,size=len(content),createdAt=now(),content=base64.b64encode(content).decode('ascii'))
            if student: record.update(email=portal_students()[0]['email'],date=homework_date)
            db().learning_files.insert_one(record)
            records.append(file_metadata(record))
    return ok(records[0] if len(records)==1 else records,201)

@api.get('/learning/files/<fid>')
@api.get('/portal/files/<fid>')
def learning_download(fid):
    record=require(db(),'learning_files','fileId',fid)
    if session.get('studentId') and record['kind']!='notes' and (record['batchId'] not in portal_batches() or (record['kind']=='submission' and record.get('email')!=portal_students()[0]['email'])):
        return jsonify(error={'message':'File access denied.'}),403
    if session.get('studentId') and record['kind'] not in ('submission','notes'):
        return jsonify(error={'message':'File access denied.'}),403
    return send_file(io.BytesIO(base64.b64decode(record['content'])),mimetype='application/octet-stream',as_attachment=True,download_name=record['filename'])

@api.delete('/learning/files/<fid>')
def learning_delete(fid):
    require(db(),'learning_files','fileId',fid)
    db().learning_files.delete_many({'fileId':fid})
    return ok({'deleted':True})

@api.patch('/learning/files/<fid>')
def learning_update(fid):
    require(db(),'learning_files','fileId',fid)
    multipart=request.mimetype=='multipart/form-data'
    values=request.form if multipart else body()
    updates={'title':text(values,'title',200),'updatedAt':now()}
    if multipart and request.files.get('file'):
        filename,content=learning_upload(request.files['file'])
        updates.update(filename=filename,size=len(content),content=base64.b64encode(content).decode('ascii'))
    db().learning_files.update_one({'fileId':fid},{'$set':updates})
    return ok(file_metadata(require(db(),'learning_files','fileId',fid)))


def learning_upload(upload):
    filename=secure_filename(upload.filename or '')
    content=upload.read(3*1024*1024+1)
    if not filename or not content or len(content)>3*1024*1024:
        raise Invalid('Choose a nonempty file up to 3 MB.')
    if filename.lower().endswith('.ipynb'):
        try:
            notebook=json.loads(content)
            if not isinstance(notebook,dict) or notebook.get('nbformat')!=4 or not isinstance(notebook.get('cells'),list) or not isinstance(notebook.get('metadata'),dict):
                raise ValueError()
        except (ValueError,UnicodeDecodeError):
            raise Invalid('Choose a valid Jupyter notebook (.ipynb, version 4).')
    return filename,content

@api.post('/portal/attendance-requests')
def attendance_request():
    multipart=request.mimetype=='multipart/form-data'
    data=request.form if multipart else body(); batch=text(data,'batchId'); date=day(data.get('date'))
    student=next((s for s in portal_students() if s['batchId']==batch),None)
    if not student or not eligible(student,batch,date) or date>today(): raise Invalid('Select an eligible class date.')
    with db().transaction():
        calendar=db().class_days.find_one({'batchId':batch,'date':date}) or {}
        mark=db().attendance.find_one({'batchId':batch,'attendanceDate':date,'studentId':student['studentId']}) or {}
        if not calendar.get('submittedAt') or calendar.get('kind') not in ('class','test') or mark.get('status')!='absent':
            raise Invalid('Attendance requests are available only for a submitted class where you were absent.')
        upload=request.files.get('file') if multipart else None
        file_ids=data.get('homeworkFileIds',[]) if not multipart else []
        if not isinstance(file_ids,list) or any(not isinstance(fid,str) for fid in file_ids) or len(file_ids)!=len(set(file_ids)) or len(file_ids)>100:
            raise Invalid('Select valid homework files.')
        homework=[]
        for fid in file_ids:
            submitted=db().learning_files.find_one({'fileId':fid,'batchId':batch,'date':date,'kind':'submission','email':student['email']})
            if not submitted: raise Invalid('Homework must be your own upload for this batch and class date.')
            homework.append(file_metadata(submitted))
        if calendar.get('homeworkRequired') and not upload and not homework:
            raise Invalid('Upload your homework for this class before requesting attendance.')
        if db().attendance_requests.find_one({'studentId':student['studentId'],'date':date}): raise Invalid('A request already exists for this date.')
        record=dict(requestId=uid(),studentId=student['studentId'],email=student['email'],fullName=student['fullName'],batchId=batch,date=date,status='pending',createdAt=now())
        if upload:
            filename,content=learning_upload(upload)
            submission=dict(fileId=uid(),batchId=batch,kind='submission',email=student['email'],date=date,requestId=record['requestId'],title=filename,filename=filename,size=len(content),createdAt=now(),content=base64.b64encode(content).decode('ascii'))
            db().learning_files.insert_one(submission)
            homework.append(file_metadata(submission))
        if homework:
            record['homework']=homework[0]
            record['homeworkFiles']=homework
        record['completedNotes']=calendar.get('completedNotes',[])
        record['homeworkRequired']=calendar.get('homeworkRequired',False)
        db().attendance_requests.insert_one(record)
    return ok(record,201)

@api.get('/attendance-requests')
def attendance_requests():
    return ok(rows(db().attendance_requests,{'batchId':request.args.get('batchId')}))

@api.patch('/attendance-requests/<rid>')
def review_attendance(rid):
    status=body().get('status')
    if status not in ('approved','rejected'): raise Invalid('Approve or reject the request.')
    with db().transaction():
        record=require(db(),'attendance_requests','requestId',rid)
        if record['status']!='pending': raise Invalid('Request already reviewed.')
        if status=='approved':
            batch,date=record['batchId'],record['date']
            calendar=db().class_days.find_one({'batchId':batch,'date':date}) or {}
            if calendar.get('kind','class') not in ('class','test') or calendar.get('lockedAt'):
                raise Invalid('Attendance is unavailable for this date. Retry after the current submission.')
            if record['studentId'] not in {s['studentId'] for s in roster(db(),batch,date)}:
                raise Invalid('Student is not eligible for this class.')
            if calendar.get('submittedAt'):
                marks={a['studentId']:a['status'] for a in rows(db().attendance,{'batchId':batch,'attendanceDate':date})}
                marks[record['studentId']]='present'
                save_attendance(db(),dict(batchId=batch,date=date,marks=marks,confirmOverwrite=True,reason='Admin approved attendance request '+rid),session['userId'])
            else:
                db().attendance.update_one({'batchId':batch,'attendanceDate':date,'studentId':record['studentId']},{'$set':dict(status='present',updatedAt=now(),updatedBy=session['userId'])},upsert=True)
                db().class_days.update_one({'batchId':batch,'date':date},{'$setOnInsert':dict(kind='class',version=0)},upsert=True)
        db().attendance_requests.update_one({'requestId':rid},{'$set':dict(status=status,reviewedBy=session['userId'],reviewedAt=now())})
        audit(db(),session['userId'],'attendance.request.'+status,record,dict(record,status=status))
    return ok({'status':status})

@api.patch('/batches/<bid>')
def rename_batch(bid):
    require(db(),'batches','batchId',bid)
    db().batches.update_one({'batchId':bid},{'$set':{'name':text(body(),'name')}})
    return ok(require(db(),'batches','batchId',bid))

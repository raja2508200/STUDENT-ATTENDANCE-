from app.models import today
from app.google_service import import_response, sync, create_form
from unittest.mock import MagicMock
import pytest
import io
import zipfile
from openpyxl import load_workbook

def test_auth_and_csrf(app,client):
    anonymous=app.test_client()
    assert anonymous.get('/api/batches').status_code==401
    assert client.post('/api/batches',json={'name':'No CSRF'},headers={'X-CSRF-Token':'bad'}).status_code==403

def test_duplicate_registration(client,student,batch):
    result=client.post('/api/students',json={**student,'email':'ASHA@example.com'})
    assert result.status_code==409
    assert result.json['error']['code']=='duplicate_review'
    second=client.post('/api/batches',json={'name':'Python B'}).json['data']['batchId']
    assert client.post('/api/students',json={**student,'batchId':second}).status_code==201

def test_missing_and_saved_attendance(client,student,batch,app):
    data=dict(batchId=batch,date=today(),marks={student['studentId']:'unmarked'})
    assert client.put('/api/attendance',json=data).status_code==422
    assert app.extensions['db'].attendance.count_documents({})==0
    data['marks'][student['studentId']]='present'
    response=client.put('/api/attendance',json=data)
    assert response.status_code==200
    assert response.json['data']['percentage']==100
    saved=client.get('/api/attendance',query_string={'batchId':batch,'date':today()}).json['data']
    assert saved['students'][0]['attendanceStatus']=='present'
    assert client.put('/api/attendance',json=data).status_code==422
    data.update(reason='Correcting an entry',confirmOverwrite=True)
    data['marks'][student['studentId']]='absent'
    assert client.put('/api/attendance',json=data).json['data']['absentCount']==1
    db=app.extensions['db']
    assert db.attendance.count_documents({})==1
    assert db.audit_logs.count_documents({'action':'attendance.save'})==2
    report=client.get('/api/reports/students',query_string={'batchId':batch}).json['data'][0]
    assert report['attendancePercentage']==0
    assert report['absentDays']==1

def test_non_class_and_no_denominator(client,batch,student):
    report=client.get('/api/reports/students',query_string={'batchId':batch}).json['data'][0]
    assert report['attendancePercentage'] is None
    assert report['testPercentage'] is None
    assert report['absentDays']==0
    assert client.put('/api/class-days',json={'batchId':batch,'date':today(),'kind':'holiday'}).status_code==200
    assert client.put('/api/attendance',json={'batchId':batch,'date':today(),'marks':{student['studentId']:'absent'}}).status_code==422

def test_enrollment_and_deactivation(client,student,batch):
    before=client.get('/api/attendance',query_string={'batchId':batch,'date':'2019-12-31'}).json['data']
    assert before['total']==0
    client.put('/api/attendance',json={'batchId':batch,'date':today(),'marks':{student['studentId']:'present'}})
    assert client.patch('/api/students/'+student['studentId'],json={'status':'inactive'}).status_code==200
    report=client.get('/api/reports/students',query_string={'batchId':batch}).json['data'][0]
    assert report['presentDays']==1
    assert report['attendancePercentage']==100

def test_tests_independent_of_attendance(client,student,batch):
    tests=[client.post('/api/tests',json={'batchId':batch,'testName':f'Test {i}','scheduledDate':today()}).json['data'] for i in range(5)]
    target=f"/api/tests/{tests[0]['testId']}/students/{student['studentId']}"
    assert client.put(target,json={'completed':True,'notes':'Late submission'}).status_code==200
    report=client.get('/api/reports/students',query_string={'batchId':batch}).json['data'][0]
    assert report['attendancePercentage'] is None
    assert report['totalTests']==5 and report['testPercentage']==20
    assert client.put(target,json={'completed':False}).json['data']['completedAt'] is None

def test_idempotent_google_import(app,batch):
    db=app.extensions['db']
    form={'batchId':batch,'questionIds':{'fullName':'q1','email':'q2','mobileNumber':'q3'}}
    response={'responseId':'google-1','answers':{qid:{'textAnswers':{'answers':[{'value':value}]}} for qid,value in [('q1','Raj Kumar'),('q2','raj@example.com'),('q3','9999999999')]}}
    assert import_response(db,form,response)[0]=='imported'
    assert import_response(db,form,response)[0]=='skipped'
    response['responseId']='google-2'
    status,review=import_response(db,form,response)
    assert status=='review' and review['candidates']
    assert db.students.count_documents({})==1

def test_google_pagination_and_publish(app,batch,monkeypatch):
    from app import google_service
    db=app.extensions['db']; service=MagicMock(); resource=service.forms.return_value
    monkeypatch.setattr(google_service,'client',lambda *args:service)
    resource.create.return_value.execute.return_value={'formId':'real-api-id','responderUri':'https://docs.google.com/forms/d/e/real/viewform'}
    resource.batchUpdate.return_value.execute.return_value={'replies':[{'createItem':{'questionId':[q]}} for q in ('q1','q2','q3')]}
    resource.get.return_value.execute.return_value={'responderUri':'https://docs.google.com/forms/d/e/real/viewform'}
    form=create_form(db,'trainer',batch)
    assert form['status']=='published'
    publish=resource.setPublishSettings.call_args.kwargs['body']['publishSettings']['publishState']
    assert publish=={'isPublished':True,'isAcceptingResponses':True}
    resource.responses.return_value.list.return_value.execute.side_effect=[{'responses':[],'nextPageToken':'next'},{'responses':[]}]
    assert sync(db,'trainer',form['formId'])['imported']==0
    assert resource.responses.return_value.list.call_count==2

def test_failed_google_create_retains_reference(app,batch,monkeypatch):
    from app import google_service
    service=MagicMock(); resource=service.forms.return_value
    monkeypatch.setattr(google_service,'client',lambda *args:service)
    resource.create.return_value.execute.return_value={'formId':'failed-form'}
    resource.batchUpdate.return_value.execute.side_effect=RuntimeError('Google failed')
    with pytest.raises(RuntimeError): create_form(app.extensions['db'],'trainer',batch)
    assert app.extensions['db'].google_forms.find_one({'formId':'failed-form'})['status']=='setup_failed'

def test_exports_and_filters(client,student,batch):
    result=client.get('/api/reports/export',query_string={'batchId':batch,'format':'xlsx'})
    assert result.status_code==200
    book=load_workbook(io.BytesIO(result.data))
    assert book.sheetnames==['Attendance Records','Students','Daily Attendance','Absent Students','Test Status','Summary']
    assert book['Students'].max_row==2
    archive=client.get('/api/reports/export',query_string={'batchId':batch,'format':'csv'})
    assert len(zipfile.ZipFile(io.BytesIO(archive.data)).namelist())==6

def test_oauth_state_rejected(client):
    assert client.get('/api/google/callback?state=forged&code=bad').status_code==422

def test_duplicate_review_resolution(client,app,student,batch):
    db=app.extensions['db']
    db.google_forms.insert_one({'formId':'review-form','batchId':batch,'connectionRef':'trainer'})
    db.google_sync_state.insert_one({'formId':'review-form','review':1,'reviews':[{'responseId':'duplicate','values':{},'candidates':[student['studentId']]}]})
    endpoint='/api/google/forms/review-form/reviews/duplicate/resolve'
    assert client.post(endpoint,json={'action':'link','studentId':student['studentId'],'reason':''}).status_code==422
    assert client.post(endpoint,json={'action':'link','studentId':student['studentId'],'reason':'Confirmed the same learner'}).status_code==200
    form={'formId':'review-form','batchId':batch,'questionIds':{}}
    assert import_response(db,form,{'responseId':'duplicate'})[0]=='skipped'
    assert db.google_sync_state.find_one({'formId':'review-form'})['review']==0
    assert db.audit_logs.count_documents({'action':'google.review.resolve'})==1

def test_import_after_transfer_is_idempotent(app,batch):
    db=app.extensions['db']
    form={'formId':'original','batchId':batch,'questionIds':{'fullName':'q1','email':'q2','mobileNumber':'q3'}}
    response={'responseId':'transferred','answers':{qid:{'textAnswers':{'answers':[{'value':value}]}} for qid,value in [('q1','Student Transfer'),('q2','transfer@example.com'),('q3','8888888888')]}}
    assert import_response(db,form,response)[0]=='imported'
    db.students.update_one({'googleResponseId':'transferred'},{'$set':{'batchId':'another-batch'}})
    assert import_response(db,form,response)[0]=='skipped'
    assert db.students.count_documents({'googleResponseId':'transferred'})==1

def test_invalid_reference(client,batch):
    assert client.post('/api/students',json={'fullName':'Test','email':'t@example.com','mobileNumber':'1234567890','batchId':'missing'}).status_code==422
    assert client.post('/api/tests',json={'testName':'Bad dates','batchId':batch,'scheduledDate':'2026-11-20','dueDate':'2026-11-19'}).status_code==422


def test_google_sync_route_passes_form_id(client, monkeypatch):
    from app import google_service
    calls = []
    def sync_form(database, user, form_id):
        calls.append((user, form_id))
        return {'imported': 1, 'skipped': 0, 'review': 0, 'reviews': []}
    monkeypatch.setattr(google_service, 'sync', sync_form)
    response = client.post('/api/google/forms/route-form/sync', json={})
    assert response.status_code == 200
    assert response.json['data']['imported'] == 1
    assert calls == [('trainer', 'route-form')]


def test_delete_batch(client, batch, student, app):
    db = app.extensions['db']
    other = client.post('/api/batches', json={'name': 'Keep this'}).json['data']['batchId']
    db.tests.insert_one({'testId': 'delete-test', 'batchId': batch})
    db.student_test_status.insert_one({'testId': 'delete-test', 'studentId': student['studentId']})
    db.google_forms.insert_one({'formId': 'delete-form', 'batchId': batch})
    db.google_sync_state.insert_one({'formId': 'delete-form'})
    db.google_response_reviews.insert_one({'formId': 'delete-form', 'responseId': 'response'})
    db.attendance.insert_one({'batchId': batch, 'studentId': student['studentId'], 'attendanceDate': today()})
    db.class_days.insert_one({'batchId': batch, 'date': today()})
    path = '/api/batches/' + batch
    for confirmation in ({}, {'confirmDelete': False}, {'confirmDelete': 'true'}):
        assert client.delete(path, json=confirmation).status_code == 422
    assert db.students.count_documents({}) == 1
    assert client.delete(path, json={'confirmDelete': True}, headers={'X-CSRF-Token': 'bad'}).status_code == 403
    assert client.delete(path, json={'confirmDelete': True}).status_code == 200
    for name in ('students', 'tests', 'student_test_status', 'attendance', 'class_days', 'google_forms', 'google_sync_state', 'google_response_reviews'):
        assert db[name].count_documents({}) == 0
    assert db.batches.find_one({'batchId': other})
    assert db.users.find_one({'userId': 'trainer'})
    assert db.audit_logs.count_documents({'action': 'batch.delete'}) == 1
    assert client.delete(path, json={'confirmDelete': True}).status_code == 422


def test_delete_batch_preserves_transferred_students(client, batch, student, app):
    db = app.extensions['db']
    history = student['enrollmentHistory'] + [{'batchId': 'other', 'start': today(), 'end': None}]
    db.students.update_one({'studentId': student['studentId']}, {'$set': {'enrollmentHistory': history}})
    assert client.delete('/api/batches/' + batch, json={'confirmDelete': True}).status_code == 409
    assert db.batches.find_one({'batchId': batch})
    assert db.students.find_one({'studentId': student['studentId']})


def test_delete_batch_rolls_back_on_failure(client, batch, student, app, monkeypatch):
    from app import routes
    def fail(*args, **kwargs):
        raise RuntimeError('Audit failed')
    monkeypatch.setattr(routes, 'audit', fail)
    assert client.delete('/api/batches/' + batch, json={'confirmDelete': True}).status_code == 500
    assert app.extensions['db'].batches.find_one({'batchId': batch})
    assert app.extensions['db'].students.find_one({'studentId': student['studentId']})

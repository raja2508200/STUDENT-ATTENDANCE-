import io
from datetime import date, timedelta
from test_notes_homework import sign_in


def upload_homework(client, batch, date_value, filename='work.pdf'):
    return client.post('/api/portal/files', data=dict(batchId=batch, date=date_value,
        file=(io.BytesIO(b'completed work'), filename)))


def test_daily_homework_then_absence_request(client, app, batch, student):
    sid = student['studentId']
    for date_value, mark in [('2020-01-02', 'absent'), ('2020-01-03', 'present')]:
        assert client.put('/api/attendance', json=dict(batchId=batch, date=date_value,
            marks={sid: mark}, homeworkRequired=True)).status_code == 200
    foreign = client.post('/api/batches', json={'name': 'Private batch'}).json['data']['batchId']
    draft = client.post('/api/learning/files', data=dict(batchId=batch,
        file=(io.BytesIO(b'notes'), 'unselected.pdf'))).json['data']
    sign_in(client, student['email'], student['mobileNumber'])
    # Notes are available without selecting them on a class register.
    assert client.get('/api/portal/files/'+draft['fileId']).status_code == 200
    assert draft['fileId'] in {f['fileId'] for f in client.get('/api/portal').json['data']['files']}
    # Homework can be uploaded on a day without a finalized class or absence.
    independent = upload_homework(client, batch, '2020-01-04').json['data']
    assert independent['date'] == '2020-01-04'
    assert upload_homework(client, foreign, '2020-01-02').status_code == 403
    assert upload_homework(client, batch, '2019-12-31').status_code == 422
    from app.models import today
    future = (date.fromisoformat(today()) + timedelta(days=1)).isoformat()
    assert upload_homework(client, batch, future).status_code == 422
    uploaded = [upload_homework(client, batch, '2020-01-02', name).json['data']
                for name in ('homework.pdf', 'practice.txt')]
    portal = client.get('/api/portal').json['data']
    assert portal['requests'] == []
    assert next(a for a in portal['attendance'] if a['attendanceDate']=='2020-01-02')['status'] == 'absent'
    payload = dict(batchId=batch, date='2020-01-02', homeworkFileIds=[f['fileId'] for f in uploaded])
    assert client.post('/api/portal/attendance-requests', json=dict(payload, homeworkFileIds=[independent['fileId']])).status_code == 422
    assert client.post('/api/portal/attendance-requests', json=dict(payload, homeworkFileIds='bad')).status_code == 422
    assert client.post('/api/portal/attendance-requests', json=dict(payload, date='2020-01-03')).status_code == 422
    response = client.post('/api/portal/attendance-requests', json=payload)
    assert response.status_code == 201
    result = response.json['data']
    assert len(result['homeworkFiles']) == 2
    assert result['homework']['fileId'] == uploaded[0]['fileId']
    # A second student cannot download or attach someone else's work.
    sign_in(client, 'trainer@example.com', 'correct-password')
    other = client.post('/api/students', json=dict(fullName='Other student', email='other@example.com',
        mobileNumber='9876543211', batchId=batch, enrollmentDate='2020-01-01')).json['data']
    assert client.put('/api/attendance', json=dict(batchId=batch,date='2020-01-02',
        marks={sid:'absent',other['studentId']:'absent'},confirmOverwrite=True,reason='Add student')).status_code == 200
    admin_requests = client.get('/api/attendance-requests?batchId='+batch).json['data']
    assert len(admin_requests[0]['homeworkFiles']) == 2
    sign_in(client, other['email'], other['mobileNumber'])
    assert client.get('/api/portal/files/'+uploaded[0]['fileId']).status_code == 403
    assert client.post('/api/portal/attendance-requests', json=payload).status_code == 422
    assert not any(f['fileId']==uploaded[0]['fileId'] for f in client.get('/api/portal').json['data']['files'])
    sign_in(client, 'trainer@example.com', 'correct-password')
    assert client.patch('/api/attendance-requests/'+result['requestId'],json={'status':'approved'}).status_code == 200
    sign_in(client, student['email'], student['mobileNumber'])
    portal = client.get('/api/portal').json['data']
    assert next(a for a in portal['attendance'] if a['attendanceDate']=='2020-01-02')['status'] == 'present'
    assert portal['requests'][0]['status'] == 'approved'


def test_admin_homework_lists_all_uploads_by_batch(client, app, batch, student):
    foreign = client.post('/api/batches', json={'name': 'Other batch'}).json['data']['batchId']
    sign_in(client, student['email'], student['mobileNumber'])
    uploaded = upload_homework(client, batch, '2020-01-04').json['data']
    assert client.get('/api/homework?batchId='+batch).status_code == 403
    sign_in(client, 'trainer@example.com', 'correct-password')
    submissions = client.get('/api/homework?batchId='+batch).json['data']
    assert len(submissions) == 1
    assert submissions[0]['fileId'] == uploaded['fileId']
    assert submissions[0]['fullName'] == student['fullName']
    assert submissions[0]['email'] == student['email']
    assert submissions[0]['date'] == '2020-01-04'
    assert 'content' not in submissions[0]
    assert client.get('/api/homework?batchId='+foreign).json['data'] == []
    assert client.get('/api/attendance-requests?batchId='+batch).json['data'] == []
    assert client.get('/api/learning/files/'+uploaded['fileId']).data == b'completed work'

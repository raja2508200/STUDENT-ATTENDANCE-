import io
from werkzeug.datastructures import MultiDict


def sign_in(client, email, password):
    client.post('/api/auth/logout')
    csrf = client.get('/api/auth/csrf').json['data']['csrfToken']
    response = client.post('/api/auth/login', json=dict(email=email, password=password), headers={'X-CSRF-Token': csrf})
    assert response.status_code == 200
    client.environ_base['HTTP_X_CSRF_TOKEN'] = response.json['data']['csrfToken']


def test_notes_homework_approval_workflow(client, app, batch, student):
    notes = client.post('/api/learning/files', data=MultiDict([
        ('batchId', batch), ('kind', 'notes'),
        ('file', (io.BytesIO(b'%PDF-1.4 lesson'), 'loops.pdf')),
        ('file', (io.BytesIO(b'practice'), 'practice.txt')),
    ])).json['data']
    assert len(notes) == 2
    hidden = client.post('/api/learning/files', data=dict(batchId=batch, file=(io.BytesIO(b'draft'), 'draft.txt'))).json['data']
    foreign = client.post('/api/batches', json={'name': 'Other batch'}).json['data']['batchId']
    foreign_note = client.post('/api/learning/files', data=dict(batchId=foreign, file=(io.BytesIO(b'private'), 'private.pdf'))).json['data']
    values = dict(batchId=batch, date='2020-01-02', marks={student['studentId']: 'absent'}, completedNoteIds=[n['fileId'] for n in notes], homeworkRequired=True)
    assert client.put('/api/attendance', json=values).status_code == 200
    sign_in(client, student['email'], student['mobileNumber'])
    portal = client.get('/api/portal').json['data']
    assert {f['fileId'] for f in portal['files']} == {n['fileId'] for n in notes} | {hidden['fileId'], foreign_note['fileId']}
    assert portal['classes'][0]['homeworkRequired'] is True
    assert client.get('/api/portal/files/'+hidden['fileId']).status_code == 200
    assert client.get('/api/portal/files/'+foreign_note['fileId']).status_code == 200
    assert client.get('/api/portal/files/'+notes[0]['fileId']).status_code == 200
    request = dict(batchId=batch, date='2020-01-02')
    assert client.post('/api/portal/attendance-requests', json=request).status_code == 422
    assert client.post('/api/portal/attendance-requests', json=dict(request, date='2020-01-03')).status_code == 422
    response = client.post('/api/portal/attendance-requests', data=dict(request, file=(io.BytesIO(b'completed work'), 'homework.txt')))
    assert response.status_code == 201
    pending = response.json['data']
    rid = pending['requestId']
    assert client.post('/api/portal/attendance-requests', data=dict(request, file=(io.BytesIO(b'again'), 'again.txt'))).status_code == 422
    assert app.extensions['db'].attendance.find_one({'studentId': student['studentId']})['status'] == 'absent'
    assert client.patch('/api/attendance-requests/'+rid, json={'status':'approved'}).status_code == 403
    sign_in(client, 'trainer@example.com', 'correct-password')
    assert client.get('/api/attendance-requests?batchId='+foreign).json['data'] == []
    assert client.get('/api/learning/files/'+pending['homework']['fileId']).data == b'completed work'
    assert client.patch('/api/attendance-requests/'+rid, json={'status':'approved'}).status_code == 200
    assert client.patch('/api/attendance-requests/'+rid, json={'status':'approved'}).status_code == 422
    saved = client.get('/api/attendance', query_string=request).json['data']
    assert saved['presentCount'] == 1
    assert saved['classDay']['homeworkRequired'] is True
    assert len(saved['classDay']['completedNotes']) == 2
    report = client.get('/api/reports/overview', query_string=dict(batchId=batch, start='2020-01-02', end='2020-01-02')).json['data']
    assert 'loops.pdf' in report['daily'][0]['coveredNotes']
    assert report['attendance'][0]['homeworkRequired'] is True
    client.delete('/api/learning/files/'+notes[0]['fileId'])
    assert 'loops.pdf' in client.get('/api/reports/overview', query_string=dict(batchId=batch, start='2020-01-02', end='2020-01-02')).json['data']['daily'][0]['coveredNotes']


def test_multiple_notes_upload_rolls_back_invalid_file(client, app, batch):
    response = client.post('/api/learning/files', data=MultiDict([
        ('batchId', batch), ('file', (io.BytesIO(b'valid'), 'good.txt')),
        ('file', (io.BytesIO(b'invalid'), 'bad.ipynb')),
    ]))
    assert response.status_code == 422
    assert app.extensions['db'].learning_files.count_documents({}) == 0

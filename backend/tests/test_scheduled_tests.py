import io
import json
from test_notes_homework import sign_in


def create_test(client, batch, **extra):
    return client.post('/api/tests', json=dict(batchId=batch, testName='Python assessment',
        scheduledDate='2026-12-21', scheduledTime='15:00', **extra))


def test_exact_ist_release_and_private_papers(client, app, batch, student, monkeypatch):
    created = create_test(client, batch)
    assert created.status_code == 201
    test = created.json['data']
    tid = test['testId']
    assert test['scheduledAt'] == '2026-12-21T09:30:00+00:00'
    # More than 20 question papers can be attached to the same scheduled test.
    files = []
    for number in range(21):
        result = client.post('/api/tests/'+tid+'/files', data={
            'file': (io.BytesIO(b'private questions'), f'question-{number}.pdf')})
        assert result.status_code == 201
        files.append(result.json['data'])
    assert len(client.get('/api/tests/'+tid+'/files').json['data']) == 21
    foreign = client.post('/api/batches', json={'name':'Other batch'}).json['data']['batchId']
    foreign_test = create_test(client, foreign).json['data']
    foreign_file = client.post('/api/tests/'+foreign_test['testId']+'/files', data={
        'file': (io.BytesIO(b'other batch'), 'foreign.pdf')}).json['data']
    monkeypatch.setattr('app.routes.now', lambda:'2026-12-21T09:29:59.999999+00:00')
    sign_in(client, student['email'], student['mobileNumber'])
    url = '/api/portal/tests/'+tid+'/files/'+files[0]['fileId']
    before = client.get('/api/portal/tests').json['data']
    assert len(before['tests']) == 1
    scheduled = before['tests'][0]
    assert scheduled['scheduledTime'] == '15:00'
    assert scheduled['available'] is False
    assert 'files' not in scheduled
    serialized = json.dumps(before)
    assert files[0]['filename'] not in serialized and files[0]['fileId'] not in serialized
    assert 'files' not in client.get('/api/portal').json['data']['tests'][0]
    assert client.get(url).status_code == 403
    assert client.get('/api/tests/'+tid+'/files').status_code == 403
    assert client.get('/api/tests/'+tid+'/files/'+files[0]['fileId']).status_code == 403
    # The server permits downloads at the exact instant, without changing any DB record.
    monkeypatch.setattr('app.routes.now', lambda:'2026-12-21T09:30:00+00:00')
    opened = client.get('/api/portal/tests').json['data']['tests'][0]
    assert opened['available'] is True
    assert len(opened['files']) == 21
    assert client.get(url).data == b'private questions'
    assert 'content' not in opened['files'][0]
    assert client.get('/api/portal/tests/'+foreign_test['testId']+'/files/'+foreign_file['fileId']).status_code == 403
    assert client.get('/api/portal/tests/'+tid+'/files/'+foreign_file['fileId']).status_code == 422
    assert client.patch('/api/tests/'+tid,json={'scheduledTime':'16:00'}).status_code == 403
    # An admin reschedule takes effect on the list and on previously copied URLs.
    sign_in(client, 'trainer@example.com', 'correct-password')
    assert client.patch('/api/tests/'+tid,json={'scheduledTime':'16:00'}).status_code == 200
    sign_in(client, student['email'], student['mobileNumber'])
    assert client.get('/api/portal/tests').json['data']['tests'][0]['available'] is False
    assert client.get(url).status_code == 403
    monkeypatch.setattr('app.routes.now', lambda:'2026-12-21T10:30:00+00:00')
    assert client.get(url).status_code == 200


def test_schedule_validation_and_enrollment(client, batch, student):
    for value in ('24:00','15:60','3 pm','3:00',None,123):
        response = client.post('/api/tests',json=dict(batchId=batch,testName='Invalid',
            scheduledDate='2026-12-21',scheduledTime=value))
        assert response.status_code == 422
    # Legacy date-only creation is interpreted as midnight IST.
    legacy = client.post('/api/tests',json=dict(batchId=batch,testName='Legacy',scheduledDate='2020-01-02')).json['data']
    assert legacy['scheduledTime'] == '00:00'
    assert legacy['scheduledAt'] == '2020-01-01T18:30:00+00:00'
    future = client.post('/api/students',json=dict(batchId=batch,fullName='Future student',email='future@example.com',
        mobileNumber='9876543211',enrollmentDate='2027-01-01')).json['data']
    test = create_test(client,batch).json['data']
    paper = client.post('/api/tests/'+test['testId']+'/files',data={'file':(io.BytesIO(b'private'), 'paper.txt')}).json['data']
    sign_in(client,future['email'],future['mobileNumber'])
    assert client.get('/api/portal/tests').json['data']['tests'] == []
    assert client.get('/api/portal/tests/'+test['testId']+'/files/'+paper['fileId']).status_code == 403

import io


def test_test_files_roundtrip(client, batch):
    test = client.post('/api/tests', json=dict(batchId=batch,testName='Paper',scheduledDate='2020-01-02')).json['data']
    url = '/api/tests/'+test['testId']+'/files'
    assert client.post(url, data={'file':(io.BytesIO(b''),'empty.pdf')}).status_code == 422
    saved = client.post(url, data={'file':(io.BytesIO(b'paper contents'),'paper.pdf')})
    assert saved.status_code == 201
    files = client.get(url).json['data']
    assert len(files) == 1 and 'content' not in files[0]
    assert client.get(url+'/'+files[0]['fileId']).data == b'paper contents'
    assert client.application.test_client().get(url).status_code == 401


def test_completed_test_attendance(client, batch, student):
    tid = client.post('/api/tests',json=dict(batchId=batch,testName='Test',scheduledDate='2020-01-02')).json['data']['testId']
    calendar = dict(batchId=batch,date='2020-01-02',kind='test',testId=tid)
    assert client.put('/api/class-days',json=calendar).status_code == 200
    url = '/api/attendance?batchId='+batch+'&date=2020-01-02'
    assert client.get(url).json['data']['total'] == 0
    status_url = '/api/tests/'+tid+'/students/'+student['studentId']
    client.put(status_url,json={'completed':True})
    assert client.get(url).json['data']['total'] == 1
    assert client.put('/api/attendance',json=dict(batchId=batch,date='2020-01-02',marks={student['studentId']:'present'})).status_code == 200
    client.put(status_url,json={'completed':False})
    assert client.get(url).json['data']['total'] == 1
    report = client.get('/api/reports/overview?batchId='+batch+'&start=2020-01-01&end=2020-01-03').json['data']
    assert report['students'][0]['presentDays'] == 1
    assert report['students'][0]['eligibleDays'] == 1

def test_marks_feedback_reports(client, batch, student):
    tid = client.post('/api/tests',json=dict(batchId=batch,testName='Scored test',scheduledDate='2020-01-02')).json['data']['testId']
    url = '/api/tests/'+tid+'/students/'+student['studentId']
    for values in ({'marks':101,'maxMarks':100},{'marks':-1},{'marks':True},{'maxMarks':0}):
        assert client.put(url,json=dict(completed=True,**values)).status_code == 422
    assert client.put(url,json=dict(completed=True,marks=0,maxMarks=100,notes='Revise loops')).status_code == 200
    # A completion toggle must preserve saved marks and feedback.
    assert client.put(url,json=dict(completed=False,notes='Revise loops')).json['data']['marks'] == 0
    params = '?batchId='+batch+'&studentId='+student['studentId']+'&start=2020-01-01&end=2020-01-03'
    tests = client.get('/api/reports/overview'+params).json['data']['tests']
    assert len(tests) == 1
    assert tests[0]['marks'] == 0 and tests[0]['maxMarks'] == 100
    assert tests[0]['notes'] == 'Revise loops' and tests[0]['completed'] is False
    assert client.get('/api/reports/overview'+params.replace('end=2020-01-03','end=2020-01-01')).json['data']['tests'] == []
    assert client.put(url,json=dict(completed=True,marks=None,maxMarks=None,notes='Updated')).json['data']['marks'] is None

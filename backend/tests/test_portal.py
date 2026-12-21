
def test_student_portal(client,app,batch,student):
    from app.models import today
    assert client.put('/api/attendance',json={'batchId':batch,'date':today(),'marks':{student['studentId']:'absent'}}).status_code==200
    client.post('/api/auth/logout')
    csrf=client.get('/api/auth/csrf').json['data']['csrfToken']
    result=client.post('/api/auth/login',json={'email':student['email'],'password':student['mobileNumber']},headers={'X-CSRF-Token':csrf})
    assert result.status_code==200
    assert result.json['data']['role']=='student'
    client.environ_base['HTTP_X_CSRF_TOKEN']=result.json['data']['csrfToken']
    assert client.get('/api/students').status_code==403
    assert client.get('/api/portal').status_code==200
    import io
    result=client.post('/api/portal/files',data={'batchId':batch,'date':today(),'file':(io.BytesIO(b'answer'),'homework.txt')})
    assert result.status_code==201
    fid=result.json['data']['fileId']
    assert client.get('/api/portal/files/'+fid).data==b'answer'
    from app.models import today
    result=client.post('/api/portal/attendance-requests',json={'batchId':batch,'date':today()})
    assert result.status_code==201
    rid=result.json['data']['requestId']
    assert client.patch('/api/attendance-requests/'+rid,json={'status':'approved'}).status_code==403
    client.post('/api/auth/logout')
    csrf=client.get('/api/auth/csrf').json['data']['csrfToken']
    result=client.post('/api/auth/login',json={'email':'trainer@example.com','password':'correct-password'},headers={'X-CSRF-Token':csrf})
    client.environ_base['HTTP_X_CSRF_TOKEN']=result.json['data']['csrfToken']
    assert client.patch('/api/attendance-requests/'+rid,json={'status':'approved'}).status_code==200
    assert app.extensions['db'].attendance.find_one({'studentId':student['studentId']})['status']=='present'

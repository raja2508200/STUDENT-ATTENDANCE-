def test_delete_student_removes_related_records(client, app, batch, student):
    database = app.extensions['db']
    sid = student['studentId']
    other = client.post('/api/students', json={'fullName': 'Other Student', 'email': 'other@example.com',
        'mobileNumber': '9876543211', 'batchId': batch, 'enrollmentDate': '2020-01-01'}).json['data']
    database.attendance.insert_one({'studentId': sid, 'batchId': batch, 'attendanceDate': '2020-01-02', 'status': 'absent'})
    database.attendance.insert_one({'studentId': other['studentId'], 'batchId': batch, 'attendanceDate': '2020-01-02', 'status': 'present'})
    database.student_test_status.insert_one({'studentId': sid, 'testId': 'test', 'completed': True})
    database.class_days.insert_one({'batchId': batch, 'date': '2020-01-02', 'kind': 'test', 'participantIds': [sid, other['studentId']]})
    url = '/api/students/' + sid
    assert client.delete(url, json={'confirmName': 'wrong'}).status_code == 422
    assert database.attendance.count_documents({'studentId': sid}) == 1
    response = client.delete(url, json={'confirmName': student['fullName']})
    assert response.status_code == 200
    assert response.json['data']['deletedStudentId'] == sid
    assert database.students.count_documents({'studentId': sid}) == 0
    assert database.attendance.count_documents({'studentId': sid}) == 0
    assert database.student_test_status.count_documents({'studentId': sid}) == 0
    assert database.class_days.find_one({'batchId': batch})['participantIds'] == [other['studentId']]
    assert database.attendance.count_documents({'studentId': other['studentId']}) == 1
    assert database.students.count_documents({'studentId': other['studentId']}) == 1
    assert database.audit_logs.count_documents({'action': 'student.delete'}) == 1
    assert client.get('/api/students/' + sid).status_code == 422


def test_student_delete_rolls_back(client, app, batch, student, monkeypatch):
    database = app.extensions['db']
    sid = student['studentId']
    database.attendance.insert_one({'studentId': sid, 'batchId': batch, 'attendanceDate': '2020-01-02', 'status': 'absent'})
    def fail(*args, **kwargs):
        raise RuntimeError('simulated audit failure')
    monkeypatch.setattr('app.routes.audit', fail)
    response = client.delete('/api/students/' + sid, json={'confirmName': student['fullName']})
    assert response.status_code == 500
    assert database.students.count_documents({'studentId': sid}) == 1
    assert database.attendance.count_documents({'studentId': sid}) == 1

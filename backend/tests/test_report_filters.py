import io
import zipfile


def test_attendance_record_filters(client, student, batch):
    sid = student['studentId']
    for date, status in [('2020-01-02', 'present'), ('2020-01-03', 'absent')]:
        response = client.put('/api/attendance', json={'batchId': batch, 'date': date, 'marks': {sid: status}})
        assert response.status_code == 200
    filters = {'batchId': batch, 'start': '2020-01-02', 'end': '2020-01-03'}
    result = client.get('/api/reports/overview', query_string=filters).json['data']
    assert [r['status'] for r in result['attendance']] == ['present', 'absent']
    for status, date in [('present', '2020-01-02'), ('absent', '2020-01-03')]:
        selected = {**filters, 'status': status}
        result = client.get('/api/reports/overview', query_string=selected).json['data']
        assert [(r['date'], r['studentId'], r['status']) for r in result['attendance']] == [(date, sid, status)]
        assert result['students'][0]['attendancePercentage'] == 50
        single = client.get('/api/reports/overview', query_string={**selected, 'start': date, 'end': date}).json['data']
        assert len(single['attendance']) == 1
        empty = client.get('/api/reports/overview', query_string={**selected, 'studentId': 'missing'}).json['data']
        assert empty['attendance'] == []
        exported = client.get('/api/reports/export', query_string={**selected, 'format': 'csv'})
        assert exported.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exported.data)) as archive:
            records = archive.read('Attendance Records.csv').decode('utf-8-sig')
            assert status in records and date in records
            assert ('absent' if status == 'present' else 'present') not in records
    assert client.get('/api/reports/overview', query_string={**filters, 'status': 'invalid'}).status_code == 422

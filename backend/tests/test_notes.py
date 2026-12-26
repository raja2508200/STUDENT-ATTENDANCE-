import io
import json


def notebook(source=''):
    return json.dumps(dict(nbformat=4, nbformat_minor=5, metadata={}, cells=[
        dict(cell_type='markdown', metadata={}, source=[source])])).encode()


def upload(client, batch, kind='notes', content=None):
    return client.post('/api/learning/files', data=dict(
        batchId=batch, kind=kind, title='Loops',
        file=(io.BytesIO(content if content is not None else notebook()), 'lesson.ipynb')))


def test_notebook_crud(client, batch):
    assert upload(client, batch, content=b'not a notebook').status_code == 422
    assert upload(client, batch, content=b'[]').status_code == 422
    response = upload(client, batch)
    assert response.status_code == 201
    fid = response.json['data']['fileId']
    url = '/api/learning/files/' + fid
    assert client.get(url).data == notebook()
    updated = notebook('Updated lesson')
    response = client.patch(url, data=dict(title='Updated loops', file=(io.BytesIO(updated), 'updated.ipynb')))
    assert response.status_code == 200
    assert response.json['data']['title'] == 'Updated loops'
    assert 'content' not in response.json['data']
    assert client.get(url).data == updated
    assert client.patch(url, data=dict(title='Invalid', file=(io.BytesIO(b'bad'), 'bad.ipynb'))).status_code == 422
    assert client.get(url).data == updated
    assert client.patch(url, json=dict(title='Renamed')).status_code == 200
    assert client.delete(url).status_code == 200
    assert client.get(url).status_code == 422


def test_attendance_completed_notes(client, batch, student):
    fid = upload(client, batch).json['data']['fileId']
    other_batch = client.post('/api/batches', json=dict(name='Other')).json['data']['batchId']
    foreign = upload(client, other_batch).json['data']['fileId']
    homework = upload(client, batch, kind='homework').json['data']['fileId']
    values = dict(batchId=batch, date='2020-01-02', marks={student['studentId']: 'present'})
    for invalid in ([homework], ['missing'], [fid, fid], 'invalid', [{}]):
        assert client.put('/api/attendance', json=dict(values, completedNoteIds=invalid)).status_code == 422
    saved = client.put('/api/attendance', json=dict(values, completedNoteIds=[fid, foreign]))
    assert saved.status_code == 200
    expected = saved.json['data']['classDay']['completedNotes']
    assert expected[0]['fileId'] == fid and expected[0]['title'] == 'Loops'
    assert client.get('/api/attendance', query_string=dict(batchId=batch, date=values['date'])).json['data']['classDay']['completedNotes'] == expected
    client.delete('/api/learning/files/' + fid)
    correction = dict(values, confirmOverwrite=True, reason='Correct register')
    assert client.put('/api/attendance', json=correction).json['data']['classDay']['completedNotes'] == expected
    assert client.put('/api/attendance', json=dict(correction, completedNoteIds=[fid])).status_code == 200
    cleared = client.put('/api/attendance', json=dict(correction, completedNoteIds=[]))
    assert cleared.json['data']['classDay']['completedNotes'] == []


def test_common_notes_visible_across_batches(client, app, batch, student):
    from test_notes_homework import sign_in
    other = client.post('/api/batches', json=dict(name='Other')).json['data']['batchId']
    common = client.post('/api/learning/files', data=dict(
        file=(io.BytesIO(b'common notes'), 'common.pdf'))).json['data']
    assert common['batchId'] == ''
    legacy = dict(fileId='legacy-note', batchId=other, kind='notes', title='Legacy',
                  filename='legacy.pdf', size=6, content='bGVnYWN5')
    app.extensions['db'].learning_files.insert_one(legacy)
    for selected in (batch, other):
        files = client.get('/api/learning/files', query_string=dict(batchId=selected)).json['data']
        assert {common['fileId'], 'legacy-note'} <= {f['fileId'] for f in files}
    sign_in(client, student['email'], student['mobileNumber'])
    files = client.get('/api/portal').json['data']['files']
    assert {common['fileId'], 'legacy-note'} <= {f['fileId'] for f in files}
    assert client.get('/api/portal/files/' + common['fileId']).data == b'common notes'
    assert client.get('/api/portal/files/legacy-note').data == b'legacy'

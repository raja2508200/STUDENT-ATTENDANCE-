from unittest.mock import MagicMock

import pytest


@pytest.fixture
def smtp(monkeypatch):
    for key, value in {'SMTP_HOST': 'smtp.example.com', 'SMTP_FROM': 'teacher@example.com',
                       'SMTP_USERNAME': 'teacher@example.com', 'SMTP_PASSWORD': 'test-only'}.items():
        monkeypatch.setenv(key, value)
    factory = MagicMock()
    factory.return_value.__enter__.return_value.send_message.return_value = {}
    monkeypatch.setattr('app.attendance_email.smtplib.SMTP', factory)
    return factory


def submit(client, batch, student, **extra):
    return client.put('/api/attendance', json={'batchId': batch, 'date': '2020-01-02',
                     'marks': {student['studentId']: 'absent'}, **extra})


def test_one_private_batch_email(client, batch, student, smtp):
    other = client.post('/api/students', json={'fullName': 'Other Learner', 'email': 'other@example.com',
        'mobileNumber': '9876543211', 'batchId': batch, 'enrollmentDate': '2020-01-01'}).json['data']
    response = submit(client, batch, student,
                      marks={student['studentId']: 'absent', other['studentId']: 'present'})
    assert response.status_code == 200
    assert response.json['data']['emailNotification']['status'] == 'sent'
    connection = smtp.return_value.__enter__.return_value
    message = connection.send_message.call_args.args[0]
    assert message['Subject'] == 'Class Absence - Attendance Reminder'
    assert message['From'].addresses[0].display_name == 'K.RAJA -PYTHON TRAINER'
    assert message['From'].addresses[0].addr_spec == 'teacher@example.com'
    assert 'Dear students,' in message.get_content()
    assert 'Best Regards,\nPython Trainer\nK.Raja' in message.get_content()
    assert student['fullName'] in message.get_content()
    assert other['fullName'] not in message.get_content()
    assert '2020-01-02' in message.get_content()
    assert message['To'] == 'undisclosed-recipients:;' and message['Bcc'] is None
    assert connection.send_message.call_args.kwargs['to_addrs'] == ['asha@example.com']
    connection.starttls.assert_called_once()
    corrected = submit(client, batch, student, confirmOverwrite=True, reason='Correction',
                       marks={student['studentId']: 'present', other['studentId']: 'present'})
    assert corrected.status_code == 200
    connection.send_message.assert_called_once()


def test_email_failure_keeps_attendance(client, batch, student, smtp):
    smtp.side_effect = OSError('unavailable')
    response = submit(client, batch, student)
    assert response.status_code == 200
    assert response.json['data']['emailNotification']['status'] == 'failed'
    saved = client.get('/api/attendance', query_string={'batchId': batch, 'date': '2020-01-02'}).json['data']
    assert saved['absentCount'] == 1
    submit(client, batch, student, confirmOverwrite=True, reason='Correction')
    smtp.assert_called_once()


def test_no_absences_or_invalid_submission_do_not_send(client, batch, student, smtp):
    assert submit(client, batch, student, marks={}).status_code == 422
    smtp.assert_not_called()
    response = submit(client, batch, student, marks={student['studentId']: 'present'})
    assert response.json['data']['emailNotification']['status'] == 'no_absences'
    smtp.assert_not_called()


def test_unconfigured_email(client, batch, student, monkeypatch):
    monkeypatch.delenv('SMTP_PASSWORD', raising=False)
    response = submit(client, batch, student)
    assert response.status_code == 200
    assert response.json['data']['emailNotification']['status'] == 'not_configured'


def test_only_absent_students_in_selected_batch_receive_email(client, batch, student, smtp):
    def add(name, email, mobile, batch_id):
        response = client.post('/api/students', json=dict(fullName=name, email=email,
            mobileNumber=mobile, batchId=batch_id, enrollmentDate='2020-01-01'))
        assert response.status_code == 201
        return response.json['data']

    absent = add('Second Absent', 'second@example.com', '9876543211', batch)
    present = add('Present Learner', 'present@example.com', '9876543212', batch)
    other_batch = client.post('/api/batches', json={'name': 'Other batch'}).json['data']['batchId']
    outsider = add('Other Batch Learner', 'outside@example.com', '9876543213', other_batch)
    response = submit(client, batch, student, marks={student['studentId']: 'absent',
        absent['studentId']: 'absent', present['studentId']: 'present'})
    assert response.json['data']['emailNotification']['status'] == 'sent'
    connection = smtp.return_value.__enter__.return_value
    call = connection.send_message.call_args
    assert call.kwargs['to_addrs'] == ['asha@example.com', 'second@example.com']
    assert call.kwargs['from_addr'] == 'teacher@example.com'
    message = call.args[0]
    assert message['Cc'] is None and message['Bcc'] is None
    expected = (
        'Dear students,\n\nBatch: Python A\nDate: 2020-01-02\n\n'
        'Absent students:\n- Asha Rao\n- Second Absent\n\n'
        'We noticed that the students listed above were absent from the 2020-01-02 Python training session.\n\n'
        'Regular attendance is important for your learning progress.\n\n'
        'Please attend the upcoming classes regularly\nand complete the missed topics.\n\n'
        'Best Regards,\nPython Trainer\nK.Raja\n')
    assert message.get_content() == expected
    for excluded in (present, outsider):
        assert excluded['email'] not in message.as_string()
        assert excluded['fullName'] not in message.get_content()
    connection.send_message.assert_called_once()


def test_recipient_emails_are_normalized_and_deduplicated(app, batch, smtp):
    from app.attendance_email import send_attendance_email

    database = app.extensions['db']
    database.class_days.insert_one({'batchId': batch, 'date': '2020-01-02', 'version': 1})
    attendance = {'absent': [
        {'fullName': 'Learner', 'email': ' ASHA@EXAMPLE.COM '},
        {'fullName': 'Learner duplicate', 'email': 'asha@example.com'},
        {'fullName': 'Missing email', 'email': ''},
    ]}
    result = send_attendance_email(database, batch, '2020-01-02', attendance, app.logger)
    assert result['status'] == 'sent'
    call = smtp.return_value.__enter__.return_value.send_message.call_args
    assert call.kwargs['to_addrs'] == ['asha@example.com']


@pytest.mark.parametrize('method,stage', [
    ('ehlo', 'greeting'), ('starttls', 'starttls'),
    ('login', 'authentication'), ('send_message', 'send'),
])
def test_disconnect_logs_stage_without_sensitive_details(client, batch, student, smtp, caplog, method, stage):
    from smtplib import SMTPServerDisconnected

    connection = smtp.return_value.__enter__.return_value
    getattr(connection, method).side_effect = SMTPServerDisconnected('sensitive-server-details')
    response = submit(client, batch, student)
    assert response.status_code == 200
    assert response.json['data']['emailNotification']['status'] == 'failed'
    assert f'SMTPServerDisconnected, stage={stage}' in caplog.text
    assert 'sensitive-server-details' not in caplog.text
    assert 'test-only' not in caplog.text
    assert client.get('/api/attendance', query_string={
        'batchId': batch, 'date': '2020-01-02'}).json['data']['absentCount'] == 1

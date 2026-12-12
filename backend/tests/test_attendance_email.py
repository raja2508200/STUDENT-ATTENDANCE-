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
    assert message['To'] == 'teacher@example.com' and message['Bcc'] is None
    assert connection.send_message.call_args.kwargs['to_addrs'] == ['asha@example.com', 'other@example.com']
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

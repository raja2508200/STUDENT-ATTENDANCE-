from io import BytesIO

from openpyxl import Workbook


def upload(client, batch, rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(['fullName', 'email', 'mobileNumber'])
    for row in rows:
        sheet.append(row)
    content = BytesIO()
    workbook.save(content)
    workbook.close()
    content.seek(0)
    return client.post('/api/students/import', data={
        'batchId': batch, 'file': (content, 'students.xlsx')})


def test_import_skips_existing_and_repeated_emails(client, batch, student, app):
    entries = [
        ['Changed name', ' ASHA@EXAMPLE.COM ', '9876543210'],
        ['New Learner', 'new@example.com', '9876543211'],
        ['Duplicate name', ' NEW@example.com ', '9876543212'],
        ['New Learner', 'different@example.com', '9876543213'],
    ]
    result = upload(client, batch, entries)
    assert result.status_code == 201
    assert result.json['data'] == {'imported': 2, 'skipped': 2}
    assert len(list(app.extensions['db'].students.find({}))) == 3
    assert app.extensions['db'].students.find_one({'studentId': student['studentId']})['fullName'] == student['fullName']
    assert upload(client, batch, entries).json['data'] == {'imported': 0, 'skipped': 4}


def test_invalid_import_rolls_back_new_students(client, batch, app):
    result = upload(client, batch, [
        ['New Learner', 'new@example.com', '9876543211'],
        ['Invalid Learner', 'invalid', '9876543212'],
    ])
    assert result.status_code == 422
    assert list(app.extensions['db'].students.find({})) == []

"""Run with TEST_DATABASE_URL pointing to a disposable PostgreSQL database.

Each test uses a separate schema and removes only that schema afterwards.
"""
import os
from uuid import uuid4
import pytest
from app import create_app
from app.storage import DuplicateKeyError


@pytest.fixture
def postgres_pair():
    url = os.getenv('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL is not configured')
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from app.postgres_storage import PostgresDatabase
    schema = 'test_' + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    scoped_url = make_conninfo(url, options=f'-csearch_path={schema}')
    first = second = None
    try:
        first, second = PostgresDatabase(scoped_url), PostgresDatabase(scoped_url)
        create_app(first)
        create_app(second)
        yield first, second
    finally:
        if first:
            first.close()
        if second:
            second.close()
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))


def test_postgres_persistence_uniqueness_and_recovery(postgres_pair):
    first, second = postgres_pair
    first.users.insert_one({'email': 'owner@example.com', 'userId': 'owner'})
    assert second.users.find_one({'email': 'owner@example.com'})['userId'] == 'owner'
    with pytest.raises(DuplicateKeyError):
        second.users.insert_one({'email': 'owner@example.com', 'userId': 'other'})
    assert second.command('ping')['ok'] == 1
    second.close()
    assert second.users.count_documents({}) == 1


def test_postgres_nested_rollback(postgres_pair):
    first, second = postgres_pair
    with pytest.raises(RuntimeError):
        with first.transaction():
            first.batches.insert_one({'batchId': 'batch', 'name': 'Rollback'})
            first.audit_logs.insert_one({'action': 'created'})
            raise RuntimeError('Audit failure')
    assert second.batches.count_documents({}) == 0
    assert second.audit_logs.count_documents({}) == 0


def test_postgres_attendance_and_file_roundtrip(postgres_pair, monkeypatch):
    from app.models import today
    from app.services import add_student, save_attendance
    from app import services
    import io
    first, second = postgres_pair
    app = create_app(first)
    first.batches.insert_one({'batchId': 'batch', 'name': 'Online'})
    student = add_student(first, {'batchId': 'batch', 'fullName': 'Test Student',
        'email': 'student@example.com', 'mobileNumber': '9999999999', 'enrollmentDate': '2020-01-01'})
    submission = {'batchId': 'batch', 'date': today(), 'marks': {student['studentId']: 'present'}}
    original = services.audit
    def fail(*args, **kwargs):
        raise RuntimeError('Audit failure')
    monkeypatch.setattr(services, 'audit', fail)
    with pytest.raises(RuntimeError):
        save_attendance(first, submission, 'trainer', True)
    assert second.attendance.count_documents({}) == 0
    monkeypatch.setattr(services, 'audit', original)
    assert save_attendance(first, submission, 'trainer', True)['presentCount'] == 1
    assert second.attendance.count_documents({}) == 1
    first.users.insert_one({'email': 'owner@example.com', 'userId': 'trainer', 'role': 'trainer'})
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(userId='trainer', csrf='csrf')
    headers = {'X-CSRF-Token': 'csrf'}
    test = client.post('/api/tests', json={'batchId': 'batch', 'testName': 'Paper', 'scheduledDate': today()}, headers=headers).json['data']
    url = '/api/tests/' + test['testId'] + '/files'
    saved = client.post(url, data={'file': (io.BytesIO(b'paper'), 'paper.txt')}, headers=headers)
    assert saved.status_code == 201
    assert client.get(url + '/' + saved.json['data']['fileId']).data == b'paper'

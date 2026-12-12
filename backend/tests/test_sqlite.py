"""Transaction and persistence checks against real SQLite files."""
import pytest
from app import create_app
from app.storage import Database
from app.services import add_student, save_attendance
from app.models import today


def test_transaction_rollback(tmp_path, monkeypatch):
    from app import services
    db = Database(tmp_path / 'rollback.sqlite3')
    create_app(db)
    db.batches.insert_one({'batchId': 'batch', 'name': 'Test'})
    student = add_student(db, {'batchId': 'batch', 'fullName': 'Test Student',
        'email': 'integration@example.com', 'mobileNumber': '9999999999', 'enrollmentDate': '2020-01-01'})
    submission = {'batchId': 'batch', 'date': today(), 'marks': {student['studentId']: 'present'}}
    original = services.audit
    def fail(*args, **kwargs):
        raise RuntimeError('Simulated audit failure')
    monkeypatch.setattr(services, 'audit', fail)
    with pytest.raises(RuntimeError):
        save_attendance(db, submission, 'trainer', True)
    assert db.attendance.count_documents({}) == 0
    assert not db.class_days.find_one({}).get('submittedAt')
    assert 'lockedAt' not in db.class_days.find_one({})
    monkeypatch.setattr(services, 'audit', original)
    assert save_attendance(db, submission, 'trainer', True)['presentCount'] == 1
    db.close()


def test_persistence_and_cross_connection_uniqueness(tmp_path):
    from app.storage import DuplicateKeyError
    path = tmp_path / 'persistent.sqlite3'
    first, second = Database(path), Database(path)
    create_app(first)
    create_app(second)
    first.users.insert_one({'email': 'admin', 'userId': 'admin'})
    assert second.users.find_one({'email': 'admin'})['userId'] == 'admin'
    with pytest.raises(DuplicateKeyError):
        second.users.insert_one({'email': 'admin', 'userId': 'other'})
    first.close()
    second.close()
    reopened = Database(path)
    assert reopened.users.count_documents({'email': 'admin'}) == 1
    reopened.close()

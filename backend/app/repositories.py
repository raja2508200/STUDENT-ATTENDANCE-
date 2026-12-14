from .models import Invalid

def public(doc):
    return {k: v for k, v in doc.items() if k != '_id'} if doc else None

def rows(collection, query=None):
    return [public(x) for x in collection.find(query or {})]

def require(db, collection, identity, value):
    doc = db[collection].find_one({identity: value})
    if not doc:
        raise Invalid(f'{collection}: referenced record does not exist.')
    return public(doc)

def indexes(db):
    for collection, keys in {
        'learning_files': [('fileId', 1)],
        'attendance_requests': [('studentId', 1), ('date', 1)],
        'test_files': [('fileId', 1)], 'users': [('email', 1)], 'batches': [('batchId', 1)],
        'students': [('studentId', 1)], 'tests': [('testId', 1)],
        'google_forms': [('formId', 1)], 'google_connections': [('userId', 1)],
        'google_sync_state': [('formId', 1)],
        'google_response_reviews': [('formId', 1), ('responseId', 1)],
        'attendance': [('batchId', 1), ('studentId', 1), ('attendanceDate', 1)],
        'class_days': [('batchId', 1), ('date', 1)],
        'student_test_status': [('testId', 1), ('studentId', 1)],
    }.items():
        db[collection].create_index(keys, unique=True)
    for field in ('email', 'normalizedMobile'):
        db.students.create_index([('batchId', 1), (field, 1)], unique=True)
    db.students.create_index([('googleFormId', 1), ('googleResponseId', 1)], unique=True,
                             partialFilterExpression={'googleResponseId': {'$type': 'string'}})
    db.students.create_index([('batchId', 1), ('status', 1), ('enrollmentDate', 1)])
    db.attendance.create_index([('attendanceDate', 1), ('batchId', 1)])
    db.tests.create_index([('batchId', 1), ('scheduledDate', 1)])
    db.audit_logs.create_index([('createdAt', -1)])

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from app.storage import Database
from werkzeug.security import generate_password_hash
from app import create_app

@pytest.fixture
def app(monkeypatch):
    db=Database(':memory:')
    app=create_app(db)
    db.users.insert_one(dict(userId='trainer',email='trainer@example.com',role='trainer',passwordHash=generate_password_hash('correct-password')))
    yield app
    db.close()

@pytest.fixture
def client(app):
    client=app.test_client()
    csrf=client.get('/api/auth/csrf').json['data']['csrfToken']
    login=client.post('/api/auth/login',json={'email':'trainer@example.com','password':'correct-password'},headers={'X-CSRF-Token':csrf})
    csrf=login.json['data']['csrfToken']
    client.environ_base['HTTP_X_CSRF_TOKEN']=csrf
    return client

@pytest.fixture
def batch(client):
    return client.post('/api/batches',json={'name':'Python A'}).json['data']['batchId']

@pytest.fixture
def student(client,batch):
    return client.post('/api/students',json={'fullName':'Asha Rao','mobileNumber':'9876543210','email':'asha@example.com','batchId':batch,'enrollmentDate':'2020-01-01'}).json['data']

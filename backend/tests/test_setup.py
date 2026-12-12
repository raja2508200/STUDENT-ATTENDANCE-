from app import create_app
from app.storage import Database


def test_first_account_requires_token_and_cannot_be_repeated(monkeypatch):
    token = 'a-random-setup-token-with-at-least-32-characters'
    monkeypatch.setenv('SETUP_TOKEN', token)
    database = Database(':memory:')
    app = create_app(database)
    client = app.test_client()
    data = {'email': 'owner@example.com', 'password': 'strong-password-123'}
    assert client.post('/api/auth/setup', json=data).status_code == 403
    headers = {'X-Setup-Token': token}
    assert client.post('/api/auth/setup', json={**data, 'password': 'short'}, headers=headers).status_code == 422
    assert client.post('/api/auth/setup', json=data, headers=headers).status_code == 201
    assert client.post('/api/auth/setup', json={**data, 'email': 'other@example.com'}, headers=headers).status_code == 409
    csrf = client.get('/api/auth/csrf').json['data']['csrfToken']
    assert client.post('/api/auth/login', json=data, headers={'X-CSRF-Token': csrf}).status_code == 200
    assert client.get('/api/auth/me').json['data']['email'] == data['email']
    database.close()


def test_setup_disabled_without_token(monkeypatch):
    monkeypatch.delenv('SETUP_TOKEN', raising=False)
    database = Database(':memory:')
    app = create_app(database)
    assert app.test_client().post('/api/auth/setup', json={}).status_code == 403
    database.close()


def test_vercel_requires_external_database(monkeypatch):
    import pytest
    monkeypatch.setenv('VERCEL', '1')
    monkeypatch.setenv('FLASK_SECRET_KEY', 'x' * 64)
    monkeypatch.delenv('DATABASE_URL', raising=False)
    with pytest.raises(RuntimeError, match='DATABASE_URL'):
        create_app()

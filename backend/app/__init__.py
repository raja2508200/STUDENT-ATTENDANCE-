import os
import secrets
from datetime import timedelta
from flask import Flask, jsonify, request, session
from flask_cors import CORS
from pathlib import Path
import sqlite3
from .storage import Database, DatabaseError, DuplicateKeyError
from werkzeug.exceptions import HTTPException
from .models import Invalid
from .repositories import indexes

def create_app(test_db=None):
    app = Flask(__name__)
    secret = os.getenv('FLASK_SECRET_KEY', '')
    if test_db is None and (len(secret) < 32 or secret.startswith('replace-')):
        raise RuntimeError('Set FLASK_SECRET_KEY to a random value of at least 32 characters.')
    app.config.update(SECRET_KEY=secret or secrets.token_hex(32), SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.getenv('COOKIE_SECURE','false').lower()=='true',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=11*1024*1024)
    app.config['DATABASE_TRANSACTIONS'] = True
    if test_db is not None:
        db = test_db
        app.config['TESTING'] = True
    else:
        if os.getenv('DATABASE_URL'):
            from .postgres_storage import PostgresDatabase
            db = PostgresDatabase(os.environ['DATABASE_URL'])
        else:
            if os.getenv('VERCEL'):
                raise RuntimeError('Set DATABASE_URL to a hosted PostgreSQL URL on Vercel.')
            filename = Path(os.getenv('SQLITE_PATH', 'data/classroom.sqlite3'))
            if not filename.is_absolute():
                filename = Path(__file__).resolve().parents[1] / filename
            db = Database(filename)
    app.extensions['db'] = db
    indexes(db)
    if os.getenv('DATABASE_URL') and test_db is None:
        db.close()
        @app.teardown_appcontext
        def close_database(error=None):
            db.close()
        import psycopg
        @app.errorhandler(psycopg.Error)
        def postgres_error(exc):
            app.logger.exception('PostgreSQL operation failed')
            return jsonify(error={'message': 'Database unavailable. Retry shortly.'}), 503
    CORS(app, origins=[os.getenv('FRONTEND_URL','http://localhost:5173')], supports_credentials=True)
    @app.before_request
    def security():
        if request.method == 'OPTIONS' or request.path in ('/api/auth/login','/api/auth/csrf','/api/auth/setup','/api/health'):
            return
        if not session.get('userId'):
            return jsonify(error={'message': 'Please sign in.'}), 401
        if session.get('studentId'):
            student = db.students.find_one({'studentId': session['studentId'], 'status': 'active'})
            if not student:
                session.clear()
                return jsonify(error={'message': 'Student account unavailable.'}), 401
            if not (request.path.startswith('/api/portal') or request.path in ('/api/auth/me', '/api/auth/logout')):
                return jsonify(error={'message': 'Admin access required.'}), 403
            if request.method not in ('GET','HEAD') and not secrets.compare_digest(request.headers.get('X-CSRF-Token',''), session.get('csrf','missing')):
                return jsonify(error={'message': 'Invalid CSRF token.'}), 403
            return
        user = db.users.find_one({'userId': session['userId']})
        if not user or user.get('role') not in ('admin', 'trainer'):
            session.clear()
            return jsonify(error={'message': 'Trainer access is required.'}), 403
        if request.method not in ('GET','HEAD') and not secrets.compare_digest(request.headers.get('X-CSRF-Token',''), session.get('csrf','missing')):
            return jsonify(error={'message': 'Invalid CSRF token. Refresh and retry.'}), 403
    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Cache-Control']='no-store'
        response.headers['Referrer-Policy']='same-origin'
        return response
    @app.errorhandler(Invalid)
    def invalid(exc):
        return jsonify(error={'message': str(exc)}), 422
    @app.errorhandler(DuplicateKeyError)
    def duplicate(exc):
        return jsonify(error={'message': 'Duplicate record. Review the existing student email/mobile in this batch before retrying.', 'code':'duplicate_review'}), 409
    @app.errorhandler(DatabaseError)
    @app.errorhandler(sqlite3.Error)
    def database_error(exc):
        app.logger.exception('Database operation failed')
        return jsonify(error={'message': 'Database unavailable or write failed. Reload before retrying.'}), 503
    @app.errorhandler(Exception)
    def unexpected(exc):
        if isinstance(exc, HTTPException):
            return jsonify(error={'message': exc.description}), exc.code
        app.logger.exception('Request failed')
        return jsonify(error={'message': 'Operation failed. Check server logs and retry.'}), 500
    from .routes import api
    app.register_blueprint(api, url_prefix='/api')
    return app

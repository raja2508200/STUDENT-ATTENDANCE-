"""Explicit administrative bootstrap; never creates an account on web startup."""
import os
from getpass import getpass
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash
load_dotenv()
from app import create_app
from app.models import uid, now

if __name__ == '__main__':
    app=create_app()
    email=os.getenv('ADMIN_EMAIL') or input('Admin email: ').strip().lower()
    password=os.getenv('ADMIN_PASSWORD') or getpass('Admin password (minimum 6 characters): ')
    if len(password)<6: raise SystemExit('Use at least 6 characters.')
    db=app.extensions['db']
    if db.users.find_one({'email':email}): raise SystemExit('Account already exists; no changes made.')
    db.users.insert_one(dict(userId=uid(),email=email,passwordHash=generate_password_hash(password),role='trainer',createdAt=now()))
    print('Trainer account created.')

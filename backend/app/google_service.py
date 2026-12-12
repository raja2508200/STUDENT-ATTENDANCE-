import json
import os
from cryptography.fernet import Fernet
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from google.auth.transport.requests import Request
from .storage import DuplicateKeyError
from .models import Invalid, now
from .repositories import require, public
from .services import add_student

SCOPES = ['https://www.googleapis.com/auth/forms.body', 'https://www.googleapis.com/auth/forms.responses.readonly']

def cipher():
    try:
        return Fernet(os.environ['TOKEN_ENCRYPTION_KEY'].encode())
    except (KeyError, ValueError):
        raise Invalid('Configure TOKEN_ENCRYPTION_KEY with a Fernet key on the server.')

def flow(state=None):
    if not os.getenv('GOOGLE_CLIENT_ID') or not os.getenv('GOOGLE_CLIENT_SECRET'):
        raise Invalid('Configure Google OAuth client ID, client secret and redirect URI on the server.')
    cipher()
    return Flow.from_client_config({'web': {'client_id': os.environ['GOOGLE_CLIENT_ID'],
        'client_secret': os.environ['GOOGLE_CLIENT_SECRET'], 'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
        'token_uri': 'https://oauth2.googleapis.com/token'}}, scopes=SCOPES, state=state,
        redirect_uri=os.environ.get('GOOGLE_REDIRECT_URI','http://localhost:5000/api/google/callback'))

def store_credentials(db, user, credentials):
    db.google_connections.update_one({'userId': user}, {'$set': {
        'encryptedCredentials': cipher().encrypt(credentials.to_json().encode()).decode(), 'updatedAt': now()}}, upsert=True)

def client(db, user):
    connection = db.google_connections.find_one({'userId': user})
    if not connection:
        raise Invalid('Connect your Google account before creating or syncing forms.')
    creds = Credentials.from_authorized_user_info(json.loads(cipher().decrypt(connection['encryptedCredentials'].encode())))
    if creds.expired:
        if not creds.refresh_token:
            raise Invalid('Google authorization expired. Reconnect your Google account.')
        creds.refresh(Request())
        store_credentials(db, user, creds)
    return build('forms', 'v1', credentials=creds, cache_discovery=False)

def create_form(db, user, batch_id):
    batch = require(db, 'batches', 'batchId', batch_id)
    api = client(db, user).forms()
    result = api.create(body={'info': {'title': f"Python Training Student Registration - {batch['name']}"}}).execute()
    form_id = result['formId']
    # Persist immediately so an upstream failure can never silently orphan a form.
    record = dict(formId=form_id, responderUri=result.get('responderUri'), editUrl=f'https://docs.google.com/forms/d/{form_id}/edit',
                  connectionRef=user, batchId=batch_id, status='creating', createdAt=now(), questionIds={})
    db.google_forms.insert_one(record)
    try:
        fields = [('fullName','Student Full Name'), ('mobileNumber','Mobile Number'), ('email','Email Address')]
        requests = [{'createItem': {'item': {'title': label, 'questionItem': {'question': {'required': True, 'textQuestion': {}}}},
                                     'location': {'index': i}}} for i, (_,label) in enumerate(fields)]
        update = api.batchUpdate(formId=form_id, body={'requests': requests}).execute()
        mapping = {field: reply['createItem']['questionId'][0] for (field,_),reply in zip(fields, update['replies'])}
        db.google_forms.update_one({'formId': form_id}, {'$set': {'questionIds': mapping}})
        api.setPublishSettings(formId=form_id, body={'publishSettings': {'publishState': {
            'isPublished': True, 'isAcceptingResponses': True}}, 'updateMask': 'publishState'}).execute()
        form = api.get(formId=form_id).execute()
        db.google_forms.update_one({'formId': form_id}, {'$set': {'status': 'published', 'responderUri': form.get('responderUri', result.get('responderUri'))}})
    except Exception:
        db.google_forms.update_one({'formId': form_id}, {'$set': {'status': 'setup_failed'}})
        raise
    return public(db.google_forms.find_one({'formId': form_id}))

def import_response(db, form, response):
    response_id = response['responseId']
    if db.google_response_reviews.find_one({'formId':form.get('formId'), 'responseId':response_id}):
        return 'skipped', None
    if db.students.find_one({'googleFormId': form.get('formId'), 'googleResponseId': response_id}):
        return 'skipped', None
    values = {'batchId': form['batchId']}
    for field, qid in form['questionIds'].items():
        values[field] = response.get('answers', {}).get(qid, {}).get('textAnswers', {}).get('answers', [{}])[0].get('value', '')
    # The Google submission date defines enrollment, not the later sync date.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if response.get('createTime'):
        values['enrollmentDate'] = datetime.fromisoformat(response['createTime'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
    try:
        add_student(db, values, response_id, form.get('formId'))
        return 'imported', None
    except (Invalid, DuplicateKeyError) as exc:
        candidates = list(db.students.find({'batchId': form['batchId'], '$or': [
            {'email': str(values.get('email','')).strip().lower()}, {'mobileNumber': values.get('mobileNumber')}]}))
        return 'review', dict(responseId=response_id, values=values, reason='Duplicate email/mobile: review existing student.' if isinstance(exc, DuplicateKeyError) else str(exc),
                            candidates=[c['studentId'] for c in candidates],
                            candidateDetails=[dict(studentId=c['studentId'],fullName=c['fullName'],email=c['email']) for c in candidates])

def sync(db, user, form_id):
    form = require(db, 'google_forms', 'formId', form_id)
    if form['connectionRef'] != user:
        raise Invalid('Only the connected Google account owner can sync this form.')
    if form['status'] != 'published':
        raise Invalid('Form setup did not complete. Open the saved edit URL to inspect it, then create a new registration form.')
    api = client(db, user).forms().responses()
    result = dict(imported=0, skipped=0, review=0, reviews=[])
    token = None
    try:
        while True:
            page = api.list(formId=form_id, pageSize=500, **({'pageToken': token} if token else {})).execute()
            for response in page.get('responses', []):
                status, review = import_response(db, form, response)
                result[status] += 1
                if review:
                    result['reviews'].append(review)
            token = page.get('nextPageToken')
            if not token:
                break
        result['lastSyncAt'] = now()
        db.google_sync_state.update_one({'formId': form_id}, {'$set': dict(result, error=None)}, upsert=True)
        return result
    except Exception:
        db.google_sync_state.update_one({'formId': form_id}, {'$set': {'error': 'Sync interrupted. Reconnect Google and retry; imported responses are retained.'}}, upsert=True)
        raise

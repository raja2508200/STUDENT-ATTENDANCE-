from datetime import datetime, timezone, date
from zoneinfo import ZoneInfo
from uuid import uuid4
import re
from email_validator import validate_email, EmailNotValidError

def now():
    return datetime.now(timezone.utc).isoformat()

def today():
    return datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()

def uid():
    return uuid4().hex

class Invalid(ValueError):
    pass

def text(data, key, maximum=200, required=True):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise Invalid(f'{key} must be text between {1 if required else 0} and {maximum} characters.')
    return value.strip()

def day(value):
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError()
        return value
    except (ValueError, TypeError):
        raise Invalid('Use a valid YYYY-MM-DD date.')

def student_data(data):
    try:
        email = validate_email(text(data, 'email'), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise Invalid(str(exc))
    mobile = re.sub(r'[\s()\-]', '', text(data, 'mobileNumber'))
    if not re.fullmatch(r'\+?[0-9]{10,15}', mobile):
        raise Invalid('Mobile number must contain 10–15 digits, with an optional + prefix.')
    status = data.get('status', 'active')
    if status not in ('active', 'inactive'):
        raise Invalid('Invalid student status.')
    return dict(fullName=text(data, 'fullName'), email=email, mobileNumber=mobile,
                normalizedMobile=mobile.lstrip('+'), batchId=text(data, 'batchId'),
                enrollmentDate=day(data.get('enrollmentDate', today())), status=status)

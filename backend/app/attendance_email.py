"""Send one batch announcement after the first successful attendance submission."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from .models import now, today
from .services import eligible


def send_attendance_email(db, batch_id, date, attendance, logger):
    key = {'batchId': batch_id, 'date': date}
    # Atomic claim across workers. Corrections never send another announcement.
    claimed = db.class_days.find_one_and_update(
        {**key, 'version': 1, 'emailStatus': {'$exists': False}},
        {'$set': {'emailStatus': 'sending', 'emailAttemptedAt': now()}})
    if claimed is None:
        saved = db.class_days.find_one(key) or {}
        return {'status': saved.get('emailStatus', 'skipped')}

    status = 'failed'
    try:
        host = os.getenv('SMTP_HOST', '')
        sender = os.getenv('SMTP_FROM', '')
        username = os.getenv('SMTP_USERNAME', '')
        password = os.getenv('SMTP_PASSWORD', '')
        if not all((host, sender, username, password)):
            status = 'not_configured'
        elif not attendance['absent']:
            status = 'no_absences'
        else:
            recipients = sorted({s['email'] for s in db.students.find({})
                                 if s.get('status') == 'active' and eligible(s, batch_id, date)})
            if not recipients:
                status = 'no_recipients'
            else:
                batch = db.batches.find_one({'batchId': batch_id})
                names = '\n'.join('- ' + s['fullName'] for s in attendance['absent'])
                message = EmailMessage()
                message['Subject'] = "Class Absence - Attendance Reminder"
                message['From'] = formataddr(('K.RAJA -PYTHON TRAINER', sender))
                message['To'] = sender
                message['Date'] = formatdate(localtime=False)
                message['Message-ID'] = make_msgid()
                session_label = "today's" if date == today() else f"the {date}"
                message.set_content(
                    "Dear students,\n\n"
                    f"Batch: {batch['name']}\nDate: {date}\n\n"
                    f"Absent students:\n{names}\n\n"
                    f"We noticed that the students listed above were absent from {session_label} Python training session.\n\n"
                    "Regular attendance is important for your learning progress.\n\n"
                    "Please attend the upcoming classes regularly\n"
                    "and complete the missed topics.\n\n"
                    "Best Regards,\nPython Trainer\nK.Raja\n")
                # One message, private recipient envelope; no student addresses in headers.
                with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=20) as smtp:
                    smtp.ehlo()
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                    smtp.login(username, password)
                    refused = smtp.send_message(message, from_addr=sender, to_addrs=recipients)
                    status = 'partial' if refused else 'sent'
    except Exception as exc:
        # Do not log credentials, message contents, or raw SMTP errors.
        logger.warning('Attendance email failed (%s)', type(exc).__name__)
    db.class_days.update_one(key, {'$set': {'emailStatus': status, 'emailUpdatedAt': now()}})
    return {'status': status}

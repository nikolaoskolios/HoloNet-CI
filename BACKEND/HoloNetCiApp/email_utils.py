import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    host = os.environ.get('SMTP_HOST', '')
    if not host:
        logger.warning('SMTP_HOST not set - email NOT sent. To=%s Subject=%s\n%s', to, subject, body)
        return

    message = EmailMessage()
    message['From'] = os.environ.get('SMTP_FROM', 'holonet-ci@localhost')
    message['To'] = to
    message['Subject'] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(host, int(os.environ.get('SMTP_PORT', '587')), timeout=15) as smtp:
            smtp.starttls()
            username = os.environ.get('SMTP_USERNAME', '')
            if username:
                smtp.login(username, os.environ.get('SMTP_PASSWORD', ''))
            smtp.send_message(message)
    except Exception:
        # Runs as a background task: a mail failure must never surface as a request error.
        logger.exception('Failed to send email to %s', to)

"""Sends email through any SMTP server (Gmail works with an app password). Off until SMTP_HOST and SMTP_FROM are set."""
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger("wedsnap.mail")


def email_enabled() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def send_email(to: str, subject: str, body: str) -> bool:
    if not email_enabled():
        if settings.app_env != "production":
            # Development convenience only: the message (including any reset link) is printed here.
            log.warning("EMAIL IS NOT SET UP. Would have sent to %s | %s\n%s", to, subject, body)
        else:
            log.error("Email is not set up, so '%s' could not be sent to %s", subject, to)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
            s.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password)
            s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        log.error("Could not send email to %s: %s", to, type(e).__name__)
        return False

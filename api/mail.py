"""The one email the app sends: a sign-in code, over SMTP, so any mail service
works (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM).

Without SMTP_HOST there is no sign-in by email, except that MAIL_TO_LOG=1 prints
the message to the server's log instead of sending it: for development only.
"""

from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

TEXT = {
    "lt": (
        "{code} – jūsų Seimotekos prisijungimo kodas",
        "Jūsų prisijungimo kodas: {code}\n\n"
        "Kodas galioja {minutes} min. Niekam jo neperduokite.\n"
        "Jei jungėtės ne jūs, šio laiško galite nepaisyti.\n",
    ),
    "en": (
        "{code} is your Seimoteka sign-in code",
        "Your sign-in code: {code}\n\n"
        "It works for {minutes} minutes. Do not share it with anyone.\n"
        "If you did not try to sign in, you can ignore this email.\n",
    ),
}


def to_log() -> bool:
    return os.getenv("MAIL_TO_LOG") == "1"


def available() -> bool:
    return bool(os.getenv("SMTP_HOST")) or to_log()


def send_code(email: str, code: str, lang: str, minutes: int) -> None:
    """Send the code; raises OSError or smtplib.SMTPException if it cannot."""
    subject, body = TEXT[lang]
    message = EmailMessage()
    message["From"] = os.getenv("MAIL_FROM", "seimoteka@localhost")
    message["To"] = email
    message["Subject"] = subject.format(code=code)
    message.set_content(body.format(code=code, minutes=minutes))
    if to_log():
        print(f"MAIL_TO_LOG: code {code} for {email}", flush=True)
        return
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587"))
    tls = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=10, context=tls)
    else:
        server = smtplib.SMTP(host, port, timeout=10)
    with server:
        if port != 465:
            server.starttls(context=tls)
        if user := os.getenv("SMTP_USER"):
            server.login(user, os.getenv("SMTP_PASSWORD", ""))
        server.send_message(message)

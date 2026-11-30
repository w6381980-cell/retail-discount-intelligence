"""mailer.py - send e-mail through any SMTP server (Gmail works for free with an app password).

.env:
    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=587                  (587 = STARTTLS, 465 = SSL)
    SMTP_USER=you@gmail.com
    SMTP_PASSWORD=<16-character Google app password, NOT your normal password>
    SMTP_FROM=Retail Discount Intelligence <you@gmail.com>   (optional)
If SMTP is not configured, send() prints the message in the terminal instead (handy for testing).
"""
import os
import smtplib
import ssl
from email.message import EmailMessage


def configured():
    return all(os.getenv(k, "").strip() for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def send(to, subject, text, html=None):
    """Returns True if the mail was handed to the SMTP server (or printed in dev mode)."""
    if not configured():
        print(f"\n[mail not configured - printed instead]\nTo: {to}\nSubject: {subject}\n{text}\n")
        return True
    host, port = os.getenv("SMTP_HOST").strip(), int(os.getenv("SMTP_PORT", "587"))
    user, pw = os.getenv("SMTP_USER").strip(), os.getenv("SMTP_PASSWORD").strip()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.getenv("SMTP_FROM", "").strip() or user, to, subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as s:
                s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls(context=ctx)
                s.login(user, pw)
                s.send_message(msg)
        return True
    except Exception as e:
        print(f"[mail] sending to {to} failed: {type(e).__name__}: {e}")
        return False

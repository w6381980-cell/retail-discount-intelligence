"""auth.py - users, password check, simple login throttling.

SQL mode : users live in the app_users table (create them with  python src/create_user.py).
CSV mode : two throw-away demo users are created at start-up with a random password that is printed once.
Passwords are stored as salted hashes (werkzeug scrypt/pbkdf2) - never as plain text.
"""
import os
import re
import secrets
import time
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

import analytics

DATA_SOURCE = analytics.DATA_SOURCE
_DUMMY_HASH = generate_password_hash("not-a-real-password")
_failed = {}                      # ip -> [timestamps]
MAX_FAILS, WINDOW = 5, 600        # 5 wrong attempts per 10 minutes per address

DEMO_USERS = {}
if DATA_SOURCE == "csv":
    _pw = os.getenv("DEMO_PASSWORD") or secrets.token_urlsafe(8)
    DEMO_USERS = {"admin@demo.local": {"hash": generate_password_hash(_pw), "role": "admin"},
                  "viewer@demo.local": {"hash": generate_password_hash(_pw), "role": "viewer"}}
    print(f"[demo mode] login: admin@demo.local or viewer@demo.local  password: {_pw}")

_engine = None


def _eng():
    global _engine
    if _engine is None:
        from db import get_engine
        _engine = get_engine()
    return _engine


def get_user(email):
    email = (email or "").strip().lower()
    if DATA_SOURCE == "csv":
        u = DEMO_USERS.get(email)
        return {"email": email, **u} if u else None
    from sqlalchemy import text
    with _eng().connect() as c:
        row = c.execute(text("SELECT email, password_hash, role FROM app_users WHERE email = :e"),
                        {"e": email}).first()
    return {"email": row[0], "hash": row[1], "role": row[2]} if row else None


def record_login(email):
    if DATA_SOURCE == "csv":
        return
    from sqlalchemy import text
    with _eng().begin() as c:
        c.execute(text("UPDATE app_users SET last_login = :t WHERE email = :e"),
                  {"t": datetime.now(), "e": email})


def verify(email, password):
    """Returns the user dict or None. Always does one hash check so timing does not reveal valid emails."""
    u = get_user(email)
    ok = check_password_hash(u["hash"] if u else _DUMMY_HASH, password or "")
    return u if (u and ok) else None


def too_many_failures(ip):
    now = time.time()
    _failed[ip] = [t for t in _failed.get(ip, []) if now - t < WINDOW]
    return len(_failed[ip]) >= MAX_FAILS


def note_failure(ip):
    _failed.setdefault(ip, []).append(time.time())


def clear_failures(ip):
    _failed.pop(ip, None)


# ---------------------------------------------------------------- user management (SQL mode)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("admin", "viewer")


def managed():
    """User management works only with SQL Server (CSV mode has throw-away demo users)."""
    return DATA_SOURCE != "csv"


def check_password_rules(pw, email=""):
    """Returns an error text, or None if the password is acceptable."""
    if len(pw or "") < 8:
        return "Password must be at least 8 characters."
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        return "Password must contain at least one letter and one digit."
    if email and pw.lower() == email.lower():
        return "Password must not be the same as the email."
    return None


def log_event(email, ip, event):
    """Audit trail: login_ok, login_fail, logout, password_changed, user_created ... (table login_log)."""
    if not managed():
        return
    try:
        from sqlalchemy import text
        with _eng().begin() as c:
            c.execute(text("INSERT INTO login_log (email, ip, event, at) VALUES (:e, :i, :v, :t)"),
                      {"e": (email or "")[:120], "i": (ip or "")[:60], "v": (event or "")[:160], "t": datetime.now()})
    except Exception:       # a logging problem must never block a login
        pass


def list_users():
    from sqlalchemy import text
    with _eng().connect() as c:
        rows = c.execute(text("SELECT email, role, created_at, last_login FROM app_users ORDER BY email")).all()
    return [{"email": r[0], "role": r[1], "created_at": r[2], "last_login": r[3]} for r in rows]


def recent_events(limit=30):
    from sqlalchemy import text
    with _eng().connect() as c:
        rows = c.execute(text("SELECT email, ip, event, at FROM login_log ORDER BY at DESC")).fetchmany(limit)
    return [{"email": r[0], "ip": r[1], "event": r[2], "at": r[3]} for r in rows]


def admin_count():
    from sqlalchemy import text
    with _eng().connect() as c:
        return c.execute(text("SELECT COUNT(*) FROM app_users WHERE role = 'admin'")).scalar()


def create_user(email, password, role):
    """Returns an error text, or None on success."""
    from sqlalchemy import text
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        return "Enter a valid email address."
    if role not in ROLES:
        return "Role must be admin or viewer."
    err = check_password_rules(password, email)
    if err:
        return err
    if get_user(email):
        return "That email already has an account."
    with _eng().begin() as c:
        c.execute(text("INSERT INTO app_users (email, password_hash, role) VALUES (:e, :h, :r)"),
                  {"e": email, "h": generate_password_hash(password), "r": role})
    return None


def set_password(email, new_password):
    from sqlalchemy import text
    err = check_password_rules(new_password, email)
    if err:
        return err
    with _eng().begin() as c:
        c.execute(text("UPDATE app_users SET password_hash = :h WHERE email = :e"),
                  {"h": generate_password_hash(new_password), "e": email})
    return None


def set_role(email, role):
    from sqlalchemy import text
    if role not in ROLES:
        return "Role must be admin or viewer."
    u = get_user(email)
    if not u:
        return "User not found."
    if u["role"] == "admin" and role != "admin" and admin_count() <= 1:
        return "At least one admin must remain."
    with _eng().begin() as c:
        c.execute(text("UPDATE app_users SET role = :r WHERE email = :e"), {"r": role, "e": email})
    return None


def delete_user(email, acting_email):
    from sqlalchemy import text
    u = get_user(email)
    if not u:
        return "User not found."
    if email == acting_email:
        return "You cannot delete your own account."
    if u["role"] == "admin" and admin_count() <= 1:
        return "At least one admin must remain."
    with _eng().begin() as c:
        c.execute(text("DELETE FROM app_users WHERE email = :e"), {"e": email})
    return None


_buckets = {}


def rate_limited(bucket, ip, limit, window):
    """Counts one hit for (bucket, ip); True when the limit inside `window` seconds is exceeded."""
    now = time.time()
    key = (bucket, ip)
    _buckets[key] = [t for t in _buckets.get(key, []) if now - t < window] + [now]
    return len(_buckets[key]) > limit

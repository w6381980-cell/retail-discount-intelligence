"""
create_user.py - add a website user to SQL Server (app_users).

    python src/create_user.py you@example.com admin
    python src/create_user.py viewer@example.com viewer
The password is typed hidden and stored only as a salted hash.
"""
import getpass
import sys

from sqlalchemy import text
from werkzeug.security import generate_password_hash

from db import get_engine

if len(sys.argv) != 3 or sys.argv[2] not in ("admin", "viewer"):
    raise SystemExit("usage: python src/create_user.py <email> <admin|viewer>")
email, role = sys.argv[1].strip().lower(), sys.argv[2]
pw = getpass.getpass("Password (min 8 characters): ")
if len(pw) < 8 or pw != getpass.getpass("Repeat password: "):
    raise SystemExit("Passwords differ or are shorter than 8 characters.")
with get_engine().begin() as conn:
    n = conn.execute(text("SELECT COUNT(*) FROM app_users WHERE email = :e"), {"e": email}).scalar()
    if n:
        conn.execute(text("UPDATE app_users SET password_hash = :h, role = :r WHERE email = :e"),
                     {"h": generate_password_hash(pw), "r": role, "e": email})
        print(f"updated {email} ({role})")
    else:
        conn.execute(text("INSERT INTO app_users (email, password_hash, role) VALUES (:e, :h, :r)"),
                     {"e": email, "h": generate_password_hash(pw), "r": role})
        print(f"created {email} ({role})")

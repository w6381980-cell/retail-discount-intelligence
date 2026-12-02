r"""
config.py - reads .env and builds the SQL Server connection URL.

ONLINE (free Postgres on Neon): set only   DB_URL=postgresql://user:password@host/dbname?sslmode=require
LOCAL SQL Server - .env (copy from .env.example):
    DB_SERVER=localhost\SQLEXPRESS     <- the name shown in the SSMS connect box
    DB_NAME=RetailDI
    DB_USER=                           <- leave empty to use Windows login
    DB_PASSWORD=
    DB_DRIVER=auto                     <- auto picks the newest installed ODBC driver
"""
import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_SERVER = os.getenv("DB_SERVER", r"localhost\SQLEXPRESS")
DB_NAME = os.getenv("DB_NAME", "RetailDI")
DB_USER = os.getenv("DB_USER", "").strip()
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_DRIVER = os.getenv("DB_DRIVER", "auto").strip()
SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
# optional full override (used for quick tests), e.g. sqlite:///test.db
DB_URL_OVERRIDE = os.getenv("DB_URL", "").strip()
# Neon / Supabase / Render give "postgresql://..." or "postgres://..."; SQLAlchemy needs the psycopg driver name
for _old in ("postgres://", "postgresql://"):
    if DB_URL_OVERRIDE.startswith(_old):
        DB_URL_OVERRIDE = "postgresql+psycopg://" + DB_URL_OVERRIDE[len(_old):]

SYNTH_DIR = ROOT / "data" / "synthetic"


def pick_driver():
    """Return the newest 'ODBC Driver NN for SQL Server' installed, or raise a clear error."""
    if DB_DRIVER and DB_DRIVER.lower() != "auto":
        return DB_DRIVER
    import pyodbc
    found = [d for d in pyodbc.drivers() if "SQL Server" in d]
    numbered = [d for d in found if d.startswith("ODBC Driver")]
    if numbered:
        return sorted(numbered)[-1]
    if found:
        return found[-1]  # e.g. old "SQL Server" driver that ships with Windows
    raise RuntimeError(
        "No SQL Server ODBC driver found. Install 'ODBC Driver 18 for SQL Server' "
        "from Microsoft, then run again."
    )


def odbc_connection_string():
    driver = pick_driver()
    parts = [f"DRIVER={{{driver}}}", f"SERVER={DB_SERVER}", f"DATABASE={DB_NAME}"]
    if DB_USER:
        parts += [f"UID={DB_USER}", f"PWD={DB_PASSWORD}"]
    else:
        parts += ["Trusted_Connection=yes"]
    azure = DB_SERVER.lower().rstrip().endswith("database.windows.net")
    trust = os.getenv("DB_TRUST_CERT", "no" if azure else "yes").strip().lower()
    if "18" in driver or "17" in driver:
        parts += [f"TrustServerCertificate={trust}"]    # local dev: yes. Azure SQL: no (certificate is checked)
        if azure:
            parts += ["Encrypt=yes"]
    parts += [f"Connection Timeout={os.getenv('DB_TIMEOUT', '60')}"]   # a paused Azure SQL database needs time to wake up
    return ";".join(parts)


def connection_url():
    if DB_URL_OVERRIDE:
        return DB_URL_OVERRIDE
    return "mssql+pyodbc:///?odbc_connect=" + quote_plus(odbc_connection_string())

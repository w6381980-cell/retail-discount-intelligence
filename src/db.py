"""db.py - SQLAlchemy engine (one per process) + a connection check."""
import os
import time

from sqlalchemy import create_engine, text

from config import DB_URL_OVERRIDE, connection_url, odbc_connection_string

_engine = None
# Azure SQL (free/serverless) pauses after 15 minutes idle; the first connection then fails with one of these
_WAKING = ("40613", "40197", "40501", "49918", "49919", "49920", "Login timeout expired")


def _creator():
    import pyodbc
    cs = odbc_connection_string()
    for attempt in range(5):
        try:
            return pyodbc.connect(cs)
        except pyodbc.Error as e:
            if attempt < 4 and any(code in str(e) for code in _WAKING):
                time.sleep(15)          # database is waking up - wait and try again
                continue
            raise


def get_engine():
    global _engine
    if _engine is None:
        if DB_URL_OVERRIDE.startswith("postgresql"):
            # Neon puts an idle database to sleep and closes old connections: test before use, recycle often
            _engine = create_engine(DB_URL_OVERRIDE, pool_pre_ping=True, pool_recycle=240, pool_size=5,
                                    connect_args={"connect_timeout": int(os.getenv("DB_TIMEOUT", "30"))})
        elif DB_URL_OVERRIDE:
            _engine = create_engine(DB_URL_OVERRIDE)
        else:
            _engine = create_engine("mssql+pyodbc://", creator=_creator, fast_executemany=True,
                                    pool_pre_ping=True, pool_recycle=1200)
    return _engine


def check():
    eng = get_engine()
    with eng.connect() as conn:
        if eng.dialect.name == "postgresql":
            version = conn.execute(text("SELECT version()")).scalar()
            dbname = conn.execute(text("SELECT current_database()")).scalar()
        else:
            version = conn.execute(text("SELECT @@VERSION")).scalar()
            dbname = conn.execute(text("SELECT DB_NAME()")).scalar()
    print("Connected to database:", dbname)
    print(version.splitlines()[0])


if __name__ == "__main__":
    check()

"""db.py - SQLAlchemy engine + a connection check."""
from sqlalchemy import create_engine, text

from config import connection_url


def get_engine():
    url = connection_url()
    if url.startswith("mssql"):
        return create_engine(url, fast_executemany=True)
    return create_engine(url)


def check():
    eng = get_engine()
    with eng.connect() as conn:
        version = conn.execute(text("SELECT @@VERSION")).scalar()
        dbname = conn.execute(text("SELECT DB_NAME()")).scalar()
    print("Connected to database:", dbname)
    print(version.splitlines()[0])


if __name__ == "__main__":
    check()# SQLAlchemy engine + helper functions

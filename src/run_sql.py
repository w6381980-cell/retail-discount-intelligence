r"""
run_sql.py - run .sql files (T-SQL with GO separators) against the database named in .env.

    python src\run_sql.py sql\01_schema.sql sql\04_views.sql sql\06_auth_upgrade.sql sql\07_auth_fix.sql   (SQL Server)
    python src\run_sql.py sql\postgres\01_schema.sql sql\postgres\02_views.sql                           (Postgres / Neon)

Works for a local SQL Server and for Azure SQL Database. Two kinds of batches are skipped on purpose:
  * 'USE <database>'          (Azure SQL has no USE; the connection already points to the database)
  * 'CREATE DATABASE ...'     (the database already exists - you created it in the Azure portal)
Safe to run again: the scripts only create what is missing.
"""
import re
import sys
from pathlib import Path

from db import get_engine


def batches(sql):
    """Split on GO lines and drop USE / CREATE DATABASE batches."""
    for b in re.split(r"^\s*GO\s*$", sql, flags=re.IGNORECASE | re.MULTILINE):
        b = b.strip()
        body = re.sub(r"--.*", "", re.sub(r"/\*.*?\*/", "", b, flags=re.S)).strip()
        if not body:
            continue
        if re.match(r"USE\s", body, re.I) or re.search(r"CREATE\s+DATABASE", body, re.I):
            continue
        yield b


def pg_statements(sql):
    """PostgreSQL files: no GO. Drop comments, split on ';' at the end of a line."""
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", "", sql)
    for part in re.split(r";[ \t]*(?:\n|$)", sql):
        if part.strip():
            yield part.strip()


def main(paths):
    if not paths:
        raise SystemExit("Usage: python src\\run_sql.py file1.sql [file2.sql ...]")
    eng = get_engine()
    for p in paths:
        f = Path(p)
        if not f.exists():
            raise SystemExit(f"File not found: {p}")
        text_ = f.read_text(encoding="utf-8-sig")
        todo = list(pg_statements(text_) if eng.dialect.name == "postgresql" else batches(text_))
        for i, b in enumerate(todo, 1):
            try:
                with eng.begin() as conn:
                    conn.exec_driver_sql(b)
            except Exception as e:
                first = b.strip().splitlines()[0][:80]
                raise SystemExit(f"\nFAILED in {f.name}, batch {i} ({first})\n{type(e).__name__}: {e}")
        print(f"ok  {f.name}  ({len(todo)} batches)")
    print("done.")


if __name__ == "__main__":
    main(sys.argv[1:])

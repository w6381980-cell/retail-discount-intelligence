"""
etl.py - loads the synthetic CSVs into SQL Server (tables made by sql/01_schema.sql).

    python src/etl.py --check     # only test the connection
    python src/etl.py             # reload everything (deletes old rows first)
"""
import argparse

import pandas as pd
from sqlalchemy import text

from config import SYNTH_DIR
from db import check, get_engine

# delete in child -> parent order (foreign keys)
CLEAR_ORDER = ["orders", "daily_customer_summary", "customer_features",
               "customers", "platforms", "sale_calendar"]


def load():
    eng = get_engine()

    platforms = pd.read_csv(SYNTH_DIR / "platforms.csv", parse_dates=["approx_launch_date"])
    platforms["approx_launch_date"] = platforms["approx_launch_date"].dt.date
    customers = pd.read_csv(SYNTH_DIR / "customers.csv", parse_dates=["signup_date"])
    customers["signup_date"] = customers["signup_date"].dt.date
    sale_cal = pd.read_csv(SYNTH_DIR / "sale_calendar.csv", parse_dates=["start_date", "end_date"])
    sale_cal["start_date"] = sale_cal["start_date"].dt.date
    sale_cal["end_date"] = sale_cal["end_date"].dt.date
    orders = pd.read_csv(SYNTH_DIR / "orders.csv", parse_dates=["order_date"])
    orders["order_date"] = orders["order_date"].dt.date

    with eng.begin() as conn:
        for t in CLEAR_ORDER:
            conn.execute(text(f"DELETE FROM {t}"))
        if eng.dialect.name == "mssql":
            conn.execute(text("DBCC CHECKIDENT ('sale_calendar', RESEED, 0)"))
        elif eng.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE sale_calendar ALTER COLUMN sale_id RESTART WITH 1"))

    with eng.begin() as conn:
        platforms.to_sql("platforms", conn, if_exists="append", index=False)
        customers.to_sql("customers", conn, if_exists="append", index=False, chunksize=2000)
        sale_cal.to_sql("sale_calendar", conn, if_exists="append", index=False)
        orders.to_sql("orders", conn, if_exists="append", index=False, chunksize=5000)

    with eng.connect() as conn:
        for t in ["platforms", "customers", "sale_calendar", "orders"]:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            print(f"{t:15s} {n:>9,} rows")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only test the connection")
    a = ap.parse_args()
    if a.check:
        check()
    else:
        check()
        load()

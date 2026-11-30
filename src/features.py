"""
features.py - customer features: RFM, AOV, Discount Dependency Score (DDS),
CLV and margin-adjusted CLV.

    python src/features.py               # read orders from SQL Server, write customer_features
    python src/features.py --from-csv    # compute from data/synthetic CSVs only (no database)

ASSUMPTIONS (state them in the paper and on the dashboard):
  * Gross margin % per category is assumed (GROSS_MARGIN below), not real.
  * Expected customer lifespan = LIFESPAN_YEARS (assumed).
  * DDS = share of a customer's orders that had a discount OR fell on a sale day.
  * DDS type needs at least MIN_ORDERS orders; with fewer the type is 'insufficient_history'.
"""
import argparse

import numpy as np
import pandas as pd

from config import SYNTH_DIR

# ---- assumptions -----------------------------------------------------------
GROSS_MARGIN = {"Fashion": 0.45, "Electronics": 0.12, "Home": 0.30, "Beauty": 0.40, "Grocery": 0.10}
LIFESPAN_YEARS = 2.0
MIN_ORDERS = 3
DDS_LOW = 0.30    # below this  -> full_price_loyal
DDS_HIGH = 0.70   # above this  -> sale_only


def dds_type(dds, n_orders):
    if n_orders < MIN_ORDERS:
        return "insufficient_history"
    if dds < DDS_LOW:
        return "full_price_loyal"
    if dds > DDS_HIGH:
        return "sale_only"
    return "mixed"


def compute_features(orders: pd.DataFrame, sale_cal: pd.DataFrame) -> pd.DataFrame:
    o = orders.copy()
    o["order_date"] = pd.to_datetime(o["order_date"])
    as_of = o["order_date"].max() + pd.Timedelta(days=1)

    # sale-day flag
    sale_days = set()
    for r in sale_cal.itertuples():
        sale_days.update(pd.date_range(r.start_date, r.end_date))
    o["is_sale_day"] = o["order_date"].isin(sale_days)
    o["has_discount"] = o["discount_amount"] > 0
    o["dds_hit"] = o["has_discount"] | o["is_sale_day"]

    # margin: list price = paid + discount; net margin = list * margin% - discount
    o["list_value"] = o["order_value"] + o["discount_amount"]
    o["net_margin"] = o["list_value"] * o["category"].map(GROSS_MARGIN).fillna(0.25) - o["discount_amount"]

    g = o.groupby("customer_id")
    f = pd.DataFrame({
        "frequency": g.size(),
        "monetary": g["order_value"].sum(),
        "first_order": g["order_date"].min(),
        "last_order": g["order_date"].max(),
        "discount_share": g["dds_hit"].mean(),
        "aov_margin": g["net_margin"].mean(),
    })
    f["aov"] = f["monetary"] / f["frequency"]
    f["recency_days"] = (as_of - f["last_order"]).dt.days
    tenure_years = ((as_of - f["first_order"]).dt.days / 365.25).clip(lower=1.0)
    f["orders_per_year"] = f["frequency"] / tenure_years
    f["clv_estimate"] = f["aov"] * f["orders_per_year"] * LIFESPAN_YEARS
    f["clv_margin_adj"] = f["aov_margin"] * f["orders_per_year"] * LIFESPAN_YEARS
    f["dds_type"] = [dds_type(d, n) for d, n in zip(f["discount_share"], f["frequency"])]
    return f.reset_index()


def load_sql():
    from sqlalchemy import text
    from db import get_engine
    eng = get_engine()
    with eng.connect() as conn:
        n = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar()
        print(f"orders in database: {n:,}")
        if n == 0:
            raise SystemExit("orders table is empty. Run:  python src\\etl.py")
        orders = pd.read_sql(text("SELECT customer_id, platform_id, order_date, category, order_value, discount_amount FROM orders"), conn)
        sale_cal = pd.read_sql(text("SELECT start_date, end_date FROM sale_calendar"), conn)
    return eng, orders, sale_cal


def load_csv():
    orders = pd.read_csv(SYNTH_DIR / "orders.csv")
    sale_cal = pd.read_csv(SYNTH_DIR / "sale_calendar.csv", parse_dates=["start_date", "end_date"])
    return orders, sale_cal


def validate_against_truth(f):
    """Compare DDS types with the hidden ground truth (only possible on simulated data)."""
    p = SYNTH_DIR / "customers_truth.csv"
    if not p.exists():
        return
    t = pd.read_csv(p)
    m = f.merge(t, on="customer_id")
    m = m[m["dds_type"] != "insufficient_history"]
    print("\nDDS type vs hidden true type (rows = true, cols = predicted), customers with >= "
          f"{MIN_ORDERS} orders:")
    print(pd.crosstab(m["true_type"], m["dds_type"]))
    acc = (m["true_type"] == m["dds_type"]).mean()
    print(f"agreement: {acc:.1%}  (n={len(m):,})")


def write_sql(eng, f):
    from sqlalchemy import text
    cols = ["customer_id", "recency_days", "frequency", "monetary", "aov",
            "discount_share", "dds_type", "clv_estimate", "clv_margin_adj"]
    out = f[cols].copy()
    for c in ["monetary", "aov", "clv_estimate", "clv_margin_adj"]:
        out[c] = out[c].round(2)
    out["discount_share"] = out["discount_share"].round(4)
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM customer_features"))
        out.to_sql("customer_features", conn, if_exists="append", index=False, chunksize=2000)
        n = conn.execute(text("SELECT COUNT(*) FROM customer_features")).scalar()
    print(f"customer_features written: {n:,} rows")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    a = ap.parse_args()

    if a.from_csv:
        orders, sale_cal = load_csv()
        eng = None
    else:
        eng, orders, sale_cal = load_sql()

    feats = compute_features(orders, sale_cal)
    print(f"customers: {len(feats):,}")
    print(feats["dds_type"].value_counts().to_string())
    print("\nmedians:  AOV =", round(feats["aov"].median()),
          " orders =", int(feats["frequency"].median()),
          " CLV =", round(feats["clv_estimate"].median()),
          " margin-adj CLV =", round(feats["clv_margin_adj"].median()))
    print("customers with NEGATIVE margin-adjusted CLV:",
          f"{(feats['clv_margin_adj'] < 0).mean():.1%}")
    validate_against_truth(feats)
    if eng is not None:
        write_sql(eng, feats)
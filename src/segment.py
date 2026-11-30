"""
segment.py - business segments from features + churn probability (rule-based, transparent).

Segments (checked in this order; the last rule that applies wins, so Lapsed overrides all):
    Lapsed            no order for more than LAPSED_DAYS (not active any more)
    At-Risk           churn_prob >= RISK_THR   (active repeat customers only)
    Discount-Driven   DDS type 'sale_only'
    Loyal High-Value  DDS type 'full_price_loyal' OR top-quartile margin-adjusted CLV
    New / Growing     fewer than MIN_ORDERS orders (insufficient history)
    Regular           everyone else

    python src/segment.py               # read customer_features, write segment column
    python src/segment.py --from-csv    # compute only, nothing written
"""
import argparse

import numpy as np
import pandas as pd

from config import SYNTH_DIR
from features import MIN_ORDERS, compute_features, load_csv

RISK_THR = 0.70
LAPSED_DAYS = 365


def assign_segments(f: pd.DataFrame) -> pd.Series:
    clv_q75 = f["clv_margin_adj"].quantile(0.75)
    seg = pd.Series("Regular", index=f.index)
    seg[f["frequency"] < MIN_ORDERS] = "New / Growing"
    seg[(f["dds_type"] == "full_price_loyal") | (f["clv_margin_adj"] >= clv_q75)] = "Loyal High-Value"
    seg[f["dds_type"] == "sale_only"] = "Discount-Driven"
    risk = f["churn_prob"].fillna(0) >= RISK_THR
    seg[risk] = "At-Risk"
    seg[f["recency_days"] > LAPSED_DAYS] = "Lapsed"      # long inactive: never "new", "loyal" or "at risk"
    return seg


def summary(f):
    g = f.groupby("segment")
    s = pd.DataFrame({
        "customers": g.size(),
        "share_%": (g.size() / len(f) * 100).round(1),
        "avg_AOV": g["aov"].mean().round(0),
        "avg_orders": g["frequency"].mean().round(1),
        "avg_DDS": g["discount_share"].mean().round(2),
        "avg_margin_CLV": g["clv_margin_adj"].mean().round(0),
        "revenue_share_%": (g["monetary"].sum() / f["monetary"].sum() * 100).round(1),
    })
    print(s.sort_values("customers", ascending=False).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    a = ap.parse_args()
    if a.from_csv:
        orders, sale_cal = load_csv()
        f = compute_features(orders, sale_cal)
        f["churn_prob"] = np.nan
        eng = None
    else:
        from sqlalchemy import text
        from db import get_engine
        eng = get_engine()
        with eng.connect() as conn:
            f = pd.read_sql(text("SELECT * FROM customer_features"), conn)
        if f.empty:
            raise SystemExit("customer_features is empty. Run features.py first.")
    f["segment"] = assign_segments(f)
    summary(f)
    if eng is not None:
        from sqlalchemy import text
        rows = [{"s": s, "c": int(c)} for c, s in zip(f["customer_id"], f["segment"])]
        with eng.begin() as conn:
            conn.execute(text("UPDATE customer_features SET segment = :s WHERE customer_id = :c"), rows)
        print(f"\nsegment written for {len(rows):,} customers")

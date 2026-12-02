"""
analytics.py - every number on the website, the PDF and the Excel files comes from here.

DATA_SOURCE=sql  (default)  reads SQL Server (tables made by etl.py / features.py / churn_model.py / segment.py)
DATA_SOURCE=csv             computes everything from data/synthetic CSVs (no database; for quick tests)
"""
import functools
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

DATA_SOURCE = os.getenv("DATA_SOURCE", "sql").lower()
SEGMENT_ORDER = ["Loyal High-Value", "Regular", "Discount-Driven", "New / Growing", "At-Risk", "Lapsed"]
TTL_SECONDS = int(os.getenv("DATA_TTL_SECONDS", "600"))   # Azure free SQL: set 86400 so the database can sleep
_cache = {"t": 0.0, "data": None}
_lock = threading.Lock()
_refreshing = {"busy": False}
_memo = {}


def _memoize(fn):
    """Compute each table once per data load (the numbers only change when the data is reloaded)."""
    @functools.wraps(fn)
    def wrapper(d, *a):
        key = (fn.__name__, id(d), a)
        if key not in _memo:
            _memo[key] = fn(d, *a)
        return _memo[key].copy() if hasattr(_memo[key], "copy") else _memo[key]
    return wrapper


def jr(df):
    """DataFrame -> list of plain dicts (JSON safe)."""
    return json.loads(df.to_json(orient="records"))


def load_base(force=False):
    """Fast path: return the cached data at once. When it is older than TTL_SECONDS it is refreshed in the
    background, so no visitor ever waits for the database. Only the very first load (or force) blocks."""
    data = _cache["data"]
    if data is not None and not force:
        if time.time() - _cache["t"] > TTL_SECONDS and not _refreshing["busy"]:
            _refreshing["busy"] = True
            threading.Thread(target=_refresh, daemon=True).start()
        return data
    with _lock:                                   # first load: everybody waits for ONE load
        if force or _cache["data"] is None:
            _swap(_load())
        return _cache["data"]


def _swap(data):
    _cache.update(t=time.time(), data=data)
    _memo.clear()


def _refresh():
    try:
        _swap(_load())
    except Exception as e:                        # keep serving the old data, try again later
        print(f"[data] background refresh failed: {type(e).__name__}: {e}")
        _cache["t"] = time.time()
    finally:
        _refreshing["busy"] = False


def _load():
    if DATA_SOURCE == "csv":
        from config import SYNTH_DIR
        from features import compute_features, load_csv
        from segment import assign_segments
        orders, sale_cal = load_csv()
        feats = compute_features(orders, sale_cal)
        elig = (feats["frequency"] >= 2) & (feats["recency_days"] <= 365)
        p0 = (1 - np.exp(-feats["orders_per_year"] * 90 / 365.25)).clip(0.02, 0.98)
        feats["churn_prob"] = np.where(elig, 1 - p0, np.nan)   # rough proxy in CSV test mode
        feats["segment"] = assign_segments(feats)
        platforms = pd.read_csv(SYNTH_DIR / "platforms.csv")
    else:
        from sqlalchemy import text
        from db import get_engine
        with get_engine().connect() as conn:
            # cast DECIMAL to FLOAT inside the database: Python Decimal objects for 470k rows need hundreds of MB
            feats = pd.read_sql(text(
                "SELECT customer_id, recency_days, frequency, CAST(monetary AS FLOAT) AS monetary, "
                "CAST(aov AS FLOAT) AS aov, CAST(discount_share AS FLOAT) AS discount_share, dds_type, "
                "CAST(clv_estimate AS FLOAT) AS clv_estimate, CAST(clv_margin_adj AS FLOAT) AS clv_margin_adj, "
                "CAST(churn_prob AS FLOAT) AS churn_prob, segment, updated_at FROM customer_features"), conn)
            orders = pd.read_sql(text("SELECT order_id, customer_id, platform_id, order_date, category, "
                                      "CAST(order_value AS FLOAT) AS order_value, "
                                      "CAST(discount_amount AS FLOAT) AS discount_amount FROM orders"), conn)
            orders["category"] = orders["category"].astype("category")
            platforms = pd.read_sql(text("SELECT platform_id, platform_name FROM platforms"), conn)
        if feats["segment"].isna().all():
            raise RuntimeError("customer_features has no segments. Run segment.py first.")
    orders["order_date"] = pd.to_datetime(orders["order_date"])
    for c in ("order_value", "discount_amount"):          # SQL DECIMAL arrives as slow Python objects
        orders[c] = orders[c].astype(float)
    return {"feats": feats, "orders": orders, "platforms": platforms}


@_memoize
def kpis(d):
    o, f = d["orders"], d["feats"]
    n_by_c = o.groupby("customer_id").size()
    active = int(f["churn_prob"].notna().sum())
    at_risk = int((f["segment"] == "At-Risk").sum())
    return {
        "as_of": o["order_date"].max().date().isoformat(),
        "customers": int(len(f)),
        "orders": int(len(o)),
        "revenue": float(o["order_value"].sum()),
        "aov": float(o["order_value"].mean()),
        "repeat_rate_pct": float((n_by_c >= 2).mean() * 100),
        "discount_order_pct": float((o["discount_amount"] > 0).mean() * 100),
        "discount_total": float(o["discount_amount"].sum()),
        "negative_clv_pct": float((f["clv_margin_adj"] < 0).mean() * 100),
        "active_repeat": active,
        "at_risk": at_risk,
        "at_risk_pct": float(at_risk / active * 100) if active else 0.0,
    }


@_memoize
def segment_summary(d):
    f = d["feats"]
    g = f.groupby("segment")
    s = pd.DataFrame({
        "customers": g.size(),
        "customer_share_pct": g.size() / len(f) * 100,
        "revenue_share_pct": g["monetary"].sum() / f["monetary"].sum() * 100,
        "avg_aov": g["aov"].mean(),
        "avg_orders": g["frequency"].mean(),
        "avg_dds": g["discount_share"].mean(),
        "avg_margin_clv": g["clv_margin_adj"].mean(),
    })
    s = s.reindex([x for x in SEGMENT_ORDER if x in s.index]).reset_index()
    return s.round(2)


@_memoize
def dds_mix(d):
    f = d["feats"]
    order = ["full_price_loyal", "mixed", "sale_only", "insufficient_history"]
    c = f["dds_type"].value_counts().reindex(order).fillna(0).astype(int)
    return pd.DataFrame({"dds_type": c.index, "customers": c.values})


@_memoize
def platform_table(d):
    o, p = d["orders"], d["platforms"]
    cp = o.groupby(["platform_id", "customer_id"]).agg(n=("order_id", "size"), rev=("order_value", "sum")).reset_index()
    g = cp.groupby("platform_id")
    t = pd.DataFrame({
        "customers": g.size(),
        "orders": g["n"].sum(),
        "revenue": g["rev"].sum(),
        "repeat_rate_pct": g["n"].apply(lambda x: (x >= 2).mean() * 100),
    })
    t["aov"] = t["revenue"] / t["orders"]
    t["discount_order_pct"] = o.assign(x=o["discount_amount"] > 0).groupby("platform_id")["x"].mean() * 100
    t = t.join(p.set_index("platform_id")["platform_name"]).reset_index(drop=True)
    cols = ["platform_name", "customers", "orders", "revenue", "aov", "repeat_rate_pct", "discount_order_pct"]
    return t[cols].round(2)


@_memoize
def cross_platform_pct(d):
    n_pl = d["orders"].groupby("customer_id")["platform_id"].nunique()
    return float((n_pl >= 2).mean() * 100)


@_memoize
def monthly_revenue(d, months=36):
    o = d["orders"]
    last = o["order_date"].max()
    if last != last + pd.offsets.MonthEnd(0):          # last month is incomplete -> leave it out
        o = o[o["order_date"] < last.to_period("M").to_timestamp()]
    m = (o.assign(month=o["order_date"].dt.to_period("M").dt.to_timestamp())
          .groupby("month").agg(orders=("order_id", "size"), revenue=("order_value", "sum"),
                                discount=("discount_amount", "sum")).reset_index().tail(months))
    m["month"] = m["month"].dt.strftime("%Y-%m")
    return m.round(0)


@_memoize
def at_risk_list(d, n=100):
    f = d["feats"]
    a = f[f["segment"] == "At-Risk"].copy()
    a["priority"] = a["churn_prob"] * a["clv_estimate"]
    a = a.sort_values("priority", ascending=False).head(n)
    cols = ["customer_id", "churn_prob", "clv_estimate", "clv_margin_adj", "aov", "frequency",
            "recency_days", "discount_share", "dds_type"]
    return a[cols].round(2)


def policy_table():
    p = ROOT / "reports" / "output" / "policy_results.csv"
    if not p.exists():
        return None
    t = pd.read_csv(p)
    t = t[t["lambda_true"] == 0.5].drop(columns="lambda_true")
    return t


SEGMENT_ACTIONS = {
    "Loyal High-Value": "Protect with non-discount perks (early access, free delivery). Do not spend discount budget here.",
    "Regular": "Keep engaged with normal communication. Offer discounts only when the margin stays positive.",
    "Discount-Driven": "Avoid blanket discounts. Use targeted offers only where expected margin is positive.",
    "New / Growing": "Nudge the second purchase early (reminder, bundle) before they drift away.",
    "At-Risk": "Win-back offer only for high-value customers (see priority list); skip low-value ones.",
    "Lapsed": "No order for over a year. Keep discount budget away; try a low-cost reactivation message and measure the response.",
}

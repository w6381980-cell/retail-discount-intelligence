"""
live_feed.py - SIMULATED live order feed.

There is no public API that gives real customer-level orders, so this script produces the
orders that WOULD have arrived since the last order in the database (one day or many days),
using the same behaviour model as generate_data.py. Run it every day and the dashboard keeps
moving forward to today - the data is still simulated, say so on the dashboard and in the paper.

What it does for every missing day:
  * existing ACTIVE customers (last order within 365 days) may order again; their personal order
    rate comes from their own history blended with their type's base rate; sale days raise the rate
  * new customers sign up (a few per day) and place a first order
  * platform, category, price and discount follow the same rules as generate_data.py
  * the sale calendar is extended to cover the new days

    python src/live_feed.py                 # SQL Server: append orders/customers up to today
    python src/live_feed.py --to 2026-12-31 # up to a given date
    python src/live_feed.py --from-csv      # no database: appends to data/synthetic/*.csv
After it, run features.py, churn_model.py, segment.py (daily_job.py does all of this).
"""
import argparse

import numpy as np
import pandas as pd

from config import SYNTH_DIR
from generate_data import (CATEGORY_MULT, CITIES, PLATFORMS, START, TYPES, build_sale_calendar)

MAX_DAYS = 400
ACTIVE_DAYS = 365
NEW_CUSTOMERS_PER_DAY = 3.0          # per 15,000 existing customers
SALE_MULT = {"sale_only": 4.0, "mixed": 2.0, "full_price_loyal": 0.8}   # order-rate boost on sale days
TYPE_NAMES = list(TYPES)

PLAT_IDS = np.array([p[0] for p in PLATFORMS])
PLAT_LAUNCH = np.array([np.datetime64(p[2], "D") for p in PLATFORMS])
PLAT_AOV = np.array([p[3] for p in PLATFORMS], dtype=float)
PLAT_CATS = {p[0]: p[4] for p in PLATFORMS}


def infer_types(orders, sale_cal, truth):
    """True type if known, otherwise guess from the customer's own discount share."""
    from features import compute_features
    f = compute_features(orders, sale_cal).set_index("customer_id")
    t = pd.Series("mixed", index=f.index)
    t[f["dds_type"] == "sale_only"] = "sale_only"
    t[f["dds_type"] == "full_price_loyal"] = "full_price_loyal"
    if truth is not None:
        known = truth.set_index("customer_id")["true_type"]
        t.loc[known.index.intersection(t.index)] = known.loc[known.index.intersection(t.index)]
    return f, t


def make_order(rng, cust_id, ctype, day, in_sale, plat_weights):
    tp = TYPES[ctype]
    launched = (PLAT_LAUNCH <= np.datetime64(day, "D")).astype(float)
    w = plat_weights * launched
    w = launched / launched.sum() if w.sum() == 0 else w / w.sum()
    pidx = rng.choice(len(PLATFORMS), p=w)
    cats = PLAT_CATS[int(PLAT_IDS[pidx])]
    cat = rng.choice(list(cats), p=np.array(list(cats.values())) / sum(cats.values()))
    list_val = float(np.clip(rng.lognormal(np.log(PLAT_AOV[pidx] * CATEGORY_MULT[cat] / 1.3), 0.55), 80, 60000))
    p_disc = tp["d_sale"] if in_sale else tp["d_off"]
    pct = (rng.uniform(0.15, 0.60) if in_sale else rng.uniform(0.05, 0.25)) if rng.random() < p_disc else 0.0
    disc = round(list_val * pct, 2)
    return dict(customer_id=int(cust_id), platform_id=int(PLAT_IDS[pidx]), order_date=pd.Timestamp(day),
                category=cat, order_value=round(list_val - disc, 2), discount_amount=disc)


def simulate(orders, customers, truth, sale_cal, start, end, rng):
    """Returns (new_orders, new_customers, new_truth) for the days start..end inclusive."""
    o = orders.copy()
    o["order_date"] = pd.to_datetime(o["order_date"])
    feats, ctype = infer_types(o, sale_cal, truth)

    # personal order rate (orders / year) and platform preference from history
    first, last = feats["first_order"], feats["last_order"]
    span_years = ((last - first).dt.days / 365.25).clip(lower=1.0)
    obs_rate = (feats["frequency"] - 1).clip(lower=0) / span_years
    base_rate = ctype.map(lambda t: TYPES[t]["rate"] * (1 - TYPES[t]["p_one"]))
    rate = (0.5 * obs_rate + 0.5 * base_rate).clip(lower=0.05)
    plat_pref = (o.groupby(["customer_id", "platform_id"]).size().unstack(fill_value=0)
                 .reindex(columns=PLAT_IDS, fill_value=0))
    plat_pref = (plat_pref.div(plat_pref.sum(axis=1), axis=0) * 0.7 + 0.3 / len(PLAT_IDS))

    sale_days = set()
    for r in sale_cal.itertuples():
        sale_days.update(pd.date_range(r.start_date, r.end_date))

    ids = feats.index.to_numpy()
    last_dt = last.copy()
    types_arr = ctype.reindex(feats.index).to_numpy()
    rate_arr = rate.reindex(feats.index).to_numpy()
    pref_arr = plat_pref.reindex(feats.index).fillna(1 / len(PLAT_IDS)).to_numpy()
    last_arr = last_dt.to_numpy().astype("datetime64[D]")

    new_orders, new_custs, new_truth = [], [], []
    next_cust = int(customers["customer_id"].max()) + 1
    n_base = len(customers)
    type_probs = [TYPES[t]["share"] for t in TYPE_NAMES]

    for day in pd.date_range(start, end):
        d64 = np.datetime64(day, "D")
        in_sale = day in sale_days
        active = (d64 - last_arr).astype(int) <= ACTIVE_DAYS
        mult = np.array([SALE_MULT[t] if in_sale else 1.0 for t in types_arr])
        p = np.where(active, rate_arr / 365.25 * mult, 0.0)
        for i in np.flatnonzero(rng.random(len(ids)) < p):
            new_orders.append(make_order(rng, ids[i], types_arr[i], day, in_sale, pref_arr[i]))
            last_arr[i] = d64
        # brand-new customers
        for _ in range(rng.poisson(NEW_CUSTOMERS_PER_DAY * n_base / 15000)):
            t = rng.choice(TYPE_NAMES, p=type_probs)
            new_custs.append({"customer_id": next_cust, "city": rng.choice(CITIES), "signup_date": day})
            new_truth.append({"customer_id": next_cust, "true_type": t})
            new_orders.append(make_order(rng, next_cust, t, day, in_sale, rng.dirichlet(np.ones(len(PLAT_IDS)) * 0.8)))
            ids = np.append(ids, next_cust)
            types_arr = np.append(types_arr, t)
            rate_arr = np.append(rate_arr, TYPES[t]["rate"] * (1 - TYPES[t]["p_one"]))
            pref_arr = np.vstack([pref_arr, np.full(len(PLAT_IDS), 1 / len(PLAT_IDS))])
            last_arr = np.append(last_arr, d64)
            next_cust += 1

    no = pd.DataFrame(new_orders, columns=["customer_id", "platform_id", "order_date", "category",
                                           "order_value", "discount_amount"])
    return no, pd.DataFrame(new_custs, columns=["customer_id", "city", "signup_date"]), \
        pd.DataFrame(new_truth, columns=["customer_id", "true_type"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    ap.add_argument("--to", default=str(pd.Timestamp.today().date()), help="last day to create (default today)")
    ap.add_argument("--seed", type=int, default=None, help="fixed seed for repeatable runs")
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    end = pd.Timestamp(a.to)

    if a.from_csv:
        orders = pd.read_csv(SYNTH_DIR / "orders.csv")
        customers = pd.read_csv(SYNTH_DIR / "customers.csv")
        sale_cal = pd.read_csv(SYNTH_DIR / "sale_calendar.csv", parse_dates=["start_date", "end_date"])
        eng = None
    else:
        from sqlalchemy import text
        from db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            orders = pd.read_sql(text("SELECT order_id, customer_id, platform_id, order_date, category, "
                                      "order_value, discount_amount FROM orders"), c)
            customers = pd.read_sql(text("SELECT customer_id, city, signup_date FROM customers"), c)
            sale_cal = pd.read_sql(text("SELECT start_date, end_date, sale_name FROM sale_calendar"), c)
        sale_cal["start_date"] = pd.to_datetime(sale_cal["start_date"])
        sale_cal["end_date"] = pd.to_datetime(sale_cal["end_date"])
    if orders.empty:
        raise SystemExit("No orders yet. Run generate_data.py and etl.py first.")

    orders["order_date"] = pd.to_datetime(orders["order_date"])
    orders[["order_value", "discount_amount"]] = orders[["order_value", "discount_amount"]].astype(float)
    start = orders["order_date"].max() + pd.Timedelta(days=1)
    if end < start:
        print(f"Already up to date (last order {orders['order_date'].max().date()}). Nothing to add.")
        return
    if (end - start).days + 1 > MAX_DAYS:
        raise SystemExit(f"Gap is {(end - start).days + 1} days (max {MAX_DAYS}). Use --to to go in smaller steps.")

    # extend the sale calendar so new days get correct sale flags
    full_cal = build_sale_calendar(START, end)
    have = set(pd.to_datetime(sale_cal["start_date"]).dt.date)
    add_cal = full_cal[~full_cal["start_date"].dt.date.isin(have)]
    cal_all = pd.concat([sale_cal[["start_date", "end_date"]], add_cal[["start_date", "end_date"]]], ignore_index=True)

    truth_path = SYNTH_DIR / "customers_truth.csv"
    truth = pd.read_csv(truth_path) if truth_path.exists() else None
    no, nc, nt = simulate(orders, customers, truth, cal_all, start, end, rng)

    max_id = int(orders["order_id"].max()) if "order_id" in orders else 0
    no.insert(0, "order_id", np.arange(max_id + 1, max_id + 1 + len(no)))
    no = no.sort_values(["order_date", "order_id"]).reset_index(drop=True)
    print(f"days {start.date()} -> {end.date()}: {len(no):,} new orders, {len(nc):,} new customers, "
          f"{len(add_cal)} new sale windows")
    if len(no):
        print(f"   revenue added: Rs. {no['order_value'].sum():,.0f} | discounted orders: "
              f"{(no['discount_amount'] > 0).mean():.0%}")

    if eng is None:
        pd.concat([orders, no]).to_csv(SYNTH_DIR / "orders.csv", index=False)
        pd.concat([customers, nc]).to_csv(SYNTH_DIR / "customers.csv", index=False)
        pd.concat([sale_cal, add_cal]).to_csv(SYNTH_DIR / "sale_calendar.csv", index=False)
    else:
        with eng.begin() as conn:
            if len(nc):
                nc.to_sql("customers", conn, if_exists="append", index=False, chunksize=2000)
            if len(add_cal):
                add_cal[["start_date", "end_date", "sale_name"]].to_sql("sale_calendar", conn, if_exists="append",
                                                                        index=False)
            no.to_sql("orders", conn, if_exists="append", index=False, chunksize=2000)
    if truth is not None and len(nt):
        pd.concat([truth, nt]).to_csv(truth_path, index=False)
    print("saved. Next: python src\\daily_job.py  (or features.py, churn_model.py, segment.py)")


if __name__ == "__main__":
    main()
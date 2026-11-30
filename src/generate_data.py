"""
generate_data.py
Synthetic multi-platform Indian e-commerce orders, 2012-01-01 -> today.

Writes CSVs to data/synthetic/:
    platforms.csv, customers.csv, orders.csv, sale_calendar.csv,
    customers_truth.csv   (hidden ground-truth discount type, used only to
                           validate the Discount Dependency Score in the paper)

IMPORTANT: this data is SIMULATED. Platform launch dates and sale windows are
approximate assumptions, not official figures. Replace sale_calendar.csv with a
real calendar if you have one. Say "simulated" on the dashboard and in the paper.

Run:
    python src/generate_data.py
    python src/generate_data.py --customers 15000 --seed 42 --end 2026-11-16
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------
# Assumptions (edit freely, and document any change in the paper)
# ----------------------------------------------------------------------------
START = pd.Timestamp("2012-01-01")

# platform_id, name, approx launch date, mean list value (INR), category weights
PLATFORMS = [
    (1, "Flipkart", "2012-01-01", 1500, {"Fashion": .3, "Electronics": .3, "Home": .2, "Beauty": .1, "Grocery": .1}),
    (2, "Amazon",   "2013-06-01", 1700, {"Fashion": .2, "Electronics": .35, "Home": .2, "Beauty": .1, "Grocery": .15}),
    (3, "Myntra",   "2012-01-01", 1900, {"Fashion": .8, "Beauty": .2}),
    (4, "Meesho",   "2016-01-01", 600,  {"Fashion": .5, "Home": .3, "Beauty": .2}),
    (5, "JioMart",  "2020-05-01", 900,  {"Grocery": .6, "Home": .25, "Electronics": .15}),
]
CATEGORY_MULT = {"Fashion": 1.0, "Electronics": 2.2, "Home": 1.1, "Beauty": 0.6, "Grocery": 0.5}

CITIES = ["Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Chennai", "Kolkata",
          "Pune", "Ahmedabad", "Jaipur", "Lucknow", "Patna", "Indore"]

# Approximate yearly sale windows (month, start_day, end_day, name)
SALE_WINDOWS = [
    (1, 19, 26, "Republic Day Sale"),
    (6, 20, 25, "Mid-year Sale"),
    (10, 1, 15, "Festive Sale"),
    (11, 8, 14, "Diwali Sale"),
    (12, 26, 31, "Year-end Sale"),
]

# Latent customer types: share, P(one-time buyer), repeat order rate/yr, mean lifetime days,
# P(order lands in sale window), P(discount | sale-day order), P(discount | non-sale order)
TYPES = {
    "sale_only":         dict(share=0.30, p_one=0.55, rate=1.0, life=600,  p_sale=0.85, d_sale=0.95, d_off=0.30),
    "mixed":             dict(share=0.40, p_one=0.35, rate=1.8, life=900,  p_sale=0.40, d_sale=0.70, d_off=0.15),
    "full_price_loyal":  dict(share=0.30, p_one=0.15, rate=3.0, life=1400, p_sale=0.10, d_sale=0.35, d_off=0.05),
}


def build_sale_calendar(start, end):
    rows = []
    for year in range(start.year, end.year + 1):
        for month, d1, d2, name in SALE_WINDOWS:
            s = pd.Timestamp(year=year, month=month, day=d1)
            e = pd.Timestamp(year=year, month=month, day=d2)
            if e < start or s > end:
                continue
            rows.append((s, e, name))
    return pd.DataFrame(rows, columns=["start_date", "end_date", "sale_name"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=15000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--end", type=str, default=str(pd.Timestamp.today().date()))
    ap.add_argument("--out", type=str, default=None)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    end = pd.Timestamp(args.end)
    root = Path(__file__).resolve().parent.parent
    out = Path(args.out) if args.out else root / "data" / "synthetic"
    out.mkdir(parents=True, exist_ok=True)

    total_days = (end - START).days
    sale_cal = build_sale_calendar(START, end)

    # every calendar day that falls inside a sale window
    sale_days = pd.DatetimeIndex(
        np.concatenate([pd.date_range(r.start_date, r.end_date).values for r in sale_cal.itertuples()])
    ).sort_values()
    sale_day_ns = sale_days.values.astype("datetime64[D]").astype(np.int64)  # days since epoch
    start_ord = np.datetime64(START, "D").astype(np.int64)
    end_ord = np.datetime64(end, "D").astype(np.int64)

    plat_ids = np.array([p[0] for p in PLATFORMS])
    plat_launch = np.array([np.datetime64(p[2], "D").astype(np.int64) for p in PLATFORMS])
    plat_aov = np.array([p[3] for p in PLATFORMS], dtype=float)
    plat_cats = {p[0]: p[4] for p in PLATFORMS}

    # ---- customers -----------------------------------------------------------
    n = args.customers
    type_names = list(TYPES)
    type_probs = [TYPES[t]["share"] for t in type_names]
    ctype = rng.choice(type_names, size=n, p=type_probs)
    # more signups in recent years (beta skew)
    signup_off = (rng.beta(2.2, 1.3, size=n) * (total_days - 30)).astype(int)
    signup_ord = start_ord + signup_off
    city = rng.choice(CITIES, size=n)
    # personal order-rate and lifetime noise
    rate_mult = rng.gamma(shape=4.0, scale=0.25, size=n)          # mean 1.0
    life_days = np.array([rng.exponential(TYPES[t]["life"]) for t in ctype]).clip(30, None)
    active_end_ord = np.minimum(end_ord, signup_ord + life_days.astype(int))
    pref = rng.dirichlet(np.ones(len(PLATFORMS)) * 0.8, size=n)    # platform preference

    # ---- orders --------------------------------------------------------------
    order_rows = []
    order_id = 1
    for i in range(n):
        t = TYPES[ctype[i]]
        s, e = signup_ord[i], active_end_ord[i]
        years = max((e - s) / 365.25, 0.05)
        if rng.random() < t["p_one"]:
            k = 1                                                    # one-time buyer
        else:
            k = 2 + rng.poisson(t["rate"] * rate_mult[i] * years)    # at least one repeat
        # candidate sale days inside this customer's active window
        lo, hi = np.searchsorted(sale_day_ns, [s, e + 1])
        cand_sale = sale_day_ns[lo:hi]
        for j in range(k):
            if j == 0:
                d = s
            elif len(cand_sale) and rng.random() < t["p_sale"]:
                d = int(rng.choice(cand_sale))
            else:
                d = int(rng.integers(s, e + 1))
            in_sale = bool(len(cand_sale)) and bool(np.isin(d, cand_sale))
            # platform: preference x already launched
            mask = (plat_launch <= d).astype(float)
            w = pref[i] * mask
            if w.sum() == 0:
                w = mask / mask.sum()
            else:
                w = w / w.sum()
            pidx = rng.choice(len(PLATFORMS), p=w)
            cats = plat_cats[int(plat_ids[pidx])]
            cat = rng.choice(list(cats), p=np.array(list(cats.values())) / sum(cats.values()))
            list_val = rng.lognormal(mean=np.log(plat_aov[pidx] * CATEGORY_MULT[cat] / 1.3), sigma=0.55)
            list_val = float(np.clip(list_val, 80, 60000))
            p_disc = t["d_sale"] if in_sale else t["d_off"]
            if rng.random() < p_disc:
                pct = rng.uniform(0.15, 0.60) if in_sale else rng.uniform(0.05, 0.25)
            else:
                pct = 0.0
            disc = round(list_val * pct, 2)
            order_rows.append((order_id, i + 1, int(plat_ids[pidx]), d, cat,
                               round(list_val - disc, 2), disc))
            order_id += 1

    orders = pd.DataFrame(order_rows, columns=["order_id", "customer_id", "platform_id",
                                               "order_day", "category", "order_value", "discount_amount"])
    orders["order_date"] = pd.to_datetime(orders["order_day"].astype("int64"), unit="D")
    orders = orders.drop(columns="order_day").sort_values(["order_date", "order_id"]).reset_index(drop=True)
    orders = orders[["order_id", "customer_id", "platform_id", "order_date",
                     "category", "order_value", "discount_amount"]]

    customers = pd.DataFrame({
        "customer_id": np.arange(1, n + 1),
        "city": city,
        "signup_date": pd.to_datetime(signup_ord.astype("int64"), unit="D"),
    })
    truth = pd.DataFrame({"customer_id": np.arange(1, n + 1), "true_type": ctype})
    platforms = pd.DataFrame([(p[0], p[1], p[2]) for p in PLATFORMS],
                             columns=["platform_id", "platform_name", "approx_launch_date"])

    platforms.to_csv(out / "platforms.csv", index=False)
    customers.to_csv(out / "customers.csv", index=False)
    orders.to_csv(out / "orders.csv", index=False)
    sale_cal.to_csv(out / "sale_calendar.csv", index=False)
    truth.to_csv(out / "customers_truth.csv", index=False)

    print(f"Written to: {out}")
    print(f"customers={len(customers):,}  orders={len(orders):,}  "
          f"range={orders.order_date.min().date()} -> {orders.order_date.max().date()}")
    print("orders per platform:")
    print(orders.groupby("platform_id").size().rename(index=dict(zip(platforms.platform_id, platforms.platform_name))).to_string())


if __name__ == "__main__":
    main()# synthetic multi-platform orders 2012 -> today (platform start dates, sale calendar, seasonality)

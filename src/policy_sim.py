"""
policy_sim.py - compare discount targeting policies for the next 90 days.

Question: for the same number of customers receiving an offer, does targeting by
Discount Dependency Score (DDS) earn more incremental margin per rupee of discount
than blanket, value-based (CLV) or churn-risk targeting?

IMPORTANT - READ BEFORE USING THE NUMBERS
  This is a SIMULATION built on an ASSUMED response model, not a causal measurement.
  Assumed: a discount of D raises a customer's purchase probability by
      p1 = p0 + (1 - p0) * RHO * g_i
  where g_i = LAMBDA * dds_i + (1 - LAMBDA) * mean_dds  is the customer's discount responsiveness.
  LAMBDA is how strongly responsiveness follows the customer's observed DDS:
      LAMBDA = 0  -> everyone responds equally (DDS carries no information)
      LAMBDA = 1  -> responsiveness equals DDS
  The DDS-aware policy plans as if LAMBDA = 1; the "truth" is varied from 0 to 1.
  The result therefore shows HOW STRONG the link must be for DDS targeting to pay off.
  Proving it needs a real A/B test. State this in the paper.

Other assumptions (command-line options): offer discount D=10%, gross margin M=40%,
max extra purchase probability RHO=0.30, offer budget = top 30% of customers.
A customer's full-price basket = their historical AOV.

    python src/policy_sim.py               # customer_features from SQL Server (needs churn_prob)
    python src/policy_sim.py --from-csv    # no database; churn approximated from order rate
Outputs: reports/output/policy_results.csv, policy_sensitivity.png
"""
import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import ROOT
from features import compute_features, load_csv

OUT = ROOT / "reports" / "output"
LAMBDAS = [0.0, 0.25, 0.5, 0.75, 1.0]


def load_customers(from_csv):
    if from_csv:
        orders, sale_cal = load_csv()
        f = compute_features(orders, sale_cal)
        f = f[(f["frequency"] >= 2) & (f["recency_days"] <= 365)].copy()
        f["p0"] = (1 - np.exp(-f["orders_per_year"] * 90 / 365.25)).clip(0.02, 0.98)
        src = "CSV (churn approximated from order rate)"
    else:
        from sqlalchemy import text
        from db import get_engine
        with get_engine().connect() as conn:
            f = pd.read_sql(text("SELECT customer_id, frequency, aov, discount_share, dds_type, "
                                 "clv_estimate, churn_prob FROM customer_features "
                                 "WHERE churn_prob IS NOT NULL"), conn)
        if f.empty:
            raise SystemExit("No churn_prob found. Run features.py and churn_model.py first.")
        f["p0"] = (1 - f["churn_prob"]).clip(0.02, 0.98)
        src = "SQL Server customer_features (model churn_prob)"
    known = f["dds_type"] != "insufficient_history"
    mean_dds = f.loc[known, "discount_share"].mean()
    f["dds"] = np.where(known, f["discount_share"], mean_dds).clip(0, 1)
    f = f.reset_index(drop=True)
    return f, mean_dds, src


def outcomes(f, lam, rho, d, m, mean_dds):
    """Per-customer expected outcome if the customer is offered the discount."""
    g = lam * f["dds"].values + (1 - lam) * mean_dds
    p0 = f["p0"].values
    p1 = p0 + (1 - p0) * rho * g
    basket = f["aov"].values
    return {
        "spend": p1 * d * basket,                                   # discount given away
        "d_margin": p1 * basket * (m - d) - p0 * basket * m,       # margin vs no offer
        "d_revenue": p1 * basket * (1 - d) - p0 * basket,
    }


def select_policies(f, k, rho, d, m, mean_dds, rng):
    n = len(f)
    basket = f["aov"].values
    p0 = f["p0"].values
    # planner score for DDS-aware: expected incremental margin if responsiveness == DDS
    p1_plan = p0 + (1 - p0) * rho * f["dds"].values
    score = p1_plan * basket * (m - d) - p0 * basket * m
    # ablation baseline: same margin-aware rule but WITHOUT customer-level DDS (everyone gets mean DDS)
    p1_flat = p0 + (1 - p0) * rho * mean_dds
    score_flat = p1_flat * basket * (m - d) - p0 * basket * m
    flat = np.argsort(-score_flat)[:k]
    pols = {
        "No discount": np.array([], dtype=int),
        "Blanket (everyone)": np.arange(n),
        "Random (same budget)": rng.choice(n, size=k, replace=False),
        "Value-based (top CLV)": np.argsort(-f["clv_estimate"].values)[:k],
        "Churn-risk (top churn_prob)": np.argsort(-(1 - p0))[:k],
    }
    pols["Margin-aware, no DDS (ablation)"] = flat[score_flat[flat] > 0]
    order = np.argsort(-score)[:k]
    pols["DDS-aware (ours)"] = order[score[order] > 0]
    return pols


def boot_ci(x, rng, reps=500):
    if len(x) == 0:
        return 0.0, 0.0
    s = rng.choice(x, size=(reps, len(x)), replace=True).sum(axis=1)
    return float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5))


def scenario_grid(f, mean_dds, rho, k, rng):
    """Incremental margin of every policy across discount depth, margin and LAMBDA."""
    rows = []
    for d in (0.10, 0.15, 0.20):
        for m in (0.30, 0.40, 0.50):
            pols = select_policies(f, k, rho, d, m, mean_dds, rng)
            for lam in (0.0, 0.5, 1.0):
                o = outcomes(f, lam, rho, d, m, mean_dds)
                for name, idx in pols.items():
                    rows.append({"discount": d, "margin": m, "lambda_true": lam, "policy": name,
                                 "targeted": len(idx), "incr_margin": round(o["d_margin"][idx].sum())})
    g = pd.DataFrame(rows)
    g.to_csv(OUT / "policy_grid.csv", index=False)
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    ap.add_argument("--discount", type=float, default=0.10)
    ap.add_argument("--margin", type=float, default=0.40)
    ap.add_argument("--rho", type=float, default=0.30)
    ap.add_argument("--budget", type=float, default=0.30, help="share of customers that get an offer")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(a.seed)

    f, mean_dds, src = load_customers(a.from_csv)
    k = int(len(f) * a.budget)
    print(f"customers (active repeat): {len(f):,} | source: {src}")
    print(f"offer: {a.discount:.0%} discount | margin {a.margin:.0%} | rho {a.rho} | budget {a.budget:.0%} = {k:,} customers")
    pols = select_policies(f, k, a.rho, a.discount, a.margin, mean_dds, rng)

    rows = []
    for lam in LAMBDAS:
        o = outcomes(f, lam, a.rho, a.discount, a.margin, mean_dds)
        for name, idx in pols.items():
            dm = o["d_margin"][idx]
            lo, hi = boot_ci(dm, rng)
            spend = o["spend"][idx].sum()
            rows.append({"lambda_true": lam, "policy": name, "targeted": len(idx),
                         "discount_spend": round(spend), "incr_revenue": round(o["d_revenue"][idx].sum()),
                         "incr_margin": round(dm.sum()), "incr_margin_ci_low": round(lo),
                         "incr_margin_ci_high": round(hi),
                         "margin_per_rupee_discount": round(dm.sum() / spend, 3) if spend else np.nan})
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "policy_results.csv", index=False)

    for lam in (0.5,):
        print(f"\nResults when true responsiveness link LAMBDA = {lam} (INR, expected, next 90 days):")
        print(res[res.lambda_true == lam].drop(columns="lambda_true").to_string(index=False))

    print("\nIncremental margin (INR) by policy and true LAMBDA  (negative = the offer loses money):")
    print(res.pivot(index="policy", columns="lambda_true", values="incr_margin").to_string())

    plt.figure(figsize=(7.5, 4.6))
    for name in pols:
        s = res[res.policy == name].sort_values("lambda_true")
        plt.plot(s["lambda_true"], s["incr_margin"], marker="o", label=name,
                 linewidth=2.6 if "ours" in name else 1.4)
    plt.axhline(0, color="grey", linewidth=0.8)
    plt.xlabel("LAMBDA: how strongly responsiveness follows DDS (assumption)")
    plt.ylabel("Incremental margin, INR (next 90 days)")
    plt.title("Discount targeting policies - sensitivity to the response assumption")
    plt.legend(fontsize=8)
    plt.tight_layout()
    plt.savefig(OUT / "policy_sensitivity.png", dpi=150)
    plt.close()
    grid = scenario_grid(f, mean_dds, a.rho, k, rng)
    print("\nGRID: incremental margin (INR) when LAMBDA = 0.5, by discount depth and gross margin:")
    gp = grid[grid.lambda_true == 0.5].pivot_table(index="policy", columns=["discount", "margin"],
                                                   values="incr_margin")
    print(gp.to_string())
    print("\nGRID: DDS-aware minus the BEST of all other policies, incl. 'No discount' and the no-DDS ablation (INR).")
    print("      positive = DDS-aware beats every alternative; 0 or negative = it adds nothing:")
    rows = []
    for (d, m, lam), grp in grid.groupby(["discount", "margin", "lambda_true"]):
        ours = grp.loc[grp.policy == "DDS-aware (ours)", "incr_margin"].iloc[0]
        alt = grp.loc[grp.policy != "DDS-aware (ours)", "incr_margin"].max()
        rows.append({"discount": d, "margin": m, "lambda_true": lam, "dds_minus_best_alt": ours - alt})
    adv = pd.DataFrame(rows).pivot_table(index=["discount", "margin"], columns="lambda_true", values="dds_minus_best_alt")
    print(adv.round(0).to_string())
    print(f"\nSaved: policy_results.csv, policy_grid.csv, policy_sensitivity.png in {OUT}")


if __name__ == "__main__":
    main()# blanket vs RFM vs DDS-aware discount policy simulation

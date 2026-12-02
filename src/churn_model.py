"""
churn_model.py - churn prediction with a time-based split (no data leakage).

Definition (state it in the paper):
    A customer is CHURNED at a cutoff date if they placed NO order in the
    following HORIZON_DAYS days. Only ACTIVE REPEAT customers are considered:
    at least MIN_ORDERS orders and the last one within ELIGIBLE_WINDOW_DAYS before the cutoff.
    (Customers who left long ago are trivially churned and would inflate every metric.)
    Features use orders on or before the cutoff only.

Time split:
    train cutoff = last_date - 3 * HORIZON_DAYS   (label window ends 2 horizons before the end)
    test  cutoff = last_date - 1 * HORIZON_DAYS   (label window = the last HORIZON_DAYS of data)
    -> the model never sees the test label window while training.

Models compared (ROC-AUC, PR-AUC, precision, recall):
    1. rule baseline  : recency > HORIZON_DAYS
    2. logistic regression (all features)
    3. gradient boosting WITHOUT discount features   (ablation)
    4. gradient boosting WITH discount features (DDS) (our method)
Gradient boosting = XGBoost if installed, otherwise scikit-learn HistGradientBoosting.
SHAP explains the boosted model with discount features (falls back to permutation importance).

    python src/churn_model.py               # read SQL Server, write churn_prob to customer_features
    python src/churn_model.py --from-csv    # no database, nothing written back
Outputs go to reports/output/.
"""
import argparse
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from config import ROOT
from features import load_csv, load_sql

warnings.filterwarnings("ignore")
HORIZON_DAYS = 90
ELIGIBLE_WINDOW_DAYS = 365
MIN_ORDERS = 2
OUT = ROOT / "reports" / "output"

BASE_FEATURES = ["recency_days", "frequency", "monetary", "aov", "tenure_days",
                 "orders_per_year", "orders_last_90d", "orders_last_365d", "n_platforms"]
DISCOUNT_FEATURES = ["dds", "sale_share", "avg_discount_pct", "last_order_discount"]


def prepare_orders(orders, sale_cal):
    o = orders.copy()
    o["order_date"] = pd.to_datetime(o["order_date"])
    sale_days = set()
    for r in sale_cal.itertuples():
        sale_days.update(pd.date_range(r.start_date, r.end_date))
    o["is_sale_day"] = o["order_date"].isin(sale_days)
    o["list_value"] = o["order_value"] + o["discount_amount"]
    o["dds_hit"] = (o["discount_amount"] > 0) | o["is_sale_day"]
    o["disc_pct"] = np.where(o["list_value"] > 0, o["discount_amount"] / o["list_value"], 0.0)
    return o


def build_features(o, cutoff):
    """Features for every customer with >= 1 order on or before `cutoff`."""
    h = o[o["order_date"] <= cutoff].sort_values("order_date")
    g = h.groupby("customer_id")
    f = pd.DataFrame({
        "frequency": g.size(),
        "monetary": g["order_value"].sum(),
        "first_order": g["order_date"].min(),
        "last_order": g["order_date"].max(),
        "n_platforms": g["platform_id"].nunique(),
        "dds": g["dds_hit"].mean(),
        "sale_share": g["is_sale_day"].mean(),
        "avg_discount_pct": g["disc_pct"].mean(),
        "last_order_discount": g["discount_amount"].last().gt(0).astype(int),
    })
    f["aov"] = f["monetary"] / f["frequency"]
    f["recency_days"] = (cutoff - f["last_order"]).dt.days
    f["tenure_days"] = (cutoff - f["first_order"]).dt.days
    f["orders_per_year"] = f["frequency"] / np.maximum(f["tenure_days"] / 365.25, 1.0)
    f["orders_last_90d"] = h[h["order_date"] > cutoff - pd.Timedelta(days=90)].groupby("customer_id").size().reindex(f.index).fillna(0)
    f["orders_last_365d"] = h[h["order_date"] > cutoff - pd.Timedelta(days=365)].groupby("customer_id").size().reindex(f.index).fillna(0)
    return f.drop(columns=["first_order", "last_order"])


def eligible(f):
    """Active repeat customers only."""
    return f[(f["frequency"] >= MIN_ORDERS) & (f["recency_days"] <= ELIGIBLE_WINDOW_DAYS)]


def add_label(f, o, cutoff):
    fut = o[(o["order_date"] > cutoff) & (o["order_date"] <= cutoff + pd.Timedelta(days=HORIZON_DAYS))]
    bought = set(fut["customer_id"])
    f = f.copy()
    f["churn"] = (~f.index.isin(bought)).astype(int)
    return f


def make_boosted(pos_weight):
    try:
        from xgboost import XGBClassifier
        return "XGBoost", XGBClassifier(n_estimators=300, max_depth=4, learning_rate=0.05,
                                        subsample=0.9, colsample_bytree=0.9,
                                        scale_pos_weight=pos_weight, eval_metric="logloss",
                                        n_jobs=2, random_state=42)
    except ImportError:
        from sklearn.ensemble import HistGradientBoostingClassifier
        return "HistGradientBoosting (xgboost not installed)", HistGradientBoostingClassifier(
            max_depth=4, learning_rate=0.05, max_iter=300, random_state=42)


def metrics(name, y, p, thr=0.5):
    pred = (p >= thr).astype(int)
    return {"model": name,
            "roc_auc": round(roc_auc_score(y, p), 4),
            "pr_auc": round(average_precision_score(y, p), 4),
            "precision@0.5": round(precision_score(y, pred, zero_division=0), 4),
            "recall@0.5": round(recall_score(y, pred, zero_division=0), 4)}


def explain(model, X, y, name):
    """SHAP if available, otherwise permutation importance. Returns importance Series."""
    sample = X.sample(min(2000, len(X)), random_state=1)
    try:
        import shap
        sv = shap.TreeExplainer(model).shap_values(sample)
        sv = sv[1] if isinstance(sv, list) else sv
        imp = pd.Series(np.abs(sv).mean(axis=0), index=X.columns).sort_values()
        method = "mean |SHAP|"
    except Exception as e:  # shap missing or model type unsupported
        r = permutation_importance(model, sample, y.loc[sample.index], n_repeats=3,
                                   random_state=1, scoring="roc_auc")
        imp = pd.Series(r.importances_mean, index=X.columns).sort_values()
        method = f"permutation importance ({type(e).__name__}: SHAP not used)"
    plt.figure(figsize=(7, 5))
    imp.plot(kind="barh", color="#1f6f78")
    plt.title(f"What drives churn ({method})")
    plt.tight_layout()
    plt.savefig(OUT / "shap_summary.png", dpi=150)
    plt.close()
    imp.sort_values(ascending=False).to_csv(OUT / "shap_importance.csv", header=["importance"])
    print(f"\nTop churn drivers by {method}:")
    print(imp.sort_values(ascending=False).head(8).round(4).to_string())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    if a.from_csv:
        orders, sale_cal = load_csv()
        eng = None
    else:
        eng, orders, sale_cal = load_sql()
    o = prepare_orders(orders, sale_cal)

    last = o["order_date"].max()
    train_cut = last - pd.Timedelta(days=3 * HORIZON_DAYS)
    test_cut = last - pd.Timedelta(days=1 * HORIZON_DAYS)
    tr = add_label(eligible(build_features(o, train_cut)), o, train_cut)
    te = add_label(eligible(build_features(o, test_cut)), o, test_cut)
    print(f"train cutoff {train_cut.date()}: {len(tr):,} customers, churn rate {tr.churn.mean():.1%}")
    print(f"test  cutoff {test_cut.date()}: {len(te):,} customers, churn rate {te.churn.mean():.1%}")

    all_feats = BASE_FEATURES + DISCOUNT_FEATURES
    results = []

    # 1. rule baseline
    rule_p = np.clip(te["recency_days"] / (2 * HORIZON_DAYS), 0, 1)
    rb = metrics("rule: recency > 90 days", te["churn"], rule_p, thr=0.5)
    results.append(rb)

    # 2. logistic regression
    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, class_weight="balanced"))
    lr.fit(tr[all_feats], tr["churn"])
    results.append(metrics("logistic regression (all features)", te["churn"], lr.predict_proba(te[all_feats])[:, 1]))

    # 3 + 4. boosted model without / with discount features
    pos_weight = (tr["churn"] == 0).sum() / max((tr["churn"] == 1).sum(), 1)
    name, gb0 = make_boosted(pos_weight)
    gb0.fit(tr[BASE_FEATURES], tr["churn"])
    results.append(metrics(f"{name}, WITHOUT discount features", te["churn"], gb0.predict_proba(te[BASE_FEATURES])[:, 1]))
    _, gb1 = make_boosted(pos_weight)
    gb1.fit(tr[all_feats], tr["churn"])
    results.append(metrics(f"{name}, WITH discount features (DDS)", te["churn"], gb1.predict_proba(te[all_feats])[:, 1]))

    res = pd.DataFrame(results)
    res.to_csv(OUT / "churn_metrics.csv", index=False)
    print("\nTest-set results (last 90 days of data):")
    print(res.to_string(index=False))

    explain(gb1, te[all_feats], te["churn"], name)

    # score every customer as of today (the next 90 days) with the final model
    now = last + pd.Timedelta(days=1)
    cur_all = build_features(o, now)
    cur = eligible(cur_all).copy()
    print(f"\nscoring {len(cur):,} active repeat customers (others stay NULL: "
          f"{len(cur_all) - len(cur):,} one-time or inactive > {ELIGIBLE_WINDOW_DAYS} days)")
    cur["churn_prob"] = gb1.predict_proba(cur[all_feats])[:, 1]
    print(f"current churn_prob: mean {cur['churn_prob'].mean():.3f}, "
          f"customers with prob >= 0.7: {(cur['churn_prob'] >= 0.7).sum():,}")

    if eng is not None:
        from sqlalchemy import text
        from datetime import datetime
        _now = datetime.now()
        rows = [{"p": round(float(p), 4), "c": int(c), "t": _now} for c, p in cur["churn_prob"].items()]
        with eng.begin() as conn:
            conn.execute(text("UPDATE customer_features SET churn_prob = :p, updated_at = :t WHERE customer_id = :c"), rows)
        print(f"churn_prob written for {len(rows):,} customers")


if __name__ == "__main__":
    main()

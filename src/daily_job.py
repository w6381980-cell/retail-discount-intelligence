"""
daily_job.py - one command that brings the whole system up to today.

    python src/daily_job.py                 # SQL Server
    python src/daily_job.py --with-policy   # also re-run the discount policy simulation
    python src/daily_job.py --from-csv      # no database (test)

Steps (stops at the first failure):
    1. live_feed.py     simulated orders since the last order, up to today
    2. features.py      RFM, AOV, DDS, CLV
    3. churn_model.py   churn probability for active repeat customers
    4. segment.py       segments (Lapsed, At-Risk, ...)
    5. policy_sim.py    (optional) discount policy comparison
A line per step is appended to reports/output/daily_job.log.

Run it every day automatically with Windows Task Scheduler (cmd, one line, edit the paths):
  schtasks /Create /SC DAILY /ST 02:00 /TN "RetailDI_Daily" /TR "D:\python\retail-discount-intelligence\.venv\Scripts\python.exe D:\python\retail-discount-intelligence\src\daily_job.py"
Delete it again:  schtasks /Delete /TN "RetailDI_Daily" /F
"""
import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parent
LOG = SRC.parent / "reports" / "output" / "daily_job.log"


def run(script, extra):
    t0 = time.time()
    r = subprocess.run([sys.executable, str(SRC / script), *extra], cwd=SRC.parent)
    return r.returncode, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-csv", action="store_true")
    ap.add_argument("--with-policy", action="store_true")
    a = ap.parse_args()
    extra = ["--from-csv"] if a.from_csv else []
    steps = ["live_feed.py", "features.py", "churn_model.py", "segment.py"]
    if a.with_policy:
        steps.append("policy_sim.py")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    for s in steps:
        print(f"\n===== {s} =====", flush=True)
        code, secs = run(s, extra)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {s:<16} {'OK' if code == 0 else 'FAILED'}  {secs:.0f}s\n")
        if code != 0:
            raise SystemExit(f"{s} failed (exit code {code}). Later steps skipped. See the message above.")
    print("\nDaily job finished. Refresh the website (Ctrl+F5).")


if __name__ == "__main__":
    main()
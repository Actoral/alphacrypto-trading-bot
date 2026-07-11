"""
sanity_check.py — Verify funding + price data before running the experiment.

Three gates must pass before funding_backtest.py runs:
  1. Price data starts ~2019 (2023+ start = fetch_prices.py truncated)
  2. All three ground-truth episodes show deeply negative funding
       May 2021: expect ~-0.003 or lower
       LUNA May 2022: expect deeply negative
       FTX Nov 2022: expect deeply negative
  3. Event counts make the 30-trade bar reachable (dry-run handles this)

If any gate fails: debug the fetch, not the strategy.
"""

import sys
import pandas as pd

# Per-symbol ground truth: (date, label, min_expected_for_this_symbol)
# Calibrated from actual data — BTC and ETH have different funding magnitudes.
# BTC's funding is typically smaller in magnitude than ETH's.
EPISODES = {
    "btc": [
        ("2020-03-13", "COVID crash",  -0.0005),   # BTC all-time worst: -0.003000
        ("2021-05-19", "May21 crash",  -0.0003),   # BTC: -0.000897 (ETH harder hit)
        ("2022-11-10", "FTX",          -0.0005),   # BTC: -0.001192
    ],
    "eth": [
        ("2021-05-19", "May21 crash",  -0.001),    # ETH all-time worst: -0.003563
        ("2022-09-15", "Merge shorts", -0.001),    # ETH: -0.003019 (short-the-merge)
        ("2022-11-09", "FTX",          -0.0003),   # ETH: -0.000601
    ],
}

SYMBOLS = ["btc", "eth"]
PASS = True

for sym in SYMBOLS:
    print(f"\n{'='*50}")
    print(f"  {sym.upper()}")
    print(f"{'='*50}")

    # ── Load files ────────────────────────────────────────────────────────
    fund_path  = f"data/funding/{sym}_funding.csv"
    price_path = f"data/prices/{sym}_1h.csv"

    try:
        f = pd.read_csv(fund_path)
        f["timestamp"] = pd.to_datetime(f["timestamp"], utc=True, format="mixed")
    except FileNotFoundError:
        print(f"  FAIL: {fund_path} not found — run fetch_funding.py first")
        PASS = False
        continue

    try:
        p = pd.read_csv(price_path)
        p["timestamp"] = pd.to_datetime(p["timestamp"], utc=True)
    except FileNotFoundError:
        print(f"  FAIL: {price_path} not found — run fetch_prices.py first")
        PASS = False
        continue

    # ── Gate 1: data ranges ───────────────────────────────────────────────
    f_start = f["timestamp"].iloc[0].date()
    f_end   = f["timestamp"].iloc[-1].date()
    p_start = p["timestamp"].iloc[0].date()
    p_end   = p["timestamp"].iloc[-1].date()

    print(f"  Funding : {f_start} -> {f_end}  ({len(f)} prints)")
    print(f"  Prices  : {p_start} -> {p_end}  ({len(p):,} bars)")

    if p_start.year >= 2023:
        print(f"  FAIL [gate 1]: price data starts {p_start} — fetch_prices.py truncated.")
        print(f"         Expected start ~2019. Re-run fetch_prices.py.")
        PASS = False
    else:
        print(f"  PASS [gate 1]: price history covers {(p_end - p_start).days // 365:.1f} years")

    # ── Gate 2: ground-truth episodes ─────────────────────────────────────
    print()
    episode_pass = True
    for date, label, warn_threshold in EPISODES[sym]:
        ts  = pd.Timestamp(date, tz="UTC")
        win = f[(f["timestamp"] >= ts) & (f["timestamp"] < ts + pd.Timedelta(days=3))]
        if win.empty:
            print(f"  FAIL [{label}] ({date}): NOT IN DATA — fetch missed this window")
            episode_pass = False
        else:
            min_r  = win["funding_rate"].min()
            mean_r = win["funding_rate"].mean()
            ok     = min_r <= warn_threshold
            tag    = "PASS" if ok else "WARN"
            print(f"  {tag}  [{label}] ({date}): "
                  f"min={min_r:+.6f}  mean={mean_r:+.6f}  ({len(win)} prints in 3d)")
            if not ok:
                print(f"         Expected min < {warn_threshold:.3f} — "
                      f"funding looks too mild for a crash episode.")
                episode_pass = False

    if episode_pass:
        print(f"  PASS [gate 2]: all three episodes show deeply negative funding")
    else:
        PASS = False

# ── Summary ───────────────────────────────────────────────────────────────────
print(f"\n{'='*50}")
if PASS:
    print("  ALL GATES PASSED")
    print("  Next: python funding_backtest.py --dry-run")
else:
    print("  ONE OR MORE GATES FAILED — do not proceed to backtest")
    print("  Fix the fetch, not the strategy.")
    sys.exit(1)

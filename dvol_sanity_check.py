"""
dvol_sanity_check.py — Three gates before dvol_backtest.py runs.

Gate 1: DVOL starts on or before 2021-06-01.
Gate 2: DVOL elevates at May 2021, LUNA, FTX
        (max close ≥ 95th pctile of history through episode end).
Gate 3: Aligned bar retention ≥ 99% of overlapping span with Coinbase.

Exit 1 if any gate fails.
"""

import sys
from datetime import datetime, timezone

import pandas as pd

from dvol_features import load_and_align, build_dvol_features

CB = {
    "BTC": "data/prices/btc_1h.csv",
    "ETH": "data/prices/eth_1h.csv",
}
DVOL = {
    "BTC": "data/dvol/btc_dvol_1h.csv",
    "ETH": "data/dvol/eth_dvol_1h.csv",
}

EPISODES = [
    ("2021-05-17", "2021-05-23", "May 2021 liquidation"),
    ("2022-05-09", "2022-05-13", "LUNA collapse"),
    ("2022-11-07", "2022-11-11", "FTX collapse"),
]

GATE1_DEADLINE = datetime(2021, 6, 1, tzinfo=timezone.utc).date()
PASS = True

for sym in ("BTC", "ETH"):
    print(f"\n{'='*55}")
    print(f"  {sym}")
    print(f"{'='*55}")

    dvol_path, cb_path = DVOL[sym], CB[sym]
    try:
        dvol_raw = pd.read_csv(dvol_path)
        dvol_raw["timestamp"] = pd.to_datetime(dvol_raw["timestamp"], utc=True)
        df = build_dvol_features(load_and_align(cb_path, dvol_path))
    except FileNotFoundError as e:
        print(f"  FAIL: {e} — run fetch_dvol.py / fetch_prices_coinbase.py first")
        PASS = False
        continue

    start = df.index[0].date()
    end   = df.index[-1].date()
    print(f"  Aligned bars: {len(df):,}  [{start} → {end}]")
    print(f"  DVOL  mean={df['dvol'].mean():.2f}  std={df['dvol'].std():.2f}")

    # Gate 1
    raw_start = dvol_raw["timestamp"].min().date()
    if raw_start > GATE1_DEADLINE:
        print(f"  FAIL [gate 1]: DVOL starts {raw_start} — after {GATE1_DEADLINE}")
        PASS = False
    else:
        print(f"  PASS [gate 1]: DVOL history starts {raw_start}")

    # Gate 2 — upper-tail vs history through episode end (pre-reg amendment)
    print()
    episode_pass = True
    for ep_start, ep_end, label in EPISODES:
        win = df.loc[ep_start:ep_end, "dvol"]
        if win.empty:
            print(f"  FAIL  [{label}]: NOT IN DATA")
            episode_pass = False
            continue
        hist = df.loc[:ep_end, "dvol"]
        mx   = win.max()
        thr  = hist.quantile(0.95)
        ok   = pd.notna(thr) and mx >= thr
        tag  = "PASS" if ok else "FAIL"
        print(f"  {tag}  [{label}] ({ep_start}): "
              f"max={mx:.1f}  hist_p95={thr:.1f}  "
              f"({'upper tail' if ok else 'NOT elevated'})")
        if not ok:
            episode_pass = False

    if episode_pass:
        print(f"  PASS [gate 2]: DVOL elevates at all three episodes")
    else:
        PASS = False

    # Gate 3 — retention over overlapping span
    cb_raw = pd.read_csv(cb_path)
    cb_raw["timestamp"] = pd.to_datetime(cb_raw["timestamp"], utc=True)
    d0 = max(cb_raw["timestamp"].min(), dvol_raw["timestamp"].min())
    d1 = min(cb_raw["timestamp"].max(), dvol_raw["timestamp"].max())
    expected = int((d1 - d0).total_seconds() / 3600) + 1
    retained = len(df)
    ratio = retained / expected if expected > 0 else 0.0
    if ratio < 0.99:
        print(f"\n  FAIL [gate 3]: retention {ratio:.2%} < 99%  "
              f"(aligned={retained:,} expected≈{expected:,})")
        PASS = False
    else:
        print(f"\n  PASS [gate 3]: retention {ratio:.2%}  "
              f"(aligned={retained:,} expected≈{expected:,})")

print(f"\n{'='*55}")
if PASS:
    print("  ALL GATES PASSED")
    print("  Next: python dvol_backtest.py --dry-run")
else:
    print("  ONE OR MORE GATES FAILED — do not proceed to backtest")
    sys.exit(1)

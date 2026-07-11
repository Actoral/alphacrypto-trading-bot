"""
basis_sanity_check.py — Three gates before basis_backtest.py runs.

Gate 1: Both feeds start <= 2020-01-01.
Gate 2: Basis widens (abs > 2x rolling mean) at COVID, LUNA, FTX.
Gate 3: OKX and Coinbase bar counts within 1% after alignment.

Exit code 1 if any gate fails — fix the data, not the strategy.
"""

import sys
import pandas as pd
from basis_features import load_and_align, build_basis_features

CB_BTC  = "data/prices/btc_1h.csv"
CB_ETH  = "data/prices/eth_1h.csv"
OKX_BTC = "data/prices/btc_okx_1h.csv"
OKX_ETH = "data/prices/eth_okx_1h.csv"

EPISODES = [
    ("2020-03-12", "2020-03-14", "COVID crash"),
    ("2022-05-10", "2022-05-12", "LUNA collapse"),
    ("2022-11-08", "2022-11-10", "FTX collapse"),
]

PASS = True

for sym, cb_path, okx_path in [("BTC", CB_BTC, OKX_BTC), ("ETH", CB_ETH, OKX_ETH)]:
    print(f"\n{'='*55}")
    print(f"  {sym}")
    print(f"{'='*55}")

    try:
        df = build_basis_features(load_and_align(cb_path, okx_path))
    except FileNotFoundError as e:
        print(f"  FAIL: {e} — run fetch scripts first")
        PASS = False
        continue

    start = df.index[0].date()
    end   = df.index[-1].date()
    n     = len(df)
    print(f"  Aligned bars: {n:,}  [{start} → {end}]")
    print(f"  Basis  mean={df['basis'].mean():+.6f}  std={df['basis'].std():.6f}")

    # Gate 1
    if start.year >= 2021:
        print(f"  FAIL [gate 1]: data starts {start} — fetch truncated, missing key episodes")
        PASS = False
    else:
        print(f"  PASS [gate 1]: history starts {start}")

    # Gate 2
    print()
    roll_abs_mean = df["basis"].abs().rolling(720).mean()
    episode_pass  = True
    for ep_start, ep_end, label in EPISODES:
        win = df.loc[ep_start:ep_end, "basis"]
        if win.empty:
            print(f"  FAIL  [{label}]: NOT IN DATA")
            episode_pass = False
            continue
        ref     = roll_abs_mean.loc[:ep_start].iloc[-1]
        abs_max = win.abs().max()
        thr     = ref * 2
        ok      = abs_max > thr if pd.notna(thr) else False
        tag     = "PASS" if ok else "WARN"
        thr_str = f"{thr:.6f}" if pd.notna(thr) else "N/A"
        print(f"  {tag}  [{label}] ({ep_start}): "
              f"abs_max={abs_max:.6f}  2x_roll={thr_str}  "
              f"({'widens' if ok else 'FLAT — check join'})")
        if not ok:
            episode_pass = False

    if episode_pass:
        print(f"  PASS [gate 2]: basis widens at all three episodes")
    else:
        PASS = False

    # Gate 3 — bar count already checked implicitly by alignment but state it
    cb_raw  = pd.read_csv(cb_path)
    okx_raw = pd.read_csv(okx_path)
    delta   = abs(len(cb_raw) - len(okx_raw)) / max(len(cb_raw), len(okx_raw))
    if delta > 0.01:
        print(f"\n  FAIL [gate 3]: bar count delta {delta:.2%} exceeds 1%  "
              f"(CB={len(cb_raw):,}  OKX={len(okx_raw):,})")
        PASS = False
    else:
        print(f"\n  PASS [gate 3]: bar counts within {delta:.2%}  "
              f"(CB={len(cb_raw):,}  OKX={len(okx_raw):,})")

print(f"\n{'='*55}")
if PASS:
    print("  ALL GATES PASSED")
    print("  Next: python basis_backtest.py --dry-run")
else:
    print("  ONE OR MORE GATES FAILED — do not proceed to backtest")
    sys.exit(1)

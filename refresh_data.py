"""
refresh_data.py — Data freshness check (+ optional fetch) for non-alpha product.

Default: report ages of research CSVs; exit 1 if any critical series is stale.
With --fetch: run existing fetch scripts (can take several minutes).

Usage:
    python refresh_data.py
    python refresh_data.py --fetch
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(ROOT, "config", "config.yaml")

SERIES = [
    # label, path, max_age_hours key
    ("BTC Coinbase 1h", "data/prices/btc_1h.csv", "prices_max_age_hours"),
    ("ETH Coinbase 1h", "data/prices/eth_1h.csv", "prices_max_age_hours"),
    ("BTC OKX 1h", "data/prices/btc_okx_1h.csv", "prices_max_age_hours"),
    ("ETH OKX 1h", "data/prices/eth_okx_1h.csv", "prices_max_age_hours"),
    ("BTC funding", "data/funding/btc_funding.csv", "funding_max_age_hours"),
    ("ETH funding", "data/funding/eth_funding.csv", "funding_max_age_hours"),
    ("BTC DVOL 1h", "data/dvol/btc_dvol_1h.csv", "dvol_max_age_hours"),
    ("ETH DVOL 1h", "data/dvol/eth_dvol_1h.csv", "dvol_max_age_hours"),
]

DEFAULT_AGES = {
    "prices_max_age_hours": 6,
    "funding_max_age_hours": 12,
    "dvol_max_age_hours": 12,
}


def _load_ages() -> dict:
    ages = dict(DEFAULT_AGES)
    try:
        with open(CFG_PATH) as f:
            cfg = yaml.safe_load(f) or {}
        fr = cfg.get("freshness") or {}
        ages.update({k: fr[k] for k in DEFAULT_AGES if k in fr})
    except Exception:
        pass
    return ages


def _age_hours(path: str) -> float | None:
    full = os.path.join(ROOT, path)
    if not os.path.exists(full):
        return None
    mtime = datetime.fromtimestamp(os.path.getmtime(full), tz=timezone.utc)
    return (datetime.now(timezone.utc) - mtime).total_seconds() / 3600.0


def check_freshness(verbose: bool = True) -> tuple[bool, list[str]]:
    ages = _load_ages()
    ok = True
    problems = []
    if verbose:
        print("=" * 64)
        print("  DATA FRESHNESS")
        print("=" * 64)
    for label, path, key in SERIES:
        max_h = ages[key]
        age = _age_hours(path)
        if age is None:
            ok = False
            problems.append(f"MISSING {label}: {path}")
            tag, detail = "FAIL", "missing"
        elif age > max_h:
            ok = False
            problems.append(f"STALE {label}: {age:.1f}h > {max_h}h ({path})")
            tag, detail = "FAIL", f"{age:.1f}h (max {max_h}h)"
        else:
            tag, detail = "PASS", f"{age:.1f}h (max {max_h}h)"
        if verbose:
            print(f"  [{tag}] {label:18s}  {detail}")
    return ok, problems


def run_fetches() -> int:
    """Run fetch scripts. Returns number of failures."""
    cmds = [
        [sys.executable, os.path.join(ROOT, "fetch_dvol.py")],
        # Coinbase / OKX / funding full history is slow; still the project source of truth
        [sys.executable, os.path.join(ROOT, "fetch_prices_coinbase.py")],
        [sys.executable, os.path.join(ROOT, "fetch_prices_okx.py")],
        [sys.executable, os.path.join(ROOT, "fetch_funding_vision.py")],
    ]
    fails = 0
    for cmd in cmds:
        name = os.path.basename(cmd[-1])
        print(f"\n>>> {name}")
        try:
            r = subprocess.run(cmd, cwd=ROOT)
            if r.returncode != 0:
                print(f"  FAIL {name} exit={r.returncode}")
                fails += 1
            else:
                print(f"  OK {name}")
        except FileNotFoundError:
            print(f"  SKIP {name} (not found)")
            fails += 1
        except Exception as e:
            print(f"  FAIL {name}: {e}")
            fails += 1
    return fails


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true",
                    help="run fetch scripts (slow), then re-check freshness")
    args = ap.parse_args()

    if args.fetch:
        n = run_fetches()
        if n:
            print(f"\n{n} fetch job(s) failed")
        # rebuild market state after fetch if possible
        try:
            from market_state import build_state, write_state
            write_state(build_state())
            print("  market_state.json updated")
        except Exception as e:
            print(f"  market_state update skipped: {e}")

    ok, problems = check_freshness(verbose=True)
    print()
    if ok:
        print("All research series within age limits.")
        sys.exit(0)
    print("ONE OR MORE SERIES STALE OR MISSING")
    for p in problems:
        print(f"  - {p}")
    print("  Fix: python refresh_data.py --fetch")
    sys.exit(1)


if __name__ == "__main__":
    main()

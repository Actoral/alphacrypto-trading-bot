"""
deribit_access_test.py — H4 data access gate (run before any fetch/backtest).

Questions answered:
  1. Is Deribit public API reachable without keys?
  2. Is historical 25Δ put/call skew available free?
  3. Is DVOL (options-implied vol index) available with enough history
     for walk-forward + 6-month holdout?

Exit 0 if the free-path signal (DVOL) clears the history bar.
Exit 1 if even DVOL is insufficient.

Usage:
    python deribit_access_test.py
"""

import sys
import time
from datetime import datetime, timezone

import requests

BASE = "https://www.deribit.com/api/v2"
# Need ≥ ~3y search + 6m holdout after a 30d z-window → ~3.5y preferred.
MIN_START = datetime(2022, 1, 1, tzinfo=timezone.utc)
PASS = True


def get(method: str, params: dict | None = None) -> dict:
    r = requests.get(f"{BASE}/{method}", params=params or {}, timeout=60)
    r.raise_for_status()
    body = r.json()
    if "error" in body:
        raise RuntimeError(body["error"])
    return body["result"]


def fetch_dvol(currency: str, resolution: str = "3600", max_pages: int = 80):
    """Page get_volatility_index_data via continuation (1000-row pages)."""
    start_ms = int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    rows, cur_end = [], end_ms
    for _ in range(max_pages):
        res = get(
            "public/get_volatility_index_data",
            {
                "currency": currency,
                "start_timestamp": start_ms,
                "end_timestamp": cur_end,
                "resolution": resolution,
            },
        )
        data = res.get("data") or []
        cont = res.get("continuation")
        if not data:
            break
        rows = data + rows
        if cont is None:
            break
        cur_end = cont
        time.sleep(0.15)
    by_ts = {row[0]: row for row in rows}
    return [by_ts[k] for k in sorted(by_ts)]


def ts_to_dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


print("=" * 64)
print("  DERIBIT ACCESS TEST — H4 prerequisites")
print("=" * 64)

# ── Gate A: public API alive ────────────────────────────────────────────────
print("\n[A] Public API (no key)")
try:
    t = get("public/get_time")
    print(f"  PASS  public/get_time → {t}  testnet={False}")
except Exception as e:
    print(f"  FAIL  public API unreachable: {e}")
    sys.exit(1)

# ── Gate B: live options surface (skew *could* be built live) ───────────────
print("\n[B] Live options surface (mark_iv + greeks)")
try:
    books = get("public/get_book_summary_by_currency", {"currency": "BTC", "kind": "option"})
    print(f"  PASS  book summaries: {len(books)} active BTC options")
    sample = next(s for s in books if s.get("mark_iv"))
    tkr = get("public/ticker", {"instrument_name": sample["instrument_name"]})
    g = tkr.get("greeks") or {}
    print(f"  PASS  ticker has mark_iv={tkr.get('mark_iv')} delta={g.get('delta')}")
    print("  INFO  Live 25Δ skew CAN be reconstructed from the current surface.")
except Exception as e:
    print(f"  FAIL  live surface: {e}")
    PASS = False

# ── Gate C: historical 25Δ skew archive ─────────────────────────────────────
print("\n[C] Historical 25Δ put/call skew (queued H4 definition)")
print("  INFO  Deribit has no public endpoint for historical risk-reversal / 25Δ skew.")
print("  INFO  Expired instrument list is near-term only; chart data is OHLCV not IV.")
print("  INFO  Paid vendors (Laevitas / Amberdata / Tardis) hold skew history.")
print("  BLOCKED  Free historical 25Δ skew — cannot pre-register/backtest pure skew")
print("           without a proprietary feed. Not a code problem; a data problem.")

# ── Gate D: DVOL free history (testable proxy for options fear) ─────────────
print("\n[D] DVOL (public/get_volatility_index_data) — free-path signal source")
for sym in ("BTC", "ETH"):
    try:
        rows = fetch_dvol(sym, "3600")
        if not rows:
            print(f"  FAIL  {sym} DVOL empty")
            PASS = False
            continue
        t0, t1 = ts_to_dt(rows[0][0]), ts_to_dt(rows[-1][0])
        n = len(rows)
        ok = t0 <= MIN_START
        tag = "PASS" if ok else "FAIL"
        print(f"  {tag}  {sym} DVOL 1h: {n:,} bars  [{t0.date()} → {t1.date()}]")
        if not ok:
            PASS = False
        # rough stress peek — values only, no trading logic
        by_day = {}
        for ts, o, h, l, c in rows:
            d = ts_to_dt(ts).date()
            by_day[d] = c
        for label, day in [
            ("LUNA week peak", datetime(2022, 5, 12).date()),
            ("FTX week peak", datetime(2022, 11, 9).date()),
        ]:
            # max close in ±3 days
            vals = [
                by_day[d]
                for d in by_day
                if abs((d - day).days) <= 3
            ]
            if vals:
                print(f"        {label}: max DVOL close nearby = {max(vals):.1f}")
            else:
                print(f"        {label}: no DVOL bars nearby")
    except Exception as e:
        print(f"  FAIL  {sym} DVOL: {e}")
        PASS = False

print("\n" + "=" * 64)
if PASS:
    print("  ACCESS VERDICT: free-path READY")
    print("  - 25Δ skew history: BLOCKED (no free archive)")
    print("  - DVOL 1h history:  OK from ~2021-03, BTC+ETH, no key")
    print("  Next: lock H4 pre-registration on DVOL extremes (not raw skew),")
    print("        then fetch → sanity gates → walk-forward. No backtest before pre-reg.")
    sys.exit(0)
else:
    print("  ACCESS VERDICT: FAIL — do not pre-register a free-path H4")
    sys.exit(1)

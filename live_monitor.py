"""
live_monitor.py — Poll OKX funding rates, compute rolling z-score, log alerts.

Checks BTC-USD-SWAP and ETH-USD-SWAP. On each run, fetches the last 120 prints
from OKX, computes a 90-print rolling z-score, and logs to alerts.log when any
threshold is crossed.

Writes data/monitor_state.json with current z-scores for other scripts to read.

Usage:
    python live_monitor.py          # single check, exit
    python live_monitor.py --watch  # loop every 8h
"""

import argparse
import json
import os
import time
from datetime import datetime, timezone

import pandas as pd
import requests

OKX_HIST_URL = "https://www.okx.com/api/v5/public/funding-rate-history"

SYMBOLS = {
    "BTC": "BTC-USD-SWAP",
    "ETH": "ETH-USD-SWAP",
}

ROLL_WINDOW = 90        # 30 days × 3 prints/day
FETCH_N     = 120       # fetch extra for stable window
Z_LEVELS    = [-1.5, -2.0, -2.5]
STATE_PATH  = os.path.join("data", "monitor_state.json")
ALERTS_LOG  = "alerts.log"
POLL_SECS   = 8 * 3600


def fetch_okx_funding(inst_id: str, n: int = FETCH_N) -> pd.Series:
    rows, before = [], None
    while len(rows) < n:
        params = {"instId": inst_id, "limit": 100}
        if before:
            params["before"] = before
        r = requests.get(OKX_HIST_URL, params=params, timeout=15)
        r.raise_for_status()
        data = r.json()["data"]
        if not data:
            break
        rows.extend(data)
        before = data[-1]["fundingTime"]
        if len(data) < 100:
            break
    rows = sorted(rows, key=lambda x: int(x["fundingTime"]))[-n:]
    return pd.Series(
        [float(x["realizedRate"]) for x in rows],
        index=pd.to_datetime([int(x["fundingTime"]) for x in rows], unit="ms", utc=True),
        name="funding_rate",
    )


def z_score(series: pd.Series, window: int = ROLL_WINDOW) -> float:
    if len(series) < window // 2:
        return float("nan")
    tail  = series.iloc[-window:]
    mu    = tail.mean()
    sigma = tail.std()
    if sigma == 0 or pd.isna(sigma):
        return 0.0
    return float((series.iloc[-1] - mu) / sigma)


def log_alert(msg: str) -> None:
    ts   = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    line = f"[{ts}] {msg}"
    print(line)
    with open(ALERTS_LOG, "a") as f:
        f.write(line + "\n")


def check_once() -> dict:
    now   = datetime.now(timezone.utc)
    state = {"checked_at": now.isoformat(), "symbols": {}}

    for sym, inst_id in SYMBOLS.items():
        try:
            rates   = fetch_okx_funding(inst_id)
            z_cur   = z_score(rates)
            z_prev  = z_score(rates.iloc[:-1])
            rate    = float(rates.iloc[-1])
            last_ts = rates.index[-1].isoformat()

            state["symbols"][sym] = {
                "z_score":      round(z_cur,  4),
                "z_prev":       round(z_prev, 4),
                "current_rate": rate,
                "last_print":   last_ts,
                "n_prints":     len(rates),
            }

            # Alert on fresh crossings (edge-triggered, same logic as backtest)
            alert_level = None
            for level in sorted(Z_LEVELS):
                if z_cur <= level and z_prev > level:
                    alert_level = level
                    break

            status = f"z={z_cur:+.2f}  rate={rate:+.6f}  last={last_ts[:10]}"
            if alert_level is not None:
                log_alert(f"SIGNAL {sym}: z crossed ≤{alert_level}  {status}")
                state["symbols"][sym]["signal"] = alert_level
            else:
                print(f"  {sym}: {status}  (no crossing)")

        except Exception as e:
            print(f"  {sym}: ERROR — {e}")
            state["symbols"][sym] = {"error": str(e)}

    os.makedirs("data", exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)

    return state


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true",
                    help="loop indefinitely, polling every 8h")
    args = ap.parse_args()

    print(f"Funding monitor  |  thresholds: {Z_LEVELS}  |  window: {ROLL_WINDOW} prints")
    check_once()

    if args.watch:
        print(f"\nWatching — polling every {POLL_SECS // 3600}h  (Ctrl-C to stop)")
        while True:
            time.sleep(POLL_SECS)
            check_once()


if __name__ == "__main__":
    main()

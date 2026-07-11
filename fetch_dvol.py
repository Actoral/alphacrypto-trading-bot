"""
fetch_dvol.py — Hourly Deribit DVOL history (public API, no key).

Writes data/dvol/btc_dvol_1h.csv and data/dvol/eth_dvol_1h.csv:
    [timestamp, open, high, low, close]

Paginates public/get_volatility_index_data via continuation (1000-row pages).

Usage:
    python fetch_dvol.py
    python fetch_dvol.py --currencies BTC
"""

import argparse
import os
import time
from datetime import datetime, timezone

import pandas as pd
import requests

BASE    = "https://www.deribit.com/api/v2"
OUT_DIR = os.path.join("data", "dvol")
START   = datetime(2019, 1, 1, tzinfo=timezone.utc)


def fetch_dvol(currency: str, resolution: str = "3600", max_pages: int = 80) -> pd.DataFrame:
    start_ms = int(START.timestamp() * 1000)
    end_ms   = int(datetime.now(timezone.utc).timestamp() * 1000)
    rows, cur_end = [], end_ms

    for page in range(max_pages):
        r = requests.get(
            f"{BASE}/public/get_volatility_index_data",
            params={
                "currency": currency,
                "start_timestamp": start_ms,
                "end_timestamp": cur_end,
                "resolution": resolution,
            },
            timeout=60,
        )
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(body["error"])
        res  = body["result"]
        data = res.get("data") or []
        cont = res.get("continuation")
        if not data:
            break
        t0 = datetime.fromtimestamp(data[0][0] / 1000, tz=timezone.utc)
        t1 = datetime.fromtimestamp(data[-1][0] / 1000, tz=timezone.utc)
        print(f"  page {page}: {len(data)}  [{t0.date()} → {t1.date()}]")
        rows = data + rows
        if cont is None:
            break
        cur_end = cont
        time.sleep(0.15)

    by_ts = {row[0]: row for row in rows}
    ordered = [by_ts[k] for k in sorted(by_ts)]
    df = pd.DataFrame(ordered, columns=["timestamp", "open", "high", "low", "close"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--currencies", nargs="+", default=["BTC", "ETH"])
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    for cur in args.currencies:
        print(f"Fetching {cur} DVOL 1h from Deribit...")
        df = fetch_dvol(cur)
        if df.empty:
            raise RuntimeError(f"No DVOL rows for {cur}")
        path = os.path.join(OUT_DIR, f"{cur.lower()}_dvol_1h.csv")
        df.to_csv(path, index=False)
        print(f"  {len(df):,} bars  "
              f"{df['timestamp'].iloc[0].date()} → {df['timestamp'].iloc[-1].date()}"
              f"  → {path}\n")


if __name__ == "__main__":
    main()

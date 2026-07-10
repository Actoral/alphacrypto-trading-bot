"""
fetch_funding.py — Pull complete funding-rate history for BTC/ETH from
Binance USDT-M futures (public data, no API key needed) and save to CSV.

Funding prints every 8 hours, so ~6.5 years is only ~7k rows per symbol —
this takes a couple of minutes, not hours.

Usage:
    python fetch_funding.py                 # BTC + ETH, full history
    python fetch_funding.py --symbols BTC/USDT:USDT

Output: data/funding/{btc,eth}_funding.csv with columns [timestamp, funding_rate]
"""

import argparse
import os
import time

import ccxt
import pandas as pd

OUT_DIR = os.path.join("data", "funding")
DEFAULT_SYMBOLS = ["BTC/USDT:USDT", "ETH/USDT:USDT"]  # ccxt USDT-M perp notation
PAGE_LIMIT = 1000
START_MS = 1_567_296_000_000  # 2019-09-01, around when Binance perps launched


def fetch_full_history(exchange: ccxt.binance, symbol: str) -> pd.DataFrame:
    rows, since = [], START_MS
    while True:
        batch = exchange.fetch_funding_rate_history(
            symbol, since=since, limit=PAGE_LIMIT
        )
        if not batch:
            break
        rows.extend(batch)
        last_ts = batch[-1]["timestamp"]
        if len(batch) < PAGE_LIMIT:
            break
        since = last_ts + 1
        time.sleep(exchange.rateLimit / 1000.0)  # be polite

    df = pd.DataFrame(
        [{"timestamp": r["timestamp"], "funding_rate": r["fundingRate"]} for r in rows]
    )
    if df.empty:
        raise RuntimeError(f"No funding history returned for {symbol}")
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    ex = ccxt.binance({"options": {"defaultType": "future"}})

    for sym in args.symbols:
        short = sym.split("/")[0].lower()
        print(f"Fetching {sym} funding history...")
        df = fetch_full_history(ex, sym)
        path = os.path.join(OUT_DIR, f"{short}_funding.csv")
        df.to_csv(path, index=False)
        span = (df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]).days
        print(f"  {len(df)} funding prints over {span} days -> {path}")
        print(f"  mean {df['funding_rate'].mean():+.6f}  "
              f"min {df['funding_rate'].min():+.6f}  "
              f"max {df['funding_rate'].max():+.6f}")


if __name__ == "__main__":
    main()

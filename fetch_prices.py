"""
fetch_prices.py — Pull full 1h OHLCV history from Binance spot via ccxt.

Covers 2017–present (~60k rows per symbol, ~6 MB CSV). This is the companion
to fetch_funding.py — without it, funding_backtest.py silently truncates to
yfinance's 730-day cap and misses May 2021, LUNA May 2022, and FTX Nov 2022,
which are precisely the events that generate the deepest negative funding prints.

Usage:
    python fetch_prices.py                    # BTC + ETH, full history
    python fetch_prices.py --symbols BTC/USDT

Output: data/prices/{btc,eth}_1h.csv
Columns: timestamp (UTC), Open, High, Low, Close, Volume
"""

import argparse
import os
import time

import ccxt
import pandas as pd

OUT_DIR        = os.path.join("data", "prices")
DEFAULT_SYMBOLS = ["BTC/USDT", "ETH/USDT"]
PAGE_LIMIT     = 1000
START_MS       = 1_502_928_000_000   # 2017-08-17, Binance spot launch


def fetch_full_ohlcv(exchange: ccxt.binance, symbol: str) -> pd.DataFrame:
    rows, since = [], START_MS
    while True:
        batch = exchange.fetch_ohlcv(symbol, timeframe="1h",
                                     since=since, limit=PAGE_LIMIT)
        if not batch:
            break
        rows.extend(batch)
        last_ts = batch[-1][0]
        if len(batch) < PAGE_LIMIT:
            break
        since = last_ts + 1
        time.sleep(exchange.rateLimit / 1000.0)

    df = pd.DataFrame(rows, columns=["timestamp", "Open", "High", "Low", "Close", "Volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    ex = ccxt.binance({"options": {"defaultType": "spot"}})

    for sym in args.symbols:
        short = sym.split("/")[0].lower()
        print(f"Fetching {sym} 1h history...")
        df = fetch_full_ohlcv(ex, sym)
        path = os.path.join(OUT_DIR, f"{short}_1h.csv")
        df.to_csv(path, index=False)
        span = (df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]).days
        print(f"  {len(df):,} bars over {span} days ({span//365:.1f} years) -> {path}")
        print(f"  first: {df['timestamp'].iloc[0].date()}  "
              f"last: {df['timestamp'].iloc[-1].date()}")


if __name__ == "__main__":
    main()

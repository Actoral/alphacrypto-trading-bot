"""
fetch_prices_coinbase.py — 1h OHLCV history from Coinbase via ccxt, the
connection this machine has already been using for weeks. US-accessible,
no API key needed for public candles.

Writes what the pipeline expects:
    data/prices/btc_1h.csv   [timestamp, Open, High, Low, Close, Volume, atr]
    data/prices/eth_1h.csv

Note on venues: funding comes from Binance perps (the signal), prices from
Coinbase spot (the tradable venue). That mismatch is a FEATURE for honesty —
any real paper trading would execute on a US-legal venue, so backtesting on
Coinbase prices matches reality better than Binance USDT pairs would.

Usage:
    python fetch_prices_coinbase.py
    python fetch_prices_coinbase.py --symbols BTC/USD
"""

import argparse
import os
import time

import ccxt
import pandas as pd

OUT_DIR = os.path.join("data", "prices")
DEFAULT_SYMBOLS = ["BTC/USD", "ETH/USD"]
TIMEFRAME = "1h"
START_MS = 1_567_296_000_000   # 2019-09-01, aligned with funding history
PAGE = 300                      # Coinbase caps candles per request


def add_atr(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"]  - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    df["atr"] = tr.rolling(period).mean()
    return df


def fetch_symbol(ex: ccxt.Exchange, symbol: str) -> pd.DataFrame:
    rows, since = [], START_MS
    one_hour_ms = 3_600_000
    while True:
        batch = ex.fetch_ohlcv(symbol, timeframe=TIMEFRAME, since=since, limit=PAGE)
        if not batch:
            break
        rows.extend(batch)
        last = batch[-1][0]
        if len(batch) < PAGE and last + one_hour_ms > ex.milliseconds() - one_hour_ms:
            break   # caught up to now
        since = last + one_hour_ms
        if len(rows) % 6000 < PAGE:
            print(f"  ...{len(rows):,} bars "
                  f"(at {pd.to_datetime(last, unit='ms', utc=True).date()})")
        time.sleep(ex.rateLimit / 1000.0)

    df = pd.DataFrame(rows, columns=["timestamp", "Open", "High", "Low", "Close", "Volume"])
    if df.empty:
        raise RuntimeError(f"No candles returned for {symbol}")
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    return add_atr(df)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    ex = ccxt.coinbase()

    for sym in args.symbols:
        short = sym.split("/")[0].lower()
        print(f"Fetching {sym} {TIMEFRAME} candles from Coinbase "
              f"(paginates ~57k bars, expect a few minutes)...")
        df = fetch_symbol(ex, sym)
        path = os.path.join(OUT_DIR, f"{short}_1h.csv")
        df.to_csv(path, index=False)
        print(f"  {len(df):,} bars  "
              f"{df['timestamp'].iloc[0].date()} -> {df['timestamp'].iloc[-1].date()}"
              f"  -> {path}\n")


if __name__ == "__main__":
    main()

"""
fetch_prices_okx.py — 1h OHLCV history from OKX spot via ccxt.

Writes data/prices/btc_okx_1h.csv and data/prices/eth_okx_1h.csv with the
same column format as fetch_prices_coinbase.py:
    [timestamp, Open, High, Low, Close, Volume, atr]

Usage:
    python fetch_prices_okx.py
    python fetch_prices_okx.py --symbols BTC/USDT
"""

import argparse
import os
import time

import ccxt
import pandas as pd

OUT_DIR         = os.path.join("data", "prices")
DEFAULT_SYMBOLS = ["BTC/USDT", "ETH/USDT"]
TIMEFRAME       = "1h"
START_MS        = 1_567_296_000_000   # 2019-09-01
PAGE            = 100                  # OKX limit per request


def add_atr(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    prev_close = df["Close"].shift(1)
    tr = pd.concat([
        df["High"] - df["Low"],
        (df["High"] - prev_close).abs(),
        (df["Low"]  - prev_close).abs(),
    ], axis=1).max(axis=1)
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
            break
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
    ex = ccxt.okx()

    for sym in args.symbols:
        short = sym.split("/")[0].lower()
        print(f"Fetching {sym} {TIMEFRAME} candles from OKX "
              f"(paginates ~57k bars, expect a few minutes)...")
        df = fetch_symbol(ex, sym)
        path = os.path.join(OUT_DIR, f"{short}_okx_1h.csv")
        df.to_csv(path, index=False)
        print(f"  {len(df):,} bars  "
              f"{df['timestamp'].iloc[0].date()} -> {df['timestamp'].iloc[-1].date()}"
              f"  -> {path}\n")


if __name__ == "__main__":
    main()

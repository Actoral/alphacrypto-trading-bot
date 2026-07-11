"""
fetch_funding_vision.py — Funding history from Binance's public data dumps
(data.binance.vision), which is a static file server separate from the
geo-blocked trading API.

Downloads monthly fundingRate zips for BTCUSDT/ETHUSDT perps, assembles them,
and writes the SAME CSVs the pipeline already expects:
    data/funding/btc_funding.csv   [timestamp, funding_rate]
    data/funding/eth_funding.csv

Nothing downstream changes.

Usage:
    python fetch_funding_vision.py
    python fetch_funding_vision.py --symbols BTCUSDT
"""

import argparse
import io
import os
import zipfile
from datetime import date

import pandas as pd
import requests

BASE = "https://data.binance.vision/data/futures/um/monthly/fundingRate"
OUT_DIR = os.path.join("data", "funding")
START = (2019, 9)  # BTCUSDT perp launch month
DEFAULT_SYMBOLS = ["BTCUSDT", "ETHUSDT"]


def month_range(start=START):
    y, m = start
    today = date.today()
    while (y, m) <= (today.year, today.month):
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def parse_funding_csv(raw: bytes) -> pd.DataFrame:
    """Vision funding CSVs are typically [calc_time, funding_interval_hours,
    last_funding_rate], sometimes with a header row, occasionally without.
    Parse defensively: first column = epoch-ms timestamp, last = rate."""
    df = pd.read_csv(io.BytesIO(raw), header=None)
    # Drop a header row if the first cell isn't numeric
    if not str(df.iloc[0, 0]).strip().replace(".", "", 1).isdigit():
        df = df.iloc[1:].reset_index(drop=True)
    ts = pd.to_numeric(df.iloc[:, 0], errors="coerce")
    rate = pd.to_numeric(df.iloc[:, -1], errors="coerce")
    out = pd.DataFrame({"timestamp": ts, "funding_rate": rate}).dropna()
    out["timestamp"] = pd.to_datetime(out["timestamp"], unit="ms", utc=True)
    return out


def fetch_symbol(symbol: str) -> pd.DataFrame:
    frames, missing = [], []
    for y, m in month_range():
        url = f"{BASE}/{symbol}/{symbol}-fundingRate-{y}-{m:02d}.zip"
        r = requests.get(url, timeout=30)
        if r.status_code == 404:
            missing.append(f"{y}-{m:02d}")  # early months can be absent
            continue
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            raw = z.read(z.namelist()[0])
        frames.append(parse_funding_csv(raw))
        print(f"  {symbol} {y}-{m:02d}: {len(frames[-1])} prints")

    if not frames:
        raise RuntimeError(
            f"No funding data retrieved for {symbol}. If every request "
            "failed (not 404s), data.binance.vision may also be blocked "
            "from this network — fall back to a US-accessible source "
            "(e.g. Coinalyze) for the funding series."
        )
    if missing:
        print(f"  note: {len(missing)} months returned 404 "
              f"(earliest gaps are normal): {', '.join(missing[:6])}...")

    df = (
        pd.concat(frames)
        .drop_duplicates("timestamp")
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    for sym in args.symbols:
        short = sym.replace("USDT", "").lower()
        print(f"Fetching {sym} funding from Binance Vision...")
        df = fetch_symbol(sym)
        path = os.path.join(OUT_DIR, f"{short}_funding.csv")
        df.to_csv(path, index=False)
        span = (df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]).days
        print(f"  {len(df)} prints over {span} days -> {path}")
        print(f"  mean {df['funding_rate'].mean():+.6f}  "
              f"min {df['funding_rate'].min():+.6f}  "
              f"max {df['funding_rate'].max():+.6f}\n")


if __name__ == "__main__":
    main()

"""
funding_features.py — Turn raw funding prints into the pre-registered signal.

Features (all backward-looking, no lookahead):
- funding_rate: the raw 8h print, forward-filled onto the 1h bar grid
- funding_z: 30-day rolling z-score of the funding rate (90 prints @ 8h)
- extreme_neg: funding_z <= threshold (the ONLY entry condition in round one)

Alignment rule (this is where lookahead bugs live, so it's explicit):
A funding print at time T becomes visible at T. When merged onto 1h bars with
merge_asof(direction="backward"), bar B sees only prints at or before B's open.
The entry then fires at the NEXT bar's open, consistent with the framework.

Usage:
    from funding_features import build_funding_features, entry_signal
    feats = build_funding_features(bars_1h, funding_df)
    sig = entry_signal(feats, z_threshold=-2.0)   # feed to simulate_long_only
"""

import numpy as np
import pandas as pd

ROLL_WINDOW_PRINTS = 90   # 30 days of 8h prints
MIN_PRINTS = 60           # require 20 days of history before z is valid


def build_funding_features(bars: pd.DataFrame, funding: pd.DataFrame) -> pd.DataFrame:
    """bars: 1h OHLCV+atr indexed by UTC DatetimeIndex (or with 'timestamp' col).
    funding: output of fetch_funding.py (timestamp, funding_rate).
    Returns bars with funding_rate / funding_z columns added."""
    bars = bars.copy()
    if "timestamp" in bars.columns:
        bars["timestamp"] = pd.to_datetime(bars["timestamp"], utc=True)
        bars = bars.set_index("timestamp")
    bars = bars.sort_index()

    f = funding.copy()
    f["timestamp"] = pd.to_datetime(f["timestamp"], utc=True)
    f = f.sort_values("timestamp")

    # z-score over the funding series itself (not the bar grid) so the window
    # is a fixed number of PRINTS, i.e. fixed calendar time
    roll = f["funding_rate"].rolling(ROLL_WINDOW_PRINTS, min_periods=MIN_PRINTS)
    mu, sd = roll.mean(), roll.std()
    # Shift(1): the z-score visible at print T uses prints strictly BEFORE T,
    # so the current extreme print is judged against past context only.
    f["funding_z"] = ((f["funding_rate"] - mu.shift(1)) / sd.shift(1)).replace(
        [np.inf, -np.inf], np.nan
    )

    merged = pd.merge_asof(
        bars.reset_index().rename(columns={"index": "timestamp"}),
        f[["timestamp", "funding_rate", "funding_z"]],
        on="timestamp",
        direction="backward",   # bar sees only past prints
    ).set_index("timestamp")
    return merged


def entry_signal(feats: pd.DataFrame, z_threshold: float = -2.0) -> pd.Series:
    """True on the first bar where an extreme-negative funding print becomes
    visible. Edge-triggered (new extreme, not still-extreme) so one funding
    event produces one entry, not eight hours of them."""
    z = feats["funding_z"]
    extreme = z <= z_threshold
    fresh = extreme & ~extreme.shift(1, fill_value=False)
    return fresh.fillna(False)


if __name__ == "__main__":
    print(__doc__)

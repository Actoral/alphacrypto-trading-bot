"""
basis_features.py — Build the OKX–Coinbase basis series and rolling z-score.

Convention (matches fetch output and user spec):
    basis = (cb_close - okx_close) / okx_close
    Negative when OKX at premium (OKX > CB) — that is the signal zone.
    Entry thresholds are therefore negative: -1.0 / -1.5 / -2.0.

Note vs pre-registration:
  - Pre-reg wrote basis as (okx - cb)/cb with positive thresholds.
    This is an identical sign flip — economically the same. Pre-reg should be
    amended to clarify the sign convention before backtest runs.
  - Pre-reg specified 24h rolling window (24 prints). User amended to 30-day
    convention for consistency with H2. At 1h resolution: 30d × 24h = 720 prints.
    Pre-reg window section must be updated before backtest runs.

Run as script for smoke tests against synthetic data:
    python basis_features.py
"""

import numpy as np
import pandas as pd

ROLL_WINDOW = 720    # 30 days at 1h resolution
MIN_PRINTS  = 480    # require 20 days of history before z-score is trusted


def load_and_align(cb_path: str, okx_path: str) -> pd.DataFrame:
    """Load Coinbase and OKX 1h CSVs, align on UTC timestamp."""
    cb  = pd.read_csv(cb_path)
    okx = pd.read_csv(okx_path)

    cb["timestamp"]  = pd.to_datetime(cb["timestamp"],  utc=True)
    okx["timestamp"] = pd.to_datetime(okx["timestamp"], utc=True)

    cb  = cb.set_index("timestamp").sort_index()
    okx = okx.set_index("timestamp").sort_index()

    merged = pd.merge_asof(
        cb[["Open", "High", "Low", "Close", "Volume", "atr"]].rename(
            columns=lambda c: f"cb_{c.lower()}"
        ),
        okx[["Close"]].rename(columns={"Close": "okx_close"}),
        left_index=True,
        right_index=True,
        direction="backward",
        tolerance=pd.Timedelta("5min"),   # reject joins > 5 min apart
    )
    # Drop bars where OKX had no matching print (gap in feed)
    merged = merged.dropna(subset=["okx_close"])
    return merged


def build_basis_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add basis and rolling z-score to the aligned DataFrame."""
    out = df.copy()
    out["basis"] = (out["cb_close"] - out["okx_close"]) / out["okx_close"]

    roll = out["basis"].rolling(ROLL_WINDOW, min_periods=MIN_PRINTS)
    # shift(1): each bar judged against prior context only — no lookahead
    out["basis_z"] = ((out["basis"] - roll.mean()) / roll.std()).shift(1)
    return out


def entry_signal(feats: pd.DataFrame, z_threshold: float = -1.5) -> pd.Series:
    """
    Edge-triggered long signal: z-score crosses BELOW threshold (OKX premium event).
    z_threshold should be negative, e.g. -1.5.
    Returns True only on the first bar of a new crossing — one entry per event.
    """
    z       = feats["basis_z"]
    extreme = z <= z_threshold
    fresh   = extreme & ~extreme.shift(1, fill_value=False)
    return fresh.fillna(False)


# ── Smoke tests ───────────────────────────────────────────────────────────────

def _smoke_test() -> None:
    print("basis_features smoke tests")
    print("=" * 50)

    n   = 1500
    rng = np.random.default_rng(42)
    idx = pd.date_range("2022-01-01", periods=n, freq="1h", tz="UTC")

    cb_price  = 40_000 + rng.normal(0, 15, n).cumsum()
    okx_price = cb_price.copy()

    # Inject OKX premium event at bar 900 (okx > cb → basis goes negative)
    event_start, event_end = 900, 920
    okx_price[event_start:event_end] = cb_price[event_start:event_end] * 1.008

    df = pd.DataFrame({
        "cb_close":  cb_price,
        "cb_open":   cb_price * 0.9995,
        "cb_high":   cb_price * 1.001,
        "cb_low":    cb_price * 0.999,
        "cb_volume": np.ones(n) * 200,
        "cb_atr":    np.ones(n) * 60,
        "okx_close": okx_price,
    }, index=idx)

    feats = build_basis_features(df)

    # 1. Basis negative during OKX premium event
    event_basis = feats["basis"].iloc[event_start:event_end]
    assert (event_basis < 0).all(), "FAIL: basis should be negative when OKX > CB"
    print(f"  PASS  basis negative during OKX premium  "
          f"(min={event_basis.min():.6f})")

    # 2. Z-score is negative and finite during event (with 1-bar shift)
    event_z = feats["basis_z"].iloc[event_start + 1 : event_end + 1].dropna()
    assert len(event_z) > 0 and (event_z < 0).any(), \
        "FAIL: z-score should go negative during OKX premium"
    print(f"  PASS  z-score negative during event  "
          f"(min={event_z.min():.4f})")

    # 3. No lookahead: z-score at bar T uses only data up to bar T-1
    # Verify by confirming z is NaN for first MIN_PRINTS bars
    assert feats["basis_z"].iloc[:MIN_PRINTS].isna().all(), \
        f"FAIL: z-score should be NaN for first {MIN_PRINTS} bars"
    print(f"  PASS  z-score NaN until bar {MIN_PRINTS} (window not filled)")

    # 4. Edge-trigger fires once at crossing, not on every bar above threshold
    sigs = entry_signal(feats, z_threshold=-1.5)
    # In the event window the z must cross -1.5 at most once
    sigs_in_event = sigs.iloc[event_start:event_end + 10]
    assert sigs_in_event.sum() <= 1, \
        f"FAIL: edge-trigger should fire at most once per event, got {sigs_in_event.sum()}"
    print(f"  PASS  edge-trigger fires {sigs_in_event.sum()}× in event window "
          f"(total across full series: {sigs.sum()})")

    # 5. No signal fires in the flat baseline before the event
    sigs_before = sigs.iloc[MIN_PRINTS:event_start]
    print(f"  INFO  {sigs_before.sum()} signal(s) in baseline "
          f"(expect ~0 with flat synthetic data)")

    # 6. merge_asof tolerance: rows with no OKX match within 5 min are dropped
    # (tested implicitly by load_and_align; hard to unit-test without file I/O)
    print(f"  INFO  tolerance gate (5 min) enforced in load_and_align")

    print()
    print("All smoke tests passed.")


if __name__ == "__main__":
    _smoke_test()

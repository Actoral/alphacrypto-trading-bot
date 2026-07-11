"""
dvol_features.py — Align Coinbase 1h with Deribit DVOL and build z-score.

Signal zone: high DVOL z-score (options fear). Thresholds are positive:
    +1.5 / +2.0 / +2.5

Pre-registration: hypothesis4_preregistration.md

    python dvol_features.py   # synthetic smoke tests
"""

import numpy as np
import pandas as pd

ROLL_WINDOW = 720    # 30 days at 1h
MIN_PRINTS  = 480    # 20 days before z is trusted


def load_and_align(cb_path: str, dvol_path: str) -> pd.DataFrame:
    """Load Coinbase 1h + DVOL 1h, align on UTC timestamp."""
    cb   = pd.read_csv(cb_path)
    dvol = pd.read_csv(dvol_path)

    cb["timestamp"]   = pd.to_datetime(cb["timestamp"], utc=True)
    dvol["timestamp"] = pd.to_datetime(dvol["timestamp"], utc=True)

    cb   = cb.set_index("timestamp").sort_index()
    dvol = dvol.set_index("timestamp").sort_index()

    merged = pd.merge_asof(
        cb[["Open", "High", "Low", "Close", "Volume", "atr"]].rename(
            columns=lambda c: f"cb_{c.lower()}"
        ),
        dvol[["close"]].rename(columns={"close": "dvol"}),
        left_index=True,
        right_index=True,
        direction="backward",
        tolerance=pd.Timedelta("5min"),
    )
    merged = merged.dropna(subset=["dvol"])
    return merged


def build_dvol_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add rolling DVOL z-score (shift(1) = no lookahead)."""
    out = df.copy()
    roll = out["dvol"].rolling(ROLL_WINDOW, min_periods=MIN_PRINTS)
    out["dvol_z"] = ((out["dvol"] - roll.mean()) / roll.std()).shift(1)
    return out


def entry_signal(feats: pd.DataFrame, z_threshold: float = 2.0) -> pd.Series:
    """
    Edge-triggered long: z crosses ABOVE threshold (fear extreme).
    z_threshold is positive, e.g. 2.0.
    """
    z       = feats["dvol_z"]
    extreme = z >= z_threshold
    fresh   = extreme & ~extreme.shift(1, fill_value=False)
    return fresh.fillna(False)


def _smoke_test() -> None:
    print("dvol_features smoke tests")
    print("=" * 50)

    n   = 1500
    rng = np.random.default_rng(42)
    idx = pd.date_range("2022-01-01", periods=n, freq="1h", tz="UTC")

    dvol = 40 + rng.normal(0, 0.5, n).cumsum() * 0
    dvol = np.full(n, 40.0)
    # inject fear spike
    event_start, event_end = 900, 930
    dvol[event_start:event_end] = 90.0

    price = 40_000 + rng.normal(0, 20, n).cumsum()
    df = pd.DataFrame({
        "cb_close":  price,
        "cb_open":   price * 0.9995,
        "cb_high":   price * 1.001,
        "cb_low":    price * 0.999,
        "cb_volume": np.ones(n) * 200,
        "cb_atr":    np.ones(n) * 60,
        "dvol":      dvol,
    }, index=idx)

    feats = build_dvol_features(df)

    assert feats["dvol_z"].iloc[:MIN_PRINTS].isna().all()
    print(f"  PASS  dvol_z NaN until bar {MIN_PRINTS}")

    event_z = feats["dvol_z"].iloc[event_start + 1 : event_end + 1].dropna()
    assert len(event_z) > 0 and (event_z > 0).any(), "FAIL: z should rise on spike"
    print(f"  PASS  z elevated during spike  (max={event_z.max():.2f})")

    sigs = entry_signal(feats, z_threshold=2.0)
    in_event = sigs.iloc[event_start:event_end + 5]
    assert in_event.sum() <= 1, f"FAIL: edge-trigger once, got {in_event.sum()}"
    print(f"  PASS  edge-trigger {in_event.sum()}× in spike window "
          f"(total series: {sigs.sum()})")

    print()
    print("All smoke tests passed.")


if __name__ == "__main__":
    _smoke_test()

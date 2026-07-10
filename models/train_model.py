"""
Train a LightGBM classifier on BTC-USD + ETH-USD + GC=F (5m bars).
Label: 1 if next-6-bar (30min) return > 0.2%, else 0.
Uses DataPipeline and ML_FEATURE_COLS from quant_engine to guarantee
feature names and computation match the live inference path exactly.

Usage:
    python models/train_model.py
"""

import os
import sys
import pickle
import warnings

import numpy as np
import pandas as pd
import yfinance as yf
from lightgbm import LGBMClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import roc_auc_score, classification_report
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

warnings.filterwarnings("ignore")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from quant_engine import DataPipeline, ML_FEATURE_COLS

SYMBOLS = ["BTC-USD", "ETH-USD"]
TIMEFRAME = "5m"
FORWARD_BARS = 6        # 6 x 5m = 30-minute forward return
RETURN_THRESHOLD = 0.005
ARTIFACTS_DIR = os.path.join(os.path.dirname(__file__), "..", "artifacts")

_pipeline = DataPipeline()


def fetch_and_engineer(symbol: str) -> pd.DataFrame:
    df = _pipeline.fetch(symbol, period="60d", interval=TIMEFRAME)
    if df.empty:
        return df
    df = _pipeline.engineer_features(df)
    # Add forward-return label (not part of live features)
    fwd = df['Close'].pct_change(FORWARD_BARS).shift(-FORWARD_BARS)
    df["label"] = (fwd > RETURN_THRESHOLD).astype(int)
    return df.dropna()


def build_dataset():
    frames = []
    for sym in SYMBOLS:
        print(f"  Fetching {sym}...")
        df = fetch_and_engineer(sym)
        if df.empty:
            print(f"  WARNING: no data for {sym}, skipping")
            continue
        frames.append(df)
    combined = pd.concat(frames).sort_index()
    missing = [c for c in ML_FEATURE_COLS if c not in combined.columns]
    if missing:
        raise ValueError(f"Missing ML features in training data: {missing}")
    X = combined[ML_FEATURE_COLS].values
    y = combined["label"].values
    return X, y


def train(X: np.ndarray, y: np.ndarray) -> Pipeline:
    tscv = TimeSeriesSplit(n_splits=5)
    aucs = []

    model = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", LGBMClassifier(
            n_estimators=300,
            max_depth=5,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            min_child_samples=20,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1,
            verbose=-1,
        )),
    ])

    for fold, (train_idx, val_idx) in enumerate(tscv.split(X)):
        model.fit(X[train_idx], y[train_idx])
        probs = model.predict_proba(X[val_idx])[:, 1]
        auc = roc_auc_score(y[val_idx], probs)
        aucs.append(auc)
        print(f"  Fold {fold+1}: AUC={auc:.4f}")

    print(f"\n  Mean AUC: {np.mean(aucs):.4f} (+/- {np.std(aucs):.4f})")

    model.fit(X, y)
    preds = model.predict(X)
    print("\n  Final model (train set):")
    print(classification_report(y, preds, target_names=["hold", "buy"], zero_division=0))
    return model


def main():
    print("=" * 50)
    print("  TRAINING MODEL v1  [SCALPER]")
    print(f"  Symbols : {SYMBOLS}")
    print(f"  Timeframe: {TIMEFRAME} | fwd {FORWARD_BARS} bars ({FORWARD_BARS*5}min) > {RETURN_THRESHOLD*100:.1f}%")
    print(f"  Features : {ML_FEATURE_COLS}")
    print("=" * 50)

    print("\n[1/3] Fetching & engineering features...")
    X, y = build_dataset()
    print(f"  Dataset: {len(X)} rows | {len(ML_FEATURE_COLS)} features | buy rate: {y.mean():.1%}")

    print("\n[2/3] Training LightGBM with time-series CV...")
    model = train(X, y)

    print("\n[3/3] Saving model...")
    os.makedirs(ARTIFACTS_DIR, exist_ok=True)
    out_path = os.path.join(ARTIFACTS_DIR, "model_v1.pkl")
    with open(out_path, "wb") as f:
        pickle.dump(model, f)
    print(f"  Saved -> {out_path}")
    print("\nDone.")


if __name__ == "__main__":
    main()

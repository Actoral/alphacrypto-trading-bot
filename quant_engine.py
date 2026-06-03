"""
Institutional-Grade Quant Engine — Improved Version
"""

import logging
import numpy as np
import pandas as pd
import yfinance as yf
import ta
from xgboost import XGBClassifier
from pathlib import Path
import joblib

logging.basicConfig(level=logging.INFO, format="%(message)s")

def main():
    print("=" * 70)
    print("🚀 CRYPTO QUANT ENGINE - IMPROVED VERSION")
    print("=" * 70)

    print("📥 Downloading BTC 1h data...")
    raw = yf.download("BTC-USD", period="730d", interval="1h", progress=False)
    
    df = raw[['Close', 'High', 'Low', 'Volume']].copy()
    df.columns = ['close', 'high', 'low', 'volume']
    df = df.dropna()

    print(f"✅ Loaded {len(df):,} bars")

    # Features
    df['log_ret'] = np.log(df['close'] / df['close'].shift(1))
    df['rsi'] = ta.momentum.RSIIndicator(df['close'], window=14).rsi()
    df['macd'] = ta.trend.MACD(df['close']).macd_diff()
    df['bb_width'] = ta.volatility.BollingerBands(df['close']).bollinger_wband()
    df = df.dropna()

    # Target
    df['target'] = (df['close'].shift(-24) > df['close'] * 1.035).astype(int)

    print(f"Positive target rate: {df['target'].mean():.2%} ({df['target'].sum()} labels)")

    # Train Model
    X = df[['rsi', 'macd', 'bb_width', 'log_ret']].values
    y = df['target'].values

    model = XGBClassifier(
        n_estimators=300,
        max_depth=6,
        learning_rate=0.08,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        eval_metric='auc'
    )
    model.fit(X, y)

    probs = model.predict_proba(X)[:, 1]

    # Signals
    threshold = 0.42
    num_signals = (probs >= threshold).sum()

    print(f"🎯 Mean probability: {probs.mean():.4f}")
    print(f"🚨 Trading signals generated: {num_signals} (threshold = {threshold})")

    if num_signals > 20:
        print("✅ GOOD: Solid number of signals!")
    elif num_signals > 5:
        print("⚠️ Moderate signals")
    else:
        print("⚠️ Low signals")

    # Save
    Path("artifacts").mkdir(exist_ok=True)
    joblib.dump(model, "artifacts/model_v1.pkl")
    print("💾 Model saved to artifacts/model_v1.pkl")
    print("=" * 70)

if __name__ == "__main__":
    main()

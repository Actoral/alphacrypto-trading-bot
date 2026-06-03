import os
from dotenv import load_dotenv
import ccxt
import joblib
import numpy as np
import yfinance as yf
import ta
from datetime import datetime
import time

load_dotenv()

API_KEY = os.getenv("COINBASE_API_KEY")
API_SECRET = os.getenv("COINBASE_API_SECRET")
PASSPHRASE = os.getenv("COINBASE_PASSPHRASE")

model = joblib.load("artifacts/model_v1.pkl")
print("✅ Model loaded")

exchange = ccxt.coinbase({'apiKey': API_KEY, 'secret': API_SECRET, 'password': PASSPHRASE})
print("✅ Connected to Coinbase")

def get_signal():
    raw = yf.download("BTC-USD", period="7d", interval="1h", progress=False)
    df = raw[['Close']].copy()
    df.columns = ['close']
    df['log_ret'] = np.log(df['close'] / df['close'].shift(1))
    df['rsi'] = ta.momentum.RSIIndicator(df['close'], window=14).rsi()
    df['macd'] = ta.trend.MACD(df['close']).macd_diff()
    df['bb_width'] = ta.volatility.BollingerBands(df['close']).bollinger_wband()
    df = df.dropna().iloc[-1:]
    features = df[['rsi', 'macd', 'bb_width', 'log_ret']].values
    prob = model.predict_proba(features)[0][1]
    return "BUY" if prob >= 0.45 else "HOLD", prob

print("\n" + "="*50)
print("🚀 LIVE TRADER CONNECTED TO COINBASE")
print("="*50 + "\n")

iteration = 0
while True:
    iteration += 1
    signal, prob = get_signal()
    print(f"[{datetime.now().strftime('%H:%M')}] Signal: {signal} ({prob:.2%})")
    if signal == "BUY":
        print("   🟢 Ready to trade!")
    time.sleep(3600)

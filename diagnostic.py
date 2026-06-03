import os
import pickle
import pandas as pd

print("=" * 60)
print("DIAGNOSTIC: crypto_quant_system setup")
print("=" * 60)

print(f"
Working dir: {os.getcwd()}")
files = os.listdir(".")
print(f"Files: {len(files)}")
for f in sorted(files)[:20]:
    print(f"  - {f}")

print("
--- Model ---")
mp = "artifacts/model_v1.pkl"
if os.path.exists(mp):
    print(f"OK: {mp}")
    with open(mp, "rb") as fh:
        model = pickle.load(fh)
    print(f"   Type: {type(model).__name__}")
else:
    print(f"MISSING: {mp}")

print("
--- Data ---")
dp = "data/btc_1h.csv"
if os.path.exists(dp):
    print(f"OK: {dp}")
    df = pd.read_csv(dp)
    print(f"   Shape: {df.shape}")
    print(f"   Columns: {list(df.columns)[:10]}")
    if "close" in df.columns:
        print(f"   Last close: {df['close'].iloc[-1]}")
else:
    print(f"MISSING: {dp}")

print("
--- Modules ---")
for mod in ["pandas", "numpy", "sklearn", "requests"]:
    try:
        __import__(mod)
        print(f"OK: {mod}")
    except ImportError:
        print(f"MISSING: {mod}")

print("
" + "=" * 60)
print("Done")
print("=" * 60)

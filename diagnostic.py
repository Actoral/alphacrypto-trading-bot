"""
System health check for the crypto quant system.
Run before starting the engine to catch config/dependency issues early.

Usage:
    python diagnostic.py
"""

import os
import sys
import socket
import pickle

PASS = "\033[32m PASS\033[0m"
FAIL = "\033[31m FAIL\033[0m"
WARN = "\033[33m WARN\033[0m"

failures = 0


def check(label: str, ok: bool, detail: str = "", warn_only: bool = False):
    global failures
    status = PASS if ok else (WARN if warn_only else FAIL)
    print(f"  [{status}] {label}" + (f"  — {detail}" if detail else ""))
    if not ok and not warn_only:
        failures += 1


def section(title: str):
    print(f"\n{title}")
    print("-" * len(title))


# ── Config ──────────────────────────────────────────────────────────────────
section("Config")
try:
    import yaml
    cfg_path = os.path.join(os.path.dirname(__file__), "config", "config.yaml")
    if os.path.exists(cfg_path):
        with open(cfg_path) as f:
            cfg = yaml.safe_load(f)
        check("config/config.yaml loads", True, f"mode={cfg.get('mode')}, symbols={cfg.get('symbols')}")
    else:
        check("config/config.yaml exists", False, "file not found — using hardcoded defaults", warn_only=True)
except Exception as e:
    check("config/config.yaml loads", False, str(e))

try:
    from dotenv import load_dotenv
    load_dotenv()
    has_bin_key    = bool(os.getenv("BINANCE_API_KEY"))
    has_bin_secret = bool(os.getenv("BINANCE_SECRET_KEY"))
    check("Binance API key present",    has_bin_key,    "BINANCE_API_KEY found" if has_bin_key else "Missing in .env",    warn_only=True)
    check("Binance secret key present", has_bin_secret, "BINANCE_SECRET_KEY found" if has_bin_secret else "Missing in .env", warn_only=True)
except Exception as e:
    check(".env loads", False, str(e), warn_only=True)

# ── Python dependencies ──────────────────────────────────────────────────────
section("Python Dependencies")
REQUIRED = ["numpy", "pandas", "yfinance", "ta", "lightgbm", "sklearn",
            "hmmlearn", "ccxt", "fastapi", "uvicorn", "prometheus_client", "yaml"]
for pkg in REQUIRED:
    try:
        __import__(pkg)
        check(pkg, True)
    except ImportError:
        check(pkg, False, "not installed — run: pip install -r requirements.txt")

# ── Data pipeline ────────────────────────────────────────────────────────────
section("Data Pipeline")
try:
    import yfinance as yf
    df = yf.download("BTC-USD", period="5d", interval="1h", progress=False)
    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    ok = not df.empty and len(df) > 10
    check("Fetch BTC-USD (yfinance)", ok, f"{len(df)} rows" if ok else "empty response")
except Exception as e:
    check("Fetch BTC-USD (yfinance)", False, str(e))

# ── ML model ─────────────────────────────────────────────────────────────────
section("ML Model")
model_path = os.path.join(os.path.dirname(__file__), "artifacts", "model_v1.pkl")
if os.path.exists(model_path):
    try:
        with open(model_path, "rb") as f:
            model = pickle.load(f)
        import numpy as np
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(__file__))
        from quant_engine import ML_FEATURE_COLS
        dummy = np.zeros((1, len(ML_FEATURE_COLS)))
        _ = model.predict_proba(dummy)
        check("artifacts/model_v1.pkl loads & predicts", True, f"{len(ML_FEATURE_COLS)} features")
    except Exception as e:
        check("artifacts/model_v1.pkl loads & predicts", False, str(e))
else:
    check("artifacts/model_v1.pkl exists", False,
          "run: python models/train_model.py", warn_only=True)

# ── Ports ────────────────────────────────────────────────────────────────────
section("Ports")
for port, name in [(8083, "Dashboard (FastAPI)"), (9090, "Prometheus metrics")]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        in_use = s.connect_ex(("127.0.0.1", port)) == 0
    check(f"Port {port} free ({name})", not in_use,
          "already in use — stop the existing process first" if in_use else "")

# ── Feature engineering sanity check ─────────────────────────────────────────
section("Feature Engineering")
try:
    from quant_engine import DataPipeline, ML_FEATURE_COLS
    import yfinance as yf
    dp = DataPipeline()
    raw = yf.download("BTC-USD", period="5d", interval="5m", progress=False)
    raw.columns = [c[0] if isinstance(c, tuple) else c for c in raw.columns]
    feat = dp.engineer_features(raw)
    missing_cols = [c for c in ML_FEATURE_COLS if c not in feat.columns]
    check("All ML_FEATURE_COLS present", not missing_cols,
          f"missing: {missing_cols}" if missing_cols else f"{len(ML_FEATURE_COLS)} features on {len(feat)} rows")
except Exception as e:
    check("Feature engineering", False, str(e))

# ── Summary ──────────────────────────────────────────────────────────────────
print()
if failures == 0:
    print("\033[32mAll checks passed. System ready.\033[0m")
else:
    print(f"\033[31m{failures} check(s) failed. Fix the issues above before starting.\033[0m")
    sys.exit(1)

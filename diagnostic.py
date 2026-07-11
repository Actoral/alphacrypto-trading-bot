"""
System health check for the crypto quant system.
Includes park-mode and data-freshness checks (non-alpha product).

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
ROOT = os.path.dirname(os.path.abspath(__file__))


def check(label: str, ok: bool, detail: str = "", warn_only: bool = False):
    global failures
    status = PASS if ok else (WARN if warn_only else FAIL)
    print(f"  [{status}] {label}" + (f"  — {detail}" if detail else ""))
    if not ok and not warn_only:
        failures += 1


def section(title: str):
    print(f"\n{title}")
    print("-" * len(title))


# ── Park mode ────────────────────────────────────────────────────────────────
section("Research Park")
memo = os.path.join(ROOT, "RESEARCH_MEMO.md")
check("RESEARCH_MEMO.md present", os.path.exists(memo), "canonical park write-up")
try:
    import yaml
    cfg_path = os.path.join(ROOT, "config", "config.yaml")
    with open(cfg_path) as f:
        cfg = yaml.safe_load(f)
    parked = bool(cfg.get("research_parked", False))
    trading = bool(cfg.get("enable_trading", True))
    check("research_parked true", parked, f"research_parked={parked}")
    check("enable_trading false", not trading,
          f"enable_trading={trading}" + ("" if not trading else " — DISABLE before any deploy"))
    check("config mode", True, f"mode={cfg.get('mode')}, symbols={cfg.get('symbols')}")
except Exception as e:
    check("config park flags", False, str(e))

try:
    from dotenv import load_dotenv
    load_dotenv()
    has_bin_key = bool(os.getenv("BINANCE_API_KEY"))
    has_bin_secret = bool(os.getenv("BINANCE_SECRET_KEY"))
    check("Binance API key present", has_bin_key,
          "found" if has_bin_key else "Missing in .env", warn_only=True)
    check("Binance secret key present", has_bin_secret,
          "found" if has_bin_secret else "Missing in .env", warn_only=True)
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

# ── Data freshness ───────────────────────────────────────────────────────────
section("Data Freshness")
try:
    from refresh_data import check_freshness
    ok, problems = check_freshness(verbose=False)
    if ok:
        check("research CSVs fresh", True, "all series within age limits")
    else:
        for p in problems[:6]:
            check("freshness", False, p, warn_only=True)
        check("research CSVs fresh", False,
              f"{len(problems)} issue(s) — python refresh_data.py --fetch",
              warn_only=True)
except Exception as e:
    check("freshness module", False, str(e), warn_only=True)

# ── Market state ─────────────────────────────────────────────────────────────
section("Market State")
ms_path = os.path.join(ROOT, "data", "market_state.json")
if os.path.exists(ms_path):
    import json
    try:
        with open(ms_path) as f:
            ms = json.load(f)
        check("data/market_state.json loads", True,
              f"checked_at={ms.get('checked_at', '?')[:19]}")
        check("market_state parked flag", ms.get("research_parked", False) is True,
              f"research_parked={ms.get('research_parked')}", warn_only=True)
    except Exception as e:
        check("data/market_state.json loads", False, str(e), warn_only=True)
else:
    check("data/market_state.json exists", False,
          "run: python market_state.py", warn_only=True)

# ── Data pipeline smoke ──────────────────────────────────────────────────────
section("Data Pipeline")
try:
    import yfinance as yf
    df = yf.download("BTC-USD", period="5d", interval="1h", progress=False)
    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    ok = not df.empty and len(df) > 10
    check("Fetch BTC-USD (yfinance)", ok, f"{len(df)} rows" if ok else "empty response",
          warn_only=True)
except Exception as e:
    check("Fetch BTC-USD (yfinance)", False, str(e), warn_only=True)

# ── ML model ─────────────────────────────────────────────────────────────────
section("ML Model")
model_path = os.path.join(ROOT, "artifacts", "model_v1.pkl")
if os.path.exists(model_path):
    try:
        with open(model_path, "rb") as f:
            model = pickle.load(f)
        import numpy as np
        sys.path.insert(0, ROOT)
        from quant_engine import ML_FEATURE_COLS
        dummy = np.zeros((1, len(ML_FEATURE_COLS)))
        _ = model.predict_proba(dummy)
        check("artifacts/model_v1.pkl loads & predicts", True,
              f"{len(ML_FEATURE_COLS)} features")
    except Exception as e:
        check("artifacts/model_v1.pkl loads & predicts", False, str(e), warn_only=True)
else:
    check("artifacts/model_v1.pkl exists", False,
          "run: python models/train_model.py", warn_only=True)

# ── Ports ────────────────────────────────────────────────────────────────────
section("Ports")
for port, name in [(8083, "Dashboard (FastAPI)"), (9090, "Prometheus metrics")]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        in_use = s.connect_ex(("127.0.0.1", port)) == 0
    check(f"Port {port} free ({name})", not in_use,
          "already in use — stop the existing process first" if in_use else "",
          warn_only=True)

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
          f"missing: {missing_cols}" if missing_cols else f"{len(ML_FEATURE_COLS)} features on {len(feat)} rows",
          warn_only=True)
except Exception as e:
    check("Feature engineering", False, str(e), warn_only=True)

# ── Trade readiness (paper path) ─────────────────────────────────────────────
section("Trade Readiness")
try:
    from trade_readiness import run_checks, summarize
    checks = run_checks(live_probe=False)
    summary = summarize(checks)
    check("paper_ready", summary["paper_ready"],
          "python trade_readiness.py for full venue probes" if summary["paper_ready"]
          else "fix FAIL items via python trade_readiness.py")
    check("live_ready", summary["live_ready"],
          f"venue={summary['venue']}", warn_only=True)
except Exception as e:
    check("trade_readiness", False, str(e), warn_only=True)

# ── Summary ──────────────────────────────────────────────────────────────────
print()
if failures == 0:
    print("\033[32mAll hard checks passed. Park mode / product ready.\033[0m")
    print("  Next: python market_state.py && python trade_readiness.py")
    print("  Paper: enable_trading true + mode paper + python main.py")
else:
    print(f"\033[31m{failures} hard check(s) failed. Fix before treating system as healthy.\033[0m")
    sys.exit(1)

"""
market_state.py — Unified market-state snapshot for the non-alpha product.

Reads local research CSVs (funding, DVOL, basis) and writes:
    data/market_state.json

Alerts are INFORMATIONAL ONLY — not trade signals (research parked).

Usage:
    python market_state.py
    python market_state.py --watch
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(ROOT, "data", "market_state.json")
ALERTS_LOG = os.path.join(ROOT, "alerts.log")
CFG_PATH = os.path.join(ROOT, "config", "config.yaml")

PATHS = {
    "BTC": {
        "funding": os.path.join(ROOT, "data", "funding", "btc_funding.csv"),
        "dvol": os.path.join(ROOT, "data", "dvol", "btc_dvol_1h.csv"),
        "cb": os.path.join(ROOT, "data", "prices", "btc_1h.csv"),
        "okx": os.path.join(ROOT, "data", "prices", "btc_okx_1h.csv"),
    },
    "ETH": {
        "funding": os.path.join(ROOT, "data", "funding", "eth_funding.csv"),
        "dvol": os.path.join(ROOT, "data", "dvol", "eth_dvol_1h.csv"),
        "cb": os.path.join(ROOT, "data", "prices", "eth_1h.csv"),
        "okx": os.path.join(ROOT, "data", "prices", "eth_okx_1h.csv"),
    },
}

FUNDING_ROLL = 90
FUNDING_MIN = 60
DVOL_ROLL = 720
DVOL_MIN = 480
BASIS_ROLL = 720
BASIS_MIN = 480
POLL_SECS = 8 * 3600


def _load_monitor_cfg() -> dict:
    defaults = {
        "funding_z_levels": [-1.5, -2.0, -2.5],
        "dvol_z_levels": [1.5, 2.0, 2.5],
        "basis_z_levels": [-1.0, -1.5, -2.0],
        "alert_prefix": "INFORMATIONAL ONLY — not a trade signal",
        "research_parked": True,
    }
    try:
        with open(CFG_PATH) as f:
            cfg = yaml.safe_load(f) or {}
        mon = cfg.get("monitor") or {}
        defaults["funding_z_levels"] = mon.get("funding_z_levels", defaults["funding_z_levels"])
        defaults["dvol_z_levels"] = mon.get("dvol_z_levels", defaults["dvol_z_levels"])
        defaults["basis_z_levels"] = mon.get("basis_z_levels", defaults["basis_z_levels"])
        defaults["alert_prefix"] = mon.get("alert_prefix", defaults["alert_prefix"])
        defaults["research_parked"] = bool(cfg.get("research_parked", True))
        defaults["enable_trading"] = bool(cfg.get("enable_trading", False))
        defaults["mode"] = cfg.get("mode", "paper")
    except Exception:
        defaults["enable_trading"] = False
        defaults["mode"] = "paper"
    return defaults


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _file_meta(path: str) -> dict:
    if not os.path.exists(path):
        return {"path": path, "exists": False, "mtime": None, "age_hours": None}
    mtime = datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc)
    age_h = (_now() - mtime).total_seconds() / 3600.0
    return {
        "path": os.path.relpath(path, ROOT),
        "exists": True,
        "mtime": mtime.isoformat(),
        "age_hours": round(age_h, 2),
    }


def _safe_float(x) -> float | None:
    try:
        if x is None or (isinstance(x, float) and np.isnan(x)):
            return None
        return float(x)
    except Exception:
        return None


def _log_alert(msg: str, prefix: str, dedup_key: str | None = None) -> None:
    ts = _now().strftime("%Y-%m-%d %H:%M UTC")
    line = f"[{ts}] {prefix} | {msg}"
    print(line)
    with open(ALERTS_LOG, "a") as f:
        f.write(line + "\n")
    try:
        from alert_notify import notify
        notify(f"{prefix} | {msg}", dedup_key=dedup_key)
    except Exception as e:
        print(f"  (notify skipped: {e})")


def _funding_snapshot(path: str) -> dict:
    meta = _file_meta(path)
    if not meta["exists"]:
        return {"error": "missing file", "file": meta}
    f = pd.read_csv(path)
    f["timestamp"] = pd.to_datetime(f["timestamp"], utc=True, format="mixed")
    f = f.sort_values("timestamp")
    rate = f["funding_rate"].astype(float)
    roll = rate.rolling(FUNDING_ROLL, min_periods=FUNDING_MIN)
    # match funding_features: z at print T uses prior context only
    z = ((rate - roll.mean().shift(1)) / roll.std().shift(1)).replace(
        [np.inf, -np.inf], np.nan
    )
    z_cur = _safe_float(z.iloc[-1])
    z_prev = _safe_float(z.iloc[-2]) if len(z) > 1 else None
    last_ts = f["timestamp"].iloc[-1]
    return {
        "file": meta,
        "last_print": last_ts.isoformat(),
        "rate": _safe_float(rate.iloc[-1]),
        "z": round(z_cur, 4) if z_cur is not None else None,
        "z_prev": round(z_prev, 4) if z_prev is not None else None,
        "n": int(len(f)),
    }


def _dvol_snapshot(path: str) -> dict:
    meta = _file_meta(path)
    if not meta["exists"]:
        return {"error": "missing file", "file": meta}
    d = pd.read_csv(path)
    d["timestamp"] = pd.to_datetime(d["timestamp"], utc=True)
    d = d.sort_values("timestamp")
    close = d["close"].astype(float)
    roll = close.rolling(DVOL_ROLL, min_periods=DVOL_MIN)
    z = ((close - roll.mean()) / roll.std()).shift(1)
    z_cur = _safe_float(z.iloc[-1])
    z_prev = _safe_float(z.iloc[-2]) if len(z) > 1 else None
    last_ts = d["timestamp"].iloc[-1]
    return {
        "file": meta,
        "last_print": last_ts.isoformat(),
        "level": _safe_float(close.iloc[-1]),
        "z": round(z_cur, 4) if z_cur is not None else None,
        "z_prev": round(z_prev, 4) if z_prev is not None else None,
        "n": int(len(d)),
    }


def _basis_snapshot(cb_path: str, okx_path: str) -> dict:
    cb_meta = _file_meta(cb_path)
    okx_meta = _file_meta(okx_path)
    if not cb_meta["exists"] or not okx_meta["exists"]:
        return {
            "error": "missing price file",
            "file_cb": cb_meta,
            "file_okx": okx_meta,
        }
    from basis_features import load_and_align, build_basis_features

    feats = build_basis_features(load_and_align(cb_path, okx_path))
    z = feats["basis_z"]
    z_cur = _safe_float(z.iloc[-1])
    z_prev = _safe_float(z.iloc[-2]) if len(z) > 1 else None
    last_ts = feats.index[-1]
    return {
        "file_cb": cb_meta,
        "file_okx": okx_meta,
        "last_print": last_ts.isoformat() if hasattr(last_ts, "isoformat") else str(last_ts),
        "basis": _safe_float(feats["basis"].iloc[-1]),
        "z": round(z_cur, 4) if z_cur is not None else None,
        "z_prev": round(z_prev, 4) if z_prev is not None else None,
        "n": int(len(feats)),
    }


def _crossings(z_cur, z_prev, levels: list, direction: str) -> list:
    """direction: 'below' for funding/basis, 'above' for dvol."""
    if z_cur is None or z_prev is None:
        return []
    hits = []
    if direction == "below":
        for level in sorted(levels):
            if z_cur <= level < z_prev:
                hits.append(level)
    else:
        for level in sorted(levels):
            if z_prev < level <= z_cur:
                hits.append(level)
    return hits


def build_state() -> dict:
    cfg = _load_monitor_cfg()
    prefix = cfg["alert_prefix"]
    symbols = {}

    for sym, paths in PATHS.items():
        entry = {"symbol": sym}
        try:
            entry["funding"] = _funding_snapshot(paths["funding"])
            for lv in _crossings(
                entry["funding"].get("z"),
                entry["funding"].get("z_prev"),
                cfg["funding_z_levels"],
                "below",
            ):
                _log_alert(
                    f"FUNDING {sym}: z crossed ≤{lv}  z={entry['funding'].get('z')}",
                    prefix,
                    dedup_key=f"funding|{sym}|{lv}",
                )
                entry.setdefault("alerts", []).append({"feed": "funding", "level": lv})
        except Exception as e:
            entry["funding"] = {"error": str(e)}

        try:
            entry["dvol"] = _dvol_snapshot(paths["dvol"])
            for lv in _crossings(
                entry["dvol"].get("z"),
                entry["dvol"].get("z_prev"),
                cfg["dvol_z_levels"],
                "above",
            ):
                _log_alert(
                    f"DVOL {sym}: z crossed ≥{lv}  z={entry['dvol'].get('z')}",
                    prefix,
                    dedup_key=f"dvol|{sym}|{lv}",
                )
                entry.setdefault("alerts", []).append({"feed": "dvol", "level": lv})
        except Exception as e:
            entry["dvol"] = {"error": str(e)}

        try:
            entry["basis"] = _basis_snapshot(paths["cb"], paths["okx"])
            for lv in _crossings(
                entry["basis"].get("z"),
                entry["basis"].get("z_prev"),
                cfg["basis_z_levels"],
                "below",
            ):
                _log_alert(
                    f"BASIS {sym}: z crossed ≤{lv}  z={entry['basis'].get('z')}",
                    prefix,
                    dedup_key=f"basis|{sym}|{lv}",
                )
                entry.setdefault("alerts", []).append({"feed": "basis", "level": lv})
        except Exception as e:
            entry["basis"] = {"error": str(e)}

        symbols[sym] = entry

    state = {
        "schema_version": 1,
        "checked_at": _now().isoformat(),
        "research_parked": cfg["research_parked"],
        "enable_trading": cfg["enable_trading"],
        "mode": cfg["mode"],
        "disclaimer": cfg["alert_prefix"],
        "memo": "RESEARCH_MEMO.md",
        "symbols": symbols,
    }
    return state


def write_state(state: dict) -> str:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2)
    return STATE_PATH


def print_summary(state: dict) -> None:
    print("=" * 64)
    print("  MARKET STATE  |  RESEARCH PARKED — informational only")
    print(f"  checked_at: {state['checked_at']}")
    print(f"  enable_trading: {state['enable_trading']}  mode: {state['mode']}")
    print("=" * 64)
    for sym, block in state["symbols"].items():
        print(f"\n  ── {sym} ──")
        for feed in ("funding", "dvol", "basis"):
            b = block.get(feed) or {}
            if "error" in b:
                print(f"    {feed:8s} ERROR {b['error']}")
                continue
            z = b.get("z")
            z_s = f"{z:+.2f}" if z is not None else "n/a"
            extra = b.get("rate", b.get("level", b.get("basis")))
            extra_s = f"{extra}" if extra is not None else ""
            print(f"    {feed:8s} z={z_s:>8}  last={str(b.get('last_print', ''))[:19]}  {extra_s}")
    print(f"\n  wrote {STATE_PATH}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true")
    args = ap.parse_args()

    state = build_state()
    write_state(state)
    print_summary(state)

    if args.watch:
        print(f"\nWatching every {POLL_SECS // 3600}h (Ctrl-C to stop)")
        while True:
            time.sleep(POLL_SECS)
            state = build_state()
            write_state(state)
            print_summary(state)


if __name__ == "__main__":
    main()

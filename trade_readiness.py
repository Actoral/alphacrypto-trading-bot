"""
trade_readiness.py — Everything needed to trade (checklist + optional paper smoke).

Does NOT enable live capital by default. Research remains parked until you unpark
AND set confirm_live_trading.

Usage:
    python trade_readiness.py              # full checklist
    python trade_readiness.py --paper-smoke  # one synthetic paper fill (enable_trading not required)
    python trade_readiness.py --json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass


@dataclass
class Check:
    id: str
    ok: bool
    required_for: str  # paper | live | both
    detail: str


def _load_cfg() -> dict:
    import yaml
    path = ROOT / "config" / "config.yaml"
    with open(path) as f:
        return yaml.safe_load(f) or {}


def _env_present(name: str) -> bool:
    v = os.getenv(name, "")
    return bool(v) and not v.lower().startswith("your") and len(v) >= 8


def run_checks(live_probe: bool = True) -> list[Check]:
    cfg = _load_cfg()
    trading = cfg.get("trading") or {}
    checks: list[Check] = []

    # ── Config / arming ─────────────────────────────────────────────────────
    mode = cfg.get("mode", "paper")
    enable = bool(cfg.get("enable_trading", False))
    parked = bool(cfg.get("research_parked", True))
    confirm = bool(trading.get("confirm_live_trading", False))
    allow_parked_live = bool(trading.get("allow_live_while_parked", False))
    venue = str(trading.get("venue", "paper")).lower()

    checks.append(Check(
        "config_loads", True, "both",
        f"mode={mode} venue={venue} enable_trading={enable} parked={parked}",
    ))
    checks.append(Check(
        "symbols", bool(cfg.get("symbols")), "both",
        f"symbols={cfg.get('symbols')}",
    ))
    checks.append(Check(
        "paper_balance", float(cfg.get("paper_balance", 0)) > 0, "paper",
        f"paper_balance={cfg.get('paper_balance')}",
    ))
    checks.append(Check(
        "risk_limits",
        float(cfg.get("max_daily_loss", 0)) > 0 and float(cfg.get("max_position_usd", 0)) > 0,
        "both",
        f"max_daily_loss={cfg.get('max_daily_loss')} max_position_usd={cfg.get('max_position_usd')}",
    ))
    checks.append(Check(
        "live_arming_safe_default",
        not (mode == "live" and enable and confirm and not parked),
        "live",
        "Live not fully armed (good default)" if not (mode == "live" and enable and confirm)
        else "LIVE FULLY ARMED — real capital at risk",
    ))
    if mode == "live":
        checks.append(Check(
            "live_not_blocked_by_park",
            (not parked) or allow_parked_live,
            "live",
            "research_parked blocks live" if parked and not allow_parked_live
            else "park override or unparked",
        ))
        checks.append(Check(
            "confirm_live_trading",
            confirm,
            "live",
            "set trading.confirm_live_trading: true to arm live",
        ))
        checks.append(Check(
            "enable_trading_flag",
            enable,
            "live",
            "set enable_trading: true",
        ))

    # ── Files / model ───────────────────────────────────────────────────────
    model = ROOT / "artifacts" / "model_v1.pkl"
    checks.append(Check(
        "ml_model", model.exists(), "both",
        str(model.relative_to(ROOT)) if model.exists() else "missing — ML veto pass-through",
    ))
    checks.append(Check(
        "quant_engine", (ROOT / "quant_engine.py").exists(), "both", "quant_engine.py",
    ))
    checks.append(Check(
        "main_entrypoint", (ROOT / "main.py").exists(), "both", "python main.py",
    ))

    # ── Dependencies ────────────────────────────────────────────────────────
    for pkg in ("ccxt", "yaml", "pandas", "numpy", "ta", "yfinance"):
        try:
            __import__(pkg if pkg != "yaml" else "yaml")
            checks.append(Check(f"dep_{pkg}", True, "both", "installed"))
        except ImportError:
            checks.append(Check(f"dep_{pkg}", False, "both", "pip install " + pkg))

    # ── Market data (paper needs this) ──────────────────────────────────────
    try:
        import yfinance as yf
        df = yf.download("BTC-USD", period="5d", interval="1h", progress=False)
        ok = df is not None and len(df) > 10
        checks.append(Check("market_data_yfinance", ok, "paper",
                            f"{len(df)} bars" if ok else "empty"))
    except Exception as e:
        checks.append(Check("market_data_yfinance", False, "paper", str(e)[:120]))

    # ── Venue keys ──────────────────────────────────────────────────────────
    checks.append(Check(
        "binance_keys",
        _env_present("BINANCE_API_KEY") and _env_present("BINANCE_SECRET_KEY"),
        "live",
        "BINANCE_API_KEY/SECRET in .env" if _env_present("BINANCE_API_KEY") else "missing/short keys",
    ))
    checks.append(Check(
        "coinbase_keys",
        _env_present("COINBASE_API_KEY") and _env_present("COINBASE_API_SECRET"),
        "live",
        "COINBASE_API_KEY/SECRET in .env" if _env_present("COINBASE_API_KEY") else "missing (needed if venue=coinbase)",
    ))

    # ── Live connectivity probes ────────────────────────────────────────────
    if live_probe:
        checks.extend(asyncio.run(_probe_venues(venue)))

    # ── Bridges (TradingView / MetaTrader) ────────────────────────────────
    bridges = cfg.get("bridges") or {}
    tok = (
        os.getenv("BRIDGE_TOKEN")
        or os.getenv("TV_WEBHOOK_TOKEN")
        or str(bridges.get("token") or "")
    ).strip()
    checks.append(Check(
        "bridge_token",
        bool(tok) and len(tok) >= 8,
        "both",
        "BRIDGE_TOKEN set" if tok else "missing — TV/MT webhooks will 401 (set in .env)",
    ))
    checks.append(Check(
        "bridges_enabled",
        bool(bridges.get("enabled", True)),
        "both",
        "bridges.enabled in config",
    ))
    checks.append(Check(
        "bridge_docs",
        (ROOT / "BRIDGES.md").exists(),
        "both",
        "BRIDGES.md",
    ))

    # ── Paper trading path ──────────────────────────────────────────────────
    enable_paper = bool(trading.get("enable_paper", True))
    checks.append(Check(
        "paper_execution_path",
        True,
        "paper",
        f"enable_paper={enable_paper} mode={mode} → paper fills "
        f"{'ON' if (mode == 'paper' and enable_paper) else 'OFF'}",
    ))
    checks.append(Check(
        "paper_fills_enabled",
        mode == "paper" and enable_paper,
        "paper",
        "mode=paper and trading.enable_paper=true" if (mode == "paper" and enable_paper)
        else "set mode: paper and trading.enable_paper: true",
    ))

    return checks


async def _probe_venues(preferred: str) -> list[Check]:
    import ccxt.async_support as ccxt
    out: list[Check] = []

    # Public Binance (may 451 in US)
    ex = None
    try:
        ex = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "spot"}})
        await ex.load_markets()
        t = await ex.fetch_ticker("BTC/USDT")
        out.append(Check("binance_public", True, "live", f"BTC/USDT last={t.get('last')}"))
    except Exception as e:
        msg = str(e)
        geo = "451" in msg or "restricted location" in msg.lower()
        out.append(Check(
            "binance_public", False, "live",
            "GEO-BLOCKED (US/restricted) — use venue=coinbase or paper" if geo else msg[:160],
        ))
    finally:
        if ex is not None:
            try:
                await ex.close()
            except Exception:
                pass

    # Public Coinbase
    ex = None
    try:
        ex = ccxt.coinbase({"enableRateLimit": True})
        await ex.load_markets()
        sym = "BTC/USD" if "BTC/USD" in ex.markets else ("BTC-USD" if "BTC-USD" in ex.markets else None)
        if sym:
            t = await ex.fetch_ticker(sym)
            out.append(Check("coinbase_public", True, "live", f"{sym} last={t.get('last')}"))
        else:
            out.append(Check("coinbase_public", True, "live", f"markets loaded n={len(ex.markets)}"))
    except Exception as e:
        out.append(Check("coinbase_public", False, "live", str(e)[:160]))
    finally:
        if ex is not None:
            try:
                await ex.close()
            except Exception:
                pass

    # Private balance if keys + preferred
    if preferred == "binance" and _env_present("BINANCE_API_KEY"):
        try:
            ex = ccxt.binance({
                "apiKey": os.getenv("BINANCE_API_KEY"),
                "secret": os.getenv("BINANCE_SECRET_KEY"),
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            })
            try:
                bal = await ex.fetch_balance()
                usdt = (bal.get("USDT") or {}).get("free")
                out.append(Check("binance_private", True, "live", f"USDT free={usdt}"))
            except Exception as e:
                out.append(Check("binance_private", False, "live", str(e)[:160]))
            finally:
                await ex.close()
        except Exception as e:
            out.append(Check("binance_private", False, "live", str(e)[:160]))

    if preferred == "coinbase" and _env_present("COINBASE_API_KEY"):
        try:
            # coinbase advanced often uses coinbaseexchange or coinbase
            klass = getattr(ccxt, "coinbaseadvanced", None) or ccxt.coinbase
            ex = klass({
                "apiKey": os.getenv("COINBASE_API_KEY"),
                "secret": os.getenv("COINBASE_API_SECRET"),
                "password": os.getenv("COINBASE_PASSWORD", os.getenv("COINBASE_PASSPHRASE", "")),
                "enableRateLimit": True,
            })
            try:
                bal = await ex.fetch_balance()
                usd = (bal.get("USD") or bal.get("USDC") or {}).get("free")
                out.append(Check("coinbase_private", True, "live", f"USD/USDC free={usd}"))
            except Exception as e:
                out.append(Check("coinbase_private", False, "live", str(e)[:160]))
            finally:
                await ex.close()
        except Exception as e:
            out.append(Check("coinbase_private", False, "live", str(e)[:160]))

    return out


def summarize(checks: list[Check]) -> dict[str, Any]:
    paper_req = [c for c in checks if c.required_for in ("paper", "both")]
    live_req = [c for c in checks if c.required_for in ("live", "both")]
    # live optional: keys for non-preferred venue
    paper_ok = all(c.ok for c in paper_req if c.id not in (
        "live_arming_safe_default", "live_not_blocked_by_park",
        "confirm_live_trading", "enable_trading_flag",
        "binance_keys", "coinbase_keys", "binance_public", "coinbase_public",
        "binance_private", "coinbase_private",
    ))
    # stricter paper: market data + deps + config
    paper_critical = [c for c in checks if c.id in (
        "config_loads", "symbols", "paper_balance", "risk_limits",
        "quant_engine", "main_entrypoint", "dep_ccxt", "dep_pandas",
        "market_data_yfinance", "paper_execution_path",
    )]
    paper_ready = all(c.ok for c in paper_critical)

    cfg = _load_cfg()
    venue = str((cfg.get("trading") or {}).get("venue", "paper")).lower()
    live_critical_ids = [
        "config_loads", "symbols", "risk_limits", "quant_engine",
        "live_not_blocked_by_park", "confirm_live_trading", "enable_trading_flag",
    ]
    if venue == "binance":
        live_critical_ids += ["binance_keys", "binance_public"]
    elif venue == "coinbase":
        live_critical_ids += ["coinbase_keys", "coinbase_public"]
    else:
        live_critical_ids = []  # paper venue

    by_id = {c.id: c for c in checks}
    live_ready = bool(live_critical_ids) and all(
        by_id[i].ok for i in live_critical_ids if i in by_id
    )

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "paper_ready": paper_ready,
        "live_ready": live_ready,
        "venue": venue,
        "research_parked": bool(cfg.get("research_parked", True)),
        "enable_trading": bool(cfg.get("enable_trading", False)),
        "mode": cfg.get("mode", "paper"),
        "checks": [asdict(c) for c in checks],
        "how_to_paper": [
            "1. mode: paper (config)",
            "2. enable_trading: true  # allows paper fills only when mode=paper",
            "3. python main.py   # or python app.py for dashboard + engine",
            "4. Watch [PAPER] OPEN lines / dashboard positions",
        ],
        "how_to_live": [
            "1. research_parked: false (only after a NEW hypothesis qualifies) OR accept risk",
            "2. trading.venue: coinbase  # Binance often geo-blocked in US",
            "3. Put COINBASE_API_KEY + COINBASE_API_SECRET in .env",
            "4. trading.confirm_live_trading: true",
            "5. mode: live + enable_trading: true",
            "6. python trade_readiness.py  # must show live_ready",
            "7. python main.py",
            "WARNING: H1–H4 are falsified — live on current signals is gambling, not validated edge.",
        ],
    }


def paper_smoke() -> dict:
    """One synthetic paper fill without starting the full engine loop."""
    from quant_engine import Config, RiskManager, Executor
    import asyncio

    cfg = Config()
    cfg.MODE = "paper"
    cfg.ENABLE_TRADING = True
    cfg.PAPER_BALANCE = 10_000.0
    cfg.MAX_POSITION_USD = 50.0
    risk = RiskManager(cfg)
    ex = Executor(cfg, risk)

    async def _run():
        await ex.connect()
        sig = {
            "side": "long",
            "price": 65000.0,
            "atr": 200.0,
            "score": 0.9,
        }
        res = await ex.execute("BTC-USD", sig)
        await ex.shutdown()
        return res

    res = asyncio.run(_run())
    return {
        "ok": res is not None and res.get("status") == "filled",
        "result": res,
        "positions": list(risk.positions.keys()),
        "equity": ex.get_equity(),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-probe", action="store_true", help="skip network venue probes")
    ap.add_argument("--paper-smoke", action="store_true")
    args = ap.parse_args()

    if args.paper_smoke:
        r = paper_smoke()
        print(json.dumps(r, indent=2))
        sys.exit(0 if r.get("ok") else 1)

    checks = run_checks(live_probe=not args.no_probe)
    summary = summarize(checks)

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print("=" * 64)
        print("  TRADE READINESS")
        print("=" * 64)
        for c in checks:
            tag = "PASS" if c.ok else "FAIL"
            print(f"  [{tag}] ({c.required_for:5s}) {c.id:28s} {c.detail}")
        print()
        print(f"  paper_ready: {summary['paper_ready']}")
        print(f"  live_ready:  {summary['live_ready']}  (venue={summary['venue']})")
        print(f"  mode={summary['mode']}  enable_trading={summary['enable_trading']}  parked={summary['research_parked']}")
        print()
        missing = [c for c in checks if not c.ok and c.required_for in ("live", "both")]
        # Always surface live blockers clearly
        print("  ── WHAT'S STILL MISSING FOR LIVE ──")
        blockers = []
        if summary["research_parked"]:
            blockers.append("research_parked=true (set false only after new edge qualifies)")
        if not summary["enable_trading"]:
            blockers.append("enable_trading=false (master switch for LIVE fills)")
        if summary["mode"] != "live":
            blockers.append(f"mode={summary['mode']} (need mode: live for real orders)")
        cfg = _load_cfg()
        tr = cfg.get("trading") or {}
        if not tr.get("confirm_live_trading"):
            blockers.append("trading.confirm_live_trading=false (second live lock)")
        if not _env_present("COINBASE_API_KEY"):
            blockers.append("COINBASE_API_KEY / COINBASE_API_SECRET not in .env (US venue)")
        binance_pub = next((c for c in checks if c.id == "binance_public"), None)
        if binance_pub and not binance_pub.ok:
            blockers.append("Binance GEO-BLOCKED here — do not use venue=binance; use coinbase")
        if not blockers and not summary["live_ready"]:
            blockers.append("see FAIL rows above")
        if blockers:
            for b in blockers:
                print(f"    • {b}")
        else:
            print("    (none listed — re-check FAIL rows)")
        print()
        print("  ── PAPER ──")
        if summary["paper_ready"]:
            print("    Ready. trading.enable_paper=true (default) → python main.py")
            print("    Smoke: python trade_readiness.py --paper-smoke")
        else:
            print("    Not ready — fix FAIL items marked paper/both")
        print()
        print("  NOTE: H1–H4 falsified. Wiring can trade; strategy is not proven edge.")
        print("=" * 64)

    # exit 0 if paper ready (primary product path while parked)
    sys.exit(0 if summary["paper_ready"] else 1)


if __name__ == "__main__":
    main()

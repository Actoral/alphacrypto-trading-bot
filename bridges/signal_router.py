"""
Shared signal normalization + routing for TradingView / MetaTrader bridges.

Does NOT bypass Executor arming: paper fills need enable_paper; live needs
enable_trading + confirm + unpark (same path as quant_engine).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(ROOT, "data", "bridge_signals.jsonl")
MT_QUEUE_PATH = os.path.join(ROOT, "data", "mt_signal_queue.json")

# External symbols → engine symbols
SYMBOL_ALIASES = {
    "BTCUSD": "BTC-USD",
    "BTCUSDT": "BTC-USD",
    "BTC/USD": "BTC-USD",
    "BTC/USDT": "BTC-USD",
    "XBTUSD": "BTC-USD",
    "ETHUSD": "ETH-USD",
    "ETHUSDT": "ETH-USD",
    "ETH/USD": "ETH-USD",
    "ETH/USDT": "ETH-USD",
    "BTC-USD": "BTC-USD",
    "ETH-USD": "ETH-USD",
}


@dataclass
class BridgeResult:
    ok: bool
    status: str
    detail: str = ""
    signal: Optional[dict] = None
    fill: Optional[dict] = None

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_bridge_cfg() -> dict:
    try:
        import yaml
        path = os.path.join(ROOT, "config", "config.yaml")
        with open(path) as f:
            raw = yaml.safe_load(f) or {}
        return raw.get("bridges") or {}
    except Exception:
        return {}


def expected_token() -> str:
    cfg = _load_bridge_cfg()
    return (
        os.getenv("BRIDGE_TOKEN")
        or os.getenv("TV_WEBHOOK_TOKEN")
        or str(cfg.get("token") or "")
    ).strip()


def verify_token(provided: Optional[str]) -> bool:
    exp = expected_token()
    if not exp:
        # No token configured → reject (do not open unauthenticated webhooks)
        return False
    return bool(provided) and provided.strip() == exp


def normalize_symbol(raw: str) -> str:
    s = (raw or "").strip().upper().replace(" ", "")
    s = s.replace("PERP", "").replace(".P", "")
    if s in SYMBOL_ALIASES:
        return SYMBOL_ALIASES[s]
    # BTCUSD.P style
    base = re.sub(r"[^A-Z0-9/]", "", s)
    if base in SYMBOL_ALIASES:
        return SYMBOL_ALIASES[base]
    if base.endswith("USD") and len(base) <= 8:
        return f"{base[:-3]}-USD"
    return raw


def normalize_action(raw: str) -> Optional[str]:
    a = (raw or "").strip().lower()
    if a in ("buy", "long", "enter_long", "open_long"):
        return "long"
    if a in ("sell", "short", "enter_short", "open_short", "close", "exit", "flat"):
        # Spot engine: short/close = exit long
        return "short"
    return None


def normalize_signal(payload: dict, source: str = "bridge") -> Optional[dict]:
    """Map TV/MT payload → engine signal dict."""
    if not isinstance(payload, dict):
        return None
    # TradingView often nests or uses various keys
    symbol = (
        payload.get("symbol")
        or payload.get("ticker")
        or payload.get("pair")
        or payload.get("Sym")
    )
    action = (
        payload.get("action")
        or payload.get("side")
        or payload.get("order")
        or payload.get("signal")
        or payload.get("strategy.order.action")
    )
    price = payload.get("price") or payload.get("close") or payload.get("last")
    try:
        price = float(price) if price is not None else None
    except (TypeError, ValueError):
        price = None

    side = normalize_action(str(action or ""))
    if not symbol or not side:
        return None
    sym = normalize_symbol(str(symbol))
    if price is None or price <= 0:
        # allow router to fetch last if missing
        price = 0.0

    atr = payload.get("atr")
    try:
        atr = float(atr) if atr is not None else None
    except (TypeError, ValueError):
        atr = None

    return {
        "side": side,
        "price": price,
        "atr": atr if atr and atr > 0 else None,
        "score": float(payload.get("score") or 0.75),
        "symbol": sym,
        "source": source,
        "strategy": payload.get("strategy") or payload.get("comment") or "",
        "raw_keys": list(payload.keys())[:20],
        "received_at": _now(),
    }


def _append_log(row: dict) -> None:
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(row) + "\n")


def _mt_queue_load() -> list:
    if not os.path.exists(MT_QUEUE_PATH):
        return []
    try:
        with open(MT_QUEUE_PATH) as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _mt_queue_save(rows: list) -> None:
    os.makedirs(os.path.dirname(MT_QUEUE_PATH), exist_ok=True)
    with open(MT_QUEUE_PATH, "w") as f:
        json.dump(rows[-500:], f, indent=2)


def enqueue_for_metatrader(signal: dict) -> dict:
    """Outbound queue: engine/TV → MT EA polls this."""
    rows = _mt_queue_load()
    item = {
        "id": f"mt_{int(datetime.now(timezone.utc).timestamp()*1000)}",
        "status": "pending",
        "created_at": _now(),
        "symbol": signal.get("symbol"),
        "side": signal.get("side"),
        "price": signal.get("price"),
        "strategy": signal.get("strategy"),
        "source": signal.get("source"),
    }
    rows.append(item)
    _mt_queue_save(rows)
    return item


def mt_pending(limit: int = 20) -> list:
    rows = [r for r in _mt_queue_load() if r.get("status") == "pending"]
    return rows[:limit]


def mt_ack(signal_id: str, status: str = "acked", detail: str = "") -> bool:
    rows = _mt_queue_load()
    found = False
    for r in rows:
        if r.get("id") == signal_id:
            r["status"] = status
            r["acked_at"] = _now()
            r["detail"] = detail
            found = True
            break
    if found:
        _mt_queue_save(rows)
    return found


async def route_signal(
    signal: dict,
    engine=None,
    also_queue_mt: bool = True,
) -> BridgeResult:
    """
    Route a normalized signal through Executor when engine is available.
    Always logs. Optionally queues for MetaTrader EA.
    """
    cfg = _load_bridge_cfg()
    if not cfg.get("enabled", True):
        return BridgeResult(False, "bridges_disabled", "bridges.enabled=false in config")

    if also_queue_mt and cfg.get("metatrader", {}).get("queue_outbound", True):
        enqueue_for_metatrader(signal)

    log_row = {"ts": _now(), "event": "received", "signal": signal}
    _append_log(log_row)

    if engine is None:
        return BridgeResult(
            True,
            "logged_only",
            "No engine instance — signal logged + MT queue only",
            signal=signal,
        )

    # Fill missing price from last bar if needed
    price = float(signal.get("price") or 0)
    symbol = signal["symbol"]
    if price <= 0:
        try:
            df = engine.data.fetch(symbol, period="5d", interval="1h")
            if df is not None and not df.empty:
                price = float(df["Close"].iloc[-1])
                signal["price"] = price
        except Exception as e:
            return BridgeResult(False, "no_price", f"Could not resolve price: {e}", signal=signal)

    if not signal.get("atr"):
        signal["atr"] = price * 0.003

    try:
        fill = await engine.executor.execute(symbol, signal)
        _append_log({"ts": _now(), "event": "routed", "signal": signal, "fill": fill})
        if fill is None:
            return BridgeResult(
                True,
                "no_fill",
                "Executor returned None (fills disabled or risk block)",
                signal=signal,
            )
        return BridgeResult(True, "filled", "Executor accepted", signal=signal, fill=fill)
    except Exception as e:
        _append_log({"ts": _now(), "event": "error", "error": str(e), "signal": signal})
        return BridgeResult(False, "error", str(e), signal=signal)

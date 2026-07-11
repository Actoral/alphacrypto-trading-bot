"""
alert_notify.py — Phase 4: optional webhook / Telegram for market-state alerts.

All messages are INFORMATIONAL ONLY. No trade routing.

Env (optional):
    ALERT_WEBHOOK_URL   — POST JSON {text: "..."} or Discord/Slack-compatible content
    TELEGRAM_BOT_TOKEN
    TELEGRAM_CHAT_ID

Dedup: same feed|symbol|level suppressed for dedup_hours (default 8).
State: data/alert_dedup.json

Usage (usually called from market_state):
    from alert_notify import notify
    notify("INFORMATIONAL ONLY | FUNDING BTC z crossed ≤-2.0")
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DEDUP_PATH = os.path.join(ROOT, "data", "alert_dedup.json")
CFG_PATH = os.path.join(ROOT, "config", "config.yaml")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_dedup_hours() -> float:
    try:
        import yaml
        with open(CFG_PATH) as f:
            cfg = yaml.safe_load(f) or {}
        return float((cfg.get("alerts") or {}).get("dedup_hours", 8))
    except Exception:
        return 8.0


def _load_dedup() -> dict:
    if not os.path.exists(DEDUP_PATH):
        return {}
    try:
        with open(DEDUP_PATH) as f:
            return json.load(f)
    except Exception:
        return {}


def _save_dedup(d: dict) -> None:
    os.makedirs(os.path.dirname(DEDUP_PATH), exist_ok=True)
    with open(DEDUP_PATH, "w") as f:
        json.dump(d, f, indent=2)


def should_send(dedup_key: str | None) -> bool:
    if not dedup_key:
        return True
    hours = _load_dedup_hours()
    store = _load_dedup()
    last = store.get(dedup_key)
    if last:
        try:
            t = datetime.fromisoformat(last.replace("Z", "+00:00"))
            if (_now() - t).total_seconds() < hours * 3600:
                return False
        except Exception:
            pass
    store[dedup_key] = _now().isoformat()
    # prune old keys (>7d)
    pruned = {}
    for k, v in store.items():
        try:
            t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            if (_now() - t).total_seconds() < 7 * 86400:
                pruned[k] = v
        except Exception:
            pass
    _save_dedup(pruned)
    return True


def _post_json(url: str, payload: dict, timeout: float = 10.0) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def _post_form(url: str, fields: dict, timeout: float = 10.0) -> None:
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def send_webhook(text: str) -> str | None:
    url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
    if not url:
        return None
    # Discord expects {"content": ...}; Slack incoming often {"text": ...}
    try:
        if "discord.com" in url or "discordapp.com" in url:
            _post_json(url, {"content": text[:1900]})
        else:
            _post_json(url, {"text": text, "content": text})
        return "webhook_ok"
    except Exception as e:
        return f"webhook_err:{e}"


def send_telegram(text: str) -> str | None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return None
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        _post_form(url, {"chat_id": chat, "text": text[:4000]})
        return "telegram_ok"
    except Exception as e:
        return f"telegram_err:{e}"


def notify(text: str, dedup_key: str | None = None) -> dict:
    """
    Send alert if channels configured and dedup allows.
    Always returns status dict; never raises to callers.
    """
    out = {"sent": False, "skipped_dedup": False, "channels": []}
    if not should_send(dedup_key):
        out["skipped_dedup"] = True
        return out
    for fn in (send_webhook, send_telegram):
        try:
            r = fn(text)
            if r:
                out["channels"].append(r)
                if r.endswith("_ok"):
                    out["sent"] = True
        except Exception as e:
            out["channels"].append(f"err:{e}")
    return out


if __name__ == "__main__":
    # smoke: no env → no send
    print(notify("INFORMATIONAL ONLY — alert_notify smoke test", dedup_key="smoke_test"))

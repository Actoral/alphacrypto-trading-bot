#!/usr/bin/env python3
"""
mcp_server.py — MCP bridge for crypto_quant_system (research lab / non-alpha product).

Tools (stdio MCP):
  get_park_status   — parked flags, trading off, memo pointer
  refresh_data      — freshness check; optional --fetch
  market_state      — funding + DVOL + basis snapshot
  export_journal    — write logs/journal_*.md
  run_backtest      — research_replay (full history diagnostic) or qualification
  list_engines      — available backtest engines and modes

Modes:
  research_replay  — full available history; does NOT claim edge; no pre-reg append
  qualification    — WF + holdout discipline; refused while research_parked

Usage (standalone smoke):
    python mcp_server.py          # runs MCP stdio server
    python mcp_server.py --self-test

Grok config (project):
    .grok/config.toml  → [mcp_servers.crypto_quant]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any, Optional

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.chdir(ROOT)

# Prefer FastMCP from official mcp package
from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "crypto_quant",
    instructions=(
        "Research lab for crypto_quant_system. Alpha research is PARKED. "
        "Tools are observational / diagnostic. research_replay does not qualify live capital. "
        "qualification mode is blocked while research_parked is true."
    ),
)

ENGINES = {
    "h1": {
        "script": "backtest.py",
        "label": "H1 RSI/MACD + regime (quant_engine path)",
        "closed": True,
    },
    "h2": {
        "script": "funding_backtest.py",
        "label": "H2 funding extremes",
        "closed": True,
    },
    "h3": {
        "script": "basis_backtest.py",
        "label": "H3 OKX–Coinbase basis",
        "closed": True,
    },
    "h4": {
        "script": "dvol_backtest.py",
        "label": "H4 Deribit DVOL extremes",
        "closed": True,
    },
}

DISCLAIMER = (
    "RESEARCH / DIAGNOSTIC ONLY — not a live edge claim. "
    "See RESEARCH_MEMO.md. Holdouts for closed hypotheses stay sealed for qualification."
)


def _py() -> str:
    return sys.executable


def _run(cmd: list[str], timeout: int = 600, env: Optional[dict] = None) -> dict[str, Any]:
    e = os.environ.copy()
    if env:
        e.update(env)
    e["PYTHONUNBUFFERED"] = "1"
    try:
        p = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=e,
        )
        out = (p.stdout or "") + (("\n" + p.stderr) if p.stderr else "")
        # cap huge outputs for MCP
        if len(out) > 80_000:
            out = out[:40_000] + "\n\n...[truncated]...\n\n" + out[-40_000:]
        return {
            "ok": p.returncode == 0,
            "exit_code": p.returncode,
            "output": out,
            "cmd": " ".join(cmd),
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit_code": -1, "output": f"timeout after {timeout}s", "cmd": " ".join(cmd)}
    except Exception as ex:
        return {"ok": False, "exit_code": -1, "output": str(ex), "cmd": " ".join(cmd)}


def _park_flags() -> dict[str, Any]:
    flags = {
        "research_parked": True,
        "enable_trading": False,
        "mode": "paper",
        "memo": "RESEARCH_MEMO.md",
        "disclaimer": DISCLAIMER,
    }
    try:
        import yaml
        with open(os.path.join(ROOT, "config", "config.yaml")) as f:
            cfg = yaml.safe_load(f) or {}
        flags["research_parked"] = bool(cfg.get("research_parked", True))
        flags["enable_trading"] = bool(cfg.get("enable_trading", False))
        flags["mode"] = cfg.get("mode", "paper")
    except Exception as e:
        flags["config_error"] = str(e)
    return flags


@mcp.tool()
def get_park_status() -> str:
    """Return research park status, trading flag, and product pointers."""
    flags = _park_flags()
    flags["engines"] = {k: v["label"] for k, v in ENGINES.items()}
    flags["mcp"] = "crypto_quant"
    flags["checked_at"] = datetime.now(timezone.utc).isoformat()
    return json.dumps(flags, indent=2)


@mcp.tool()
def list_engines() -> str:
    """List backtest engines and allowed modes."""
    payload = {
        "disclaimer": DISCLAIMER,
        "modes": {
            "research_replay": (
                "Full available history / existing scripts; diagnostic only; "
                "does not append to pre-registration files (CRYPTO_QUANT_NO_APPEND=1)."
            ),
            "qualification": (
                "Walk-forward + holdout discipline. Blocked while research_parked=true."
            ),
        },
        "engines": ENGINES,
        "park": _park_flags(),
    }
    return json.dumps(payload, indent=2)


@mcp.tool()
def refresh_data(fetch: bool = False) -> str:
    """
    Check research CSV freshness. If fetch=True, re-download (slow).

    Args:
        fetch: When true, run full fetch scripts then re-check ages.
    """
    cmd = [_py(), os.path.join(ROOT, "refresh_data.py")]
    if fetch:
        cmd.append("--fetch")
    # fetch can take 15+ minutes
    timeout = 3600 if fetch else 120
    r = _run(cmd, timeout=timeout)
    return json.dumps({"disclaimer": DISCLAIMER, **r}, indent=2)


@mcp.tool()
def market_state() -> str:
    """Build funding + DVOL + basis snapshot into data/market_state.json and return summary."""
    r = _run([_py(), os.path.join(ROOT, "market_state.py")], timeout=180)
    state_path = os.path.join(ROOT, "data", "market_state.json")
    state = None
    if os.path.exists(state_path):
        try:
            with open(state_path) as f:
                state = json.load(f)
        except Exception as e:
            state = {"error": str(e)}
    return json.dumps({"disclaimer": DISCLAIMER, "run": r, "state": state}, indent=2)


@mcp.tool()
def export_journal() -> str:
    """Write a research journal snapshot under logs/."""
    r = _run([_py(), os.path.join(ROOT, "export_journal.py")], timeout=120)
    latest = os.path.join(ROOT, "logs", "journal_latest.md")
    preview = ""
    if os.path.exists(latest):
        with open(latest) as f:
            preview = f.read()[:4000]
    return json.dumps(
        {"disclaimer": DISCLAIMER, "run": r, "journal_preview": preview},
        indent=2,
    )


@mcp.tool()
def run_backtest(
    engine: str = "h4",
    mode: str = "research_replay",
    dry_run: bool = False,
    extra_args: str = "",
) -> str:
    """
    Run a backtest engine.

    Args:
        engine: One of h1, h2, h3, h4
        mode: research_replay (default, diagnostic, full history as implemented)
              or qualification (blocked while parked)
        dry_run: If true, event counts only where supported (h2/h3/h4)
        extra_args: Optional extra CLI flags as a single string (advanced; no shell metacharacters)
    """
    engine = engine.lower().strip()
    mode = mode.lower().strip()
    flags = _park_flags()

    if engine not in ENGINES:
        return json.dumps({
            "ok": False,
            "error": f"unknown engine {engine!r}; choose from {list(ENGINES)}",
        })

    if mode not in ("research_replay", "qualification"):
        return json.dumps({
            "ok": False,
            "error": "mode must be research_replay or qualification",
        })

    if mode == "qualification" and flags.get("research_parked", True):
        return json.dumps({
            "ok": False,
            "error": (
                "qualification mode blocked while research_parked=true. "
                "Unpark only with a new pre-registration (Path A futures or Path B paid skew). "
                "Use mode=research_replay for diagnostic full-history runs."
            ),
            "park": flags,
        })

    script = ENGINES[engine]["script"]
    cmd = [_py(), os.path.join(ROOT, script)]

    # dry-run where supported
    if dry_run and engine in ("h2", "h3", "h4"):
        cmd.append("--dry-run")

    # h1: research_replay → large months + walk-forward if requested via extra
    if engine == "h1" and mode == "research_replay" and not extra_args:
        # max practical history via months; engine scales internally
        cmd.extend(["--timeframe", "1h", "--months", "120", "--mode", "spot"])

    if extra_args:
        # no shell; split on whitespace only; reject metacharacters
        bad = set(";&|`$<>(){}")
        if any(c in extra_args for c in bad):
            return json.dumps({"ok": False, "error": "extra_args contains forbidden characters"})
        cmd.extend(extra_args.split())

    env = {
        # prevent rewriting sealed pre-reg result sections on replay
        "CRYPTO_QUANT_NO_APPEND": "1" if mode == "research_replay" else "0",
        "CRYPTO_QUANT_RUN_MODE": mode,
    }

    # long WF runs (esp. h1/h2 full history) can take hours
    if dry_run:
        timeout = 180
    elif engine == "h1":
        timeout = 4 * 3600
    elif engine == "h2":
        timeout = 3 * 3600
    else:
        timeout = 1800
    r = _run(cmd, timeout=timeout, env=env)

    return json.dumps(
        {
            "disclaimer": DISCLAIMER,
            "engine": engine,
            "engine_label": ENGINES[engine]["label"],
            "mode": mode,
            "dry_run": dry_run,
            "no_append": env["CRYPTO_QUANT_NO_APPEND"] == "1",
            "closed_hypothesis": ENGINES[engine]["closed"],
            "park": flags,
            **r,
        },
        indent=2,
    )


def _self_test() -> None:
    print("mcp_server self-test")
    print(get_park_status()[:500])
    print("---")
    print(list_engines()[:400])
    print("---")
    print(run_backtest(engine="h4", mode="research_replay", dry_run=True)[:800])
    print("self-test done")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        _self_test()
    else:
        mcp.run(transport="stdio")

"""
paper_blotter.py — Phase 6: discretionary paper journal (non-alpha).

Does NOT auto-fill from H1–H4 signals. Human entries only.
Reasons: discretionary | experimental | other

Storage: data/paper_blotter.jsonl

Usage:
    python paper_blotter.py list
    python paper_blotter.py add --symbol BTC --side long --reason discretionary \\
        --note "watched DVOL spike, not a system trade" [--qty 0.01] [--price 65000]
"""

from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
BLOT_PATH = os.path.join(ROOT, "data", "paper_blotter.jsonl")
ALLOWED_REASONS = ("discretionary", "experimental", "other")
ALLOWED_SIDES = ("long", "short", "flat", "note")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_entries(limit: int = 50) -> list[dict]:
    if not os.path.exists(BLOT_PATH):
        return []
    rows = []
    with open(BLOT_PATH) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows[-limit:]


def add_entry(
    symbol: str,
    side: str,
    reason: str,
    note: str = "",
    qty: float | None = None,
    price: float | None = None,
) -> dict:
    side = side.lower()
    reason = reason.lower()
    if side not in ALLOWED_SIDES:
        raise ValueError(f"side must be one of {ALLOWED_SIDES}")
    if reason not in ALLOWED_REASONS:
        raise ValueError(f"reason must be one of {ALLOWED_REASONS}")
    entry = {
        "id": str(uuid.uuid4())[:8],
        "ts": _now(),
        "symbol": symbol.upper(),
        "side": side,
        "reason": reason,
        "note": note,
        "qty": qty,
        "price": price,
        "source": "manual",
        "disclaimer": "Not system alpha — discretionary journal only",
    }
    os.makedirs(os.path.dirname(BLOT_PATH), exist_ok=True)
    with open(BLOT_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def main() -> None:
    ap = argparse.ArgumentParser(description="Paper blotter (manual only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="show recent entries")
    p_list.add_argument("--limit", type=int, default=20)

    p_add = sub.add_parser("add", help="append a manual entry")
    p_add.add_argument("--symbol", required=True)
    p_add.add_argument("--side", required=True, choices=ALLOWED_SIDES)
    p_add.add_argument("--reason", required=True, choices=ALLOWED_REASONS)
    p_add.add_argument("--note", default="")
    p_add.add_argument("--qty", type=float, default=None)
    p_add.add_argument("--price", type=float, default=None)

    args = ap.parse_args()
    if args.cmd == "list":
        rows = list_entries(args.limit)
        if not rows:
            print("(empty blotter)")
            return
        for r in rows:
            print(
                f"{r.get('ts','')[:19]}  {r.get('id')}  {r.get('symbol'):4s}  "
                f"{r.get('side'):5s}  {r.get('reason'):13s}  {r.get('note','')}"
            )
    elif args.cmd == "add":
        e = add_entry(
            args.symbol, args.side, args.reason, args.note, args.qty, args.price
        )
        print(json.dumps(e, indent=2))


if __name__ == "__main__":
    main()

"""
live_monitor.py — Thin wrapper around market_state.py (non-alpha product).

Prefer:
    python market_state.py
    python market_state.py --watch

Writes data/market_state.json (funding + DVOL + basis). Alerts are
INFORMATIONAL ONLY — research is parked.

Usage:
    python live_monitor.py
    python live_monitor.py --watch
"""

from market_state import main

if __name__ == "__main__":
    main()

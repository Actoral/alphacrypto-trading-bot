"""Execution bridges: TradingView webhooks + MetaTrader HTTP poll.

Rails only — not a validated edge. Respects paper/live arming locks.
"""

from bridges.signal_router import normalize_signal, route_signal, BridgeResult

__all__ = ["normalize_signal", "route_signal", "BridgeResult"]

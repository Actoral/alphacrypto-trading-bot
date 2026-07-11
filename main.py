import asyncio
import signal
import sys
from quant_engine import QuantEngine, CONFIG

engine = QuantEngine()

def handle_shutdown(signum, frame):
    print("\n[Main] Shutdown signal received")
    engine.running = False
    sys.exit(0)

signal.signal(signal.SIGINT, handle_shutdown)
signal.signal(signal.SIGTERM, handle_shutdown)

if __name__ == "__main__":
    print("=" * 60)
    print("  CRYPTO QUANT SYSTEM")
    print("=" * 60)
    print(f"[Main] Mode: {CONFIG.MODE}")
    print(f"[Main] Venue: {CONFIG.VENUE}")
    print(f"[Main] Symbols: {CONFIG.SYMBOLS}")
    print(f"[Main] Trading enabled: {CONFIG.ENABLE_TRADING}")
    print(f"[Main] Research parked: {CONFIG.RESEARCH_PARKED}")
    print(f"[Main] Confirm live: {CONFIG.CONFIRM_LIVE_TRADING}")
    print(f"[Main] Paper balance: ${CONFIG.PAPER_BALANCE}")
    if CONFIG.MODE == "live" and CONFIG.RESEARCH_PARKED and not CONFIG.ALLOW_LIVE_WHILE_PARKED:
        print("[Main] LIVE will be refused while research_parked=true")
    if not CONFIG.ENABLE_TRADING:
        print("[Main] enable_trading=false → signals only (no paper/live fills)")
    print("[Main] Readiness: python trade_readiness.py")
    print("=" * 60)

    try:
        asyncio.run(engine.run())
    except KeyboardInterrupt:
        print("[Main] Exited cleanly")
    except Exception as e:
        print(f"[Main] Error: {e}")
        sys.exit(1)

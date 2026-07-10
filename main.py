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
    print("🚀 CRYPTO QUANT SYSTEM - INSTITUTIONAL ENGINE")
    print("=" * 60)
    print(f"[Main] Mode: {CONFIG.MODE}")
    print(f"[Main] Symbols: {CONFIG.SYMBOLS}")
    print(f"[Main] Trading enabled: {CONFIG.ENABLE_TRADING}")
    print(f"[Main] Paper balance: ${CONFIG.PAPER_BALANCE}")
    print("=" * 60)

    try:
        asyncio.run(engine.run())
    except KeyboardInterrupt:
        print("[Main] Exited cleanly")
    except Exception as e:
        print(f"❌ Error: {e}")

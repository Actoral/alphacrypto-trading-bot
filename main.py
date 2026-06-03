"""
Main Entry Point - Crypto Quant System
"""
import os
import sys
from pathlib import Path
import logging

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('logs/quant_system.log', mode='a')
    ]
)
logger = logging.getLogger(__name__)


def main():
    print("=" * 80)
    print("🚀 CRYPTO QUANT SYSTEM - INSTITUTIONAL ENGINE")
    print("=" * 80)
    print()

    # Create project directories
    directories = ["data", "models", "logs", "artifacts", "data/raw", "data/processed"]
    for d in directories:
        Path(d).mkdir(parents=True, exist_ok=True)
        logger.info(f"Directory ready: {d}")

    logger.info("Starting full quant pipeline...")

    try:
        # Import and run the main engine
        import quant_engine
        quant_engine.main()
        
    except ModuleNotFoundError:
        logger.error("❌ 'quant_engine.py' not found! You need to create it.")
        print("💡 Please create 'quant_engine.py' in the same folder.")
        
    except Exception as e:
        logger.error(f"❌ Critical error in pipeline: {e}", exc_info=True)
        print(f"❌ Error: {e}")
        
    else:
        logger.info("✅ Pipeline completed successfully!")
        print("\n✅ Pipeline completed successfully!")


if __name__ == "__main__":
    main()
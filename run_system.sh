#!/bin/bash

# Configuration
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$PROJECT_ROOT/logs"
DATA_DIR="$PROJECT_ROOT/data"

# Ensure Environment
mkdir -p "$LOG_DIR" "$DATA_DIR"

echo "🚀 INITIALIZING QUANTUM ENGINE..."

# 1. Dependency Check
if ! command -v python3 &> /dev/null; then
    echo "❌ Error: Python3 not found."
    exit 1
fi

# 2. Setup Virtual Environment (If not exists)
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

source venv/bin/activate
pip install -r requirements.txt

# 3. Deterministic Execution Loop
while true; do
    echo "[$(date)] Starting Engine Core..."
    python3 main.py >> "$LOG_DIR/system_output.log" 2>&1
    
    EXIT_CODE=$?
    echo "[$(date)] Engine exited with code $EXIT_CODE. Restarting in 5s..."
    
    echo "$(date) | CRASH | Code: $EXIT_CODE" >> "$LOG_DIR/crash_report.log"
    
    sleep 5
done

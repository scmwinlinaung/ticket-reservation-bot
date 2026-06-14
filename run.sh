#!/bin/bash

# Thai Ticket Major Bot Runner
# Just run this script to start the bot in interactive mode

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Python path
PYTHON="python3"

echo "============================================================"
echo "        THAI TICKET MAJOR BOT"
echo "============================================================"
echo ""

# Run the bot in interactive mode
$PYTHON src/main.py

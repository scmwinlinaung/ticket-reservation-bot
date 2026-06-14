#!/bin/bash

# Simple Thai Ticket Major Bot Runner

echo "======================================"
echo "  Thai Ticket Major Bot Runner"
echo "======================================"
echo ""

# Check if .env exists
if [ ! -f ".env" ]; then
    echo "Creating .env file from template..."
    cp .env.example .env
    echo "⚠️  Please edit .env with your credentials first!"
    echo ""
    echo "Add your credentials:"
    echo "  TTM_USERNAME=your_username"
    echo "  TTM_PASSWORD=your_password"
    echo ""
    exit 1
fi

# Check if config exists
if [ ! -f "config.yaml" ]; then
    echo "⚠️  config.yaml not found."
    echo ""
    echo "Choose an option:"
    echo "1) Create example config"
    echo "2) Run in discovery mode to find events"
    echo "3) Run interactive mode"
    echo ""
    read -p "Enter choice (1-3): " choice

    case $choice in
        1)
            python3 src/config.py
            echo "✓ Created config.yaml.example"
            echo "  → Copy to config.yaml and edit with your event details"
            exit 0
            ;;
        2)
            python3 src/main.py --discover-events
            exit 0
            ;;
        3)
            python3 src/main.py --interactive
            exit 0
            ;;
        *)
            echo "Invalid choice"
            exit 1
            ;;
    esac
fi

# If config exists, run the bot
echo "Starting bot with config.yaml..."
echo ""
python3 src/main.py --config config.yaml "$@"

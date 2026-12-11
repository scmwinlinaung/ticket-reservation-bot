#!/bin/bash
# ============================================================================
# One-command automation for the ticket bot.
#
#   ./auto.sh                                  # pick an event from watch.yaml
#   ./auto.sh --url https://... [--tickets N] [--sale ISO] [--zones "VIP A"]
#                                              [--max-price N] [--dry-run]
#
# What it does: logs in from .env, opens the event page in a visible browser,
# waits for the sale, then AUTO-CLICKS Buy / "Join the queue" / queue buttons
# until ticket selection. It STOPS BEFORE PAYMENT — you complete the payment
# yourself in the opened browser window.
#
# (The watcher, ./watch.sh, stays monitoring-only: it alerts but never clicks.
#  This script is the one that clicks.)
# ============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# --- preflight --------------------------------------------------------------
if [ ! -f ".env" ]; then
    echo "✗ .env not found — create it with your TTM credentials:"
    echo "    TTM_USERNAME=your_username"
    echo "    TTM_PASSWORD=your_password"
    exit 1
fi

if ! grep -q "TTM_USERNAME" .env || ! grep -q "TTM_PASSWORD" .env; then
    echo "✗ .env is missing TTM_USERNAME / TTM_PASSWORD"
    exit 1
fi

if ! python3 -c "import playwright, yaml" 2>/dev/null; then
    echo "✗ Missing dependencies — run: pip3 install -r requirements.txt"
    exit 1
fi

# --- target selection (only when run with no arguments) ----------------------
URL_ARGS=()
if [ $# -eq 0 ]; then
    TARGETS=$(python3 - <<'EOF'
import yaml

try:
    with open("watch.yaml") as f:
        targets = yaml.safe_load(f).get("targets") or []
except FileNotFoundError:
    targets = []

for i, t in enumerate(targets, 1):
    name = t.get("name") or t["url"]
    sale = t.get("sale_datetime", "")
    print(f"{i}|{name}|{t['url']}|{sale or ''}")
EOF
)

    echo "============================================================"
    echo "        THAI TICKET MAJOR BOT — ONE-COMMAND AUTOMATION"
    echo "============================================================"
    echo ""

    if [ -z "$TARGETS" ]; then
        echo "No targets in watch.yaml and no --url given."
        echo "Usage: ./auto.sh --url https://... [--tickets N] [--sale ISO]"
        exit 1
    fi

    echo "Events from watch.yaml:"
    while IFS='|' read -r num name url sale; do
        sale_info=""
        [ -n "$sale" ] && sale_info="  (sale: $sale)"
        echo "  $num) $name$sale_info"
    done <<< "$TARGETS"
    echo "  m) Enter an event URL manually"
    echo ""
    read -p "Choice: " choice

    case "$choice" in
        m|M)
            read -p "Event URL: " EVENT_URL
            [ -z "$EVENT_URL" ] && { echo "No URL given"; exit 1; }
            URL_ARGS=(--url "$EVENT_URL")
            ;;
        ''|*[!0-9]*)
            echo "Invalid choice"; exit 1 ;;
        *)
            SELECTED=$(echo "$TARGETS" | awk -F'|' -v n="$choice" '$1==n')
            [ -z "$SELECTED" ] && { echo "Invalid choice"; exit 1; }
            SEL_URL=$(echo "$SELECTED"  | cut -d'|' -f3)
            SEL_SALE=$(echo "$SELECTED" | cut -d'|' -f4)
            URL_ARGS=(--url "$SEL_URL")
            [ -n "$SEL_SALE" ] && URL_ARGS+=(--sale "$SEL_SALE")
            ;;
    esac
fi

if ! printf '%s\n' "$@" | grep -q -- "--dry-run"; then
    echo ""
    echo "Starting bot — it will log in, wait for the sale, then auto-click"
    echo "Buy / Join Queue. It STOPS BEFORE PAYMENT: pay in the opened browser."
    echo "(Ctrl-C to abort)"
    echo ""
fi

python3 src/main.py "${URL_ARGS[@]}" "$@" &
BOT_PID=$!
trap 'kill "$BOT_PID" 2>/dev/null' INT TERM
wait "$BOT_PID"

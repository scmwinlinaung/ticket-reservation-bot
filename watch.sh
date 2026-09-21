#!/bin/bash
# Multi-provider ticket watcher runner
#   ./watch.sh          start continuous watching (config: watch.yaml)
#   ./watch.sh --once   single check of all targets, print status table

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -f "watch.yaml" ]; then
    echo "watch.yaml not found - creating from template..."
    cp watch.yaml.example watch.yaml
    echo "Edit watch.yaml and add your event URLs, then run ./watch.sh again"
    exit 1
fi

python3 -m src.watching --config watch.yaml "$@"

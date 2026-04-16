#!/bin/bash
# InstaAgent — start the menu bar app
set -e
cd "$(dirname "$0")"

# Kill any existing instance
pkill -f "instaagent.app" 2>/dev/null || true
sleep 0.3

echo "Starting InstaAgent menu bar app..."
nohup python3 -m instaagent.app > /tmp/instaagent_py.log 2>&1 &
echo "PID: $!"
echo "Log: /tmp/instaagent_py.log"

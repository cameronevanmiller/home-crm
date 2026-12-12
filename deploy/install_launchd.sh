#!/bin/bash
# Installs a launchd service so the Home CRM server survives reboots and
# logouts -- the "always on" piece needed once this runs on the Mac mini
# instead of a laptop that gets closed.
#
# Run this ON THE MACHINE THAT SHOULD HOST THE APP (e.g. the Mac mini),
# from inside the project folder, after `pip install -r requirements.txt`:
#
#   bash deploy/install_launchd.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PLIST_LABEL="com.homecrm.server"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_LABEL.plist"

if [ ! -x "$REPO_DIR/.venv/bin/uvicorn" ]; then
  echo "No .venv found at $REPO_DIR/.venv -- run this first:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$REPO_DIR/logs"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$PLIST_LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$REPO_DIR/.venv/bin/uvicorn</string>
        <string>app.main:app</string>
        <string>--host</string>
        <string>0.0.0.0</string>
        <string>--port</string>
        <string>8000</string>
    </array>
    <key>WorkingDirectory</key>
    <string>$REPO_DIR</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>$REPO_DIR/logs/server.log</string>
    <key>StandardErrorPath</key>
    <string>$REPO_DIR/logs/server.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load -w "$PLIST_PATH"

echo "Installed and started $PLIST_LABEL."
echo "Logs: $REPO_DIR/logs/server.log"
echo "Also make sure Ollama is set to always run:  brew services start ollama"
echo ""
echo "Useful commands:"
echo "  launchctl list | grep homecrm        # check it's running"
echo "  launchctl unload $PLIST_PATH          # stop it"
echo "  launchctl load -w $PLIST_PATH         # start it again"

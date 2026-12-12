#!/bin/bash
# Installs a launchd job that backs up the database every night at 3:00am
# (keeps the last 14 days in backups/). Run from the project folder:
#
#   bash deploy/install_backup.sh
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PLIST_LABEL="com.homecrm.backup"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_LABEL.plist"

if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
  echo "No .venv found at $REPO_DIR/.venv -- run this first:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$REPO_DIR/logs" "$REPO_DIR/backups"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$PLIST_LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$REPO_DIR/.venv/bin/python</string>
        <string>$REPO_DIR/deploy/backup.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>$REPO_DIR</string>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>3</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>$REPO_DIR/logs/backup.log</string>
    <key>StandardErrorPath</key>
    <string>$REPO_DIR/logs/backup.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load -w "$PLIST_PATH"

echo "Installed $PLIST_LABEL -- backs up nightly at 3:00am to $REPO_DIR/backups/"
echo "Run one now:  launchctl start $PLIST_LABEL   (log: $REPO_DIR/logs/backup.log)"

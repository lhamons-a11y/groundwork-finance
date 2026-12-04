#!/bin/sh
# The resident watcher's Layer 1 as a launchd job on this Mac (gw 2.0/UPDATES_AND_WATCH.md W1, ruled 2026-11-19):
# runner.py tick every 15 minutes. Undo with:  sh scripts/watch/install.sh uninstall
set -e
LABEL=app.groundwork.watch
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${GW_WATCH_PYTHON:-$HOME/gw-engine-venv/bin/python}"
mkdir -p "$HOME/GroundworkWatch" "$HOME/Library/LaunchAgents"
if [ "$1" = "uninstall" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$PY</string><string>$REPO/scripts/watch/runner.py</string><string>tick</string>
  </array>
  <key>StartInterval</key><integer>900</integer>
  <key>RunAtLoad</key><true/>
  <key>LowPriorityIO</key><true/>
  <key>Nice</key><integer>10</integer>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
    <key>GROUNDWORK_VAULT_SERVICE</key><string>Groundwork watch</string>
  </dict>
  <key>StandardOutPath</key><string>$HOME/GroundworkWatch/launchd.out</string>
  <key>StandardErrorPath</key><string>$HOME/GroundworkWatch/launchd.err</string>
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL: runner.py tick every 15 minutes (findings in ~/GroundworkWatch)"

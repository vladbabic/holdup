#!/bin/bash
# Removes everything that install.sh and `holdup --connect` added.
set -uo pipefail
to="$HOME/.holdup"
for client in claude codex; do
  if [ -x "$to/holdup" ]; then "$to/holdup" --disconnect "$client"; fi
done
for name in menu guard; do
  label="com.vladbabic.holdup.$name"
  [ -n "${NO_START:-}" ] || launchctl bootout "gui/$(id -u)/$label" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/$label.plist" "$HOME/Library/Logs/$label.log"
done
rm -rf "${APPS_DIR:-/Applications}/Holdup.app"
rm -f "$to/holdup" "$to/config.json"
rmdir "$to" 2>/dev/null
echo "Removed Holdup. Restart the Claude Code and Codex sessions that are open."

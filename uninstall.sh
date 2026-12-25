#!/bin/bash
# Removes everything that install.sh and `ramq --connect` added.
set -uo pipefail
to="$HOME/.ram-queue"
for client in claude codex; do
  if [ -x "$to/ramq" ]; then "$to/ramq" --disconnect "$client"; fi
done
for name in menu guard; do
  label="com.vladbabic.ram-queue.$name"
  [ -n "${NO_START:-}" ] || launchctl bootout "gui/$(id -u)/$label" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/$label.plist" "$HOME/Library/Logs/$label.log"
done
rm -rf "${APPS_DIR:-/Applications}/RAM Queue.app"
rm -f "$to/ramq" "$to/config.json"
rmdir "$to" 2>/dev/null
echo "Removed RAM Queue. Restart the Claude Code and Codex sessions that are open."

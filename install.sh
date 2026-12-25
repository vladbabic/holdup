#!/bin/bash
# Installs RAM Queue for the current user. Run it again to update.
#   ./install.sh            the queue in ~/.ram-queue and the menu bar app in /Applications
#   ./install.sh --guard    also the guard, which stops the biggest dev server when memory runs critically low
set -euo pipefail
cd "$(dirname "$0")"
to="$HOME/.ram-queue"
apps="${APPS_DIR:-/Applications}"
agents="$HOME/Library/LaunchAgents"

guard=no
for option in "$@"; do
  case "$option" in
    --guard) guard=yes ;;
    *) echo "Unknown option: $option" >&2; exit 2 ;;
  esac
done
[ "$(uname)" = Darwin ] || { echo "RAM Queue works only on a Mac." >&2; exit 1; }
xcrun --find swiftc >/dev/null 2>&1 || { echo "Install Apple's command line tools first: xcode-select --install" >&2; exit 1; }

# start <name> <restart rule> <program> [arguments]: writes a launch agent and starts it
start() {
  local label="com.vladbabic.ram-queue.$1" keep="$2"
  local file="$agents/$label.plist"
  shift 2
  mkdir -p "$agents" "$HOME/Library/Logs"
  rm -f "$file"
  plutil -create xml1 "$file"
  plutil -insert Label -string "$label" "$file"
  plutil -insert ProgramArguments -array "$file"
  for word in "$@"; do plutil -insert ProgramArguments -string "$word" -append "$file"; done
  plutil -insert RunAtLoad -bool true "$file"
  plutil -insert KeepAlive -json "$keep" "$file"
  plutil -insert ProcessType -string Interactive "$file"
  plutil -insert StandardErrorPath -string "$HOME/Library/Logs/$label.log" "$file"
  [ -z "${NO_START:-}" ] || return 0
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  for _ in 1 2 3 4 5; do
    launchctl bootstrap "gui/$(id -u)" "$file" 2>/dev/null && return 0
    sleep 1
  done
  echo "macOS did not start $label" >&2
  return 1
}

mkdir -p "$to"
cp ramq "$to/ramq.new"
chmod 755 "$to/ramq.new"
mv "$to/ramq.new" "$to/ramq"
echo "Building the menu bar app..."
menu/build.sh "$apps" >/dev/null
# After "Quit" the app stays closed until the next login. After a crash it starts again.
start menu '{"SuccessfulExit": false}' "$apps/RAM Queue.app/Contents/MacOS/RAMQueue"
[ "$guard" = no ] || start guard '{"SuccessfulExit": false}' "$to/ramq" --guard

echo "Installed. Now choose which agent uses the queue:"
echo "  ~/.ram-queue/ramq --connect claude"
echo "  ~/.ram-queue/ramq --connect codex"

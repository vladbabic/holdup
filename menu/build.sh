#!/bin/bash
# Builds the menu bar app. Usage: menu/build.sh [folder for the app], default /Applications
# Keep the app in /Applications: macOS 27 did not draw the icon when the app was in ~/Applications.
# SIGN_AS can name a signing certificate. Without it the app gets a local signature, which works on this Mac only.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
app="${1:-/Applications}/RAM Queue.app"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/new.app/Contents/MacOS"
cp "$here/Info.plist" "$work/new.app/Contents/Info.plist"
swiftc -O -target "$(uname -m)-apple-macos14.0" "$here/RAMQueue.swift" -o "$work/new.app/Contents/MacOS/RAMQueue"
codesign --force --sign "${SIGN_AS:--}" "$work/new.app" 2>/dev/null
mkdir -p "$(dirname "$app")"
rm -rf "$app"
mv "$work/new.app" "$app"
# Without this, macOS refuses its notifications.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$app"
echo "$app"

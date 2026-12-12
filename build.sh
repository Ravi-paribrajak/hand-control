#!/bin/bash
# Builds build/HandControl.app from the Swift sources. Needs Xcode or the Command Line Tools.
#   ./build.sh            build
#   ./build.sh --run      build and open
#   ./build.sh --install  build, copy to /Applications (or ~/Applications) and open
set -euo pipefail
cd "$(dirname "$0")"

MODE="${1:-}"
case "$MODE" in
  ""|--run|--install) ;;
  *) echo "Usage: ./build.sh [--run | --install]"; exit 1 ;;
esac

if ! command -v swiftc >/dev/null 2>&1; then
  echo "swiftc not found. Install Apple's Command Line Tools first:"
  echo "  xcode-select --install"
  exit 1
fi

APP="build/HandControl.app"
ARCH="$(uname -m)"

# Build and sign in a temp folder. If this project sits in an iCloud-synced folder (Desktop &
# Documents), iCloud tags the .app with Finder info, and codesign refuses to sign it
# ("resource fork, Finder information, or similar detritus not allowed").
STAGE="$(mktemp -d -t handcontrol)"
trap 'rm -rf "$STAGE"' EXIT
BUILT="$STAGE/HandControl.app"

# Always ${VAR} next to non-ASCII text: macOS's bash 3.2 in a UTF-8 locale otherwise reads
# the "…" as part of the variable name and stops with "ARCH?: unbound variable".
echo "Building Hand Control for ${ARCH}…"
mkdir -p "$BUILT/Contents/MacOS" "$BUILT/Contents/Resources"
cp Info.plist "$BUILT/Contents/Info.plist"

# Custom sound effects (optional): Sounds/whoosh.wav, Sounds/click.wav, …
shopt -s nullglob
for f in Sounds/*.wav Sounds/*.mp3 Sounds/*.aiff Sounds/*.m4a Sounds/*.caf; do
  cp "$f" "$BUILT/Contents/Resources/"
done
shopt -u nullglob

swiftc -O -swift-version 5 \
  -target "${ARCH}-apple-macos13.0" \
  -framework AppKit -framework AVFoundation -framework Vision \
  -framework QuartzCore -framework ApplicationServices \
  Sources/*.swift \
  -o "$BUILT/Contents/MacOS/HandControl"

# Files copied out of an iCloud folder can carry attributes codesign rejects.
xattr -cr "$BUILT" 2>/dev/null || true

# Sign with your Apple Development certificate if you have one, so macOS remembers the
# Accessibility permission across rebuilds. Otherwise ad-hoc sign.
IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | grep -m1 'Apple Development' | sed -E 's/.*"(.*)"/\1/' || true)"
if [ -n "$IDENTITY" ]; then
  codesign --force --sign "$IDENTITY" "$BUILT"
  echo "Signed with: ${IDENTITY}"
else
  codesign --force --sign - "$BUILT"
  echo "Ad-hoc signed (after each rebuild you may need to re-enable it in Accessibility settings)."
fi

rm -rf "$APP"
mkdir -p build
ditto "$BUILT" "$APP"
echo "Done → ${APP}"
[ -z "$MODE" ] && exit 0

# Quit the copy that's already running. Otherwise `open` just brings the OLD version to the front.
if pgrep -x HandControl >/dev/null 2>&1; then
  echo "Quitting the running Hand Control…"
  pkill -x HandControl || true
  for _ in $(seq 1 30); do
    pgrep -x HandControl >/dev/null 2>&1 || break
    sleep 0.1
  done
fi

if [ "$MODE" = "--install" ]; then
  DEST="/Applications"
  if [ ! -w "$DEST" ]; then
    DEST="$HOME/Applications"
    mkdir -p "$DEST"
  fi
  rm -rf "$DEST/HandControl.app"
  ditto "$BUILT" "$DEST/HandControl.app"   # the clean, freshly signed copy
  echo "Installed → ${DEST}/HandControl.app  (open it from Spotlight: “Hand Control”)"
  open "$DEST/HandControl.app"
else
  open "$APP"
fi

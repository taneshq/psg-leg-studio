#!/bin/bash
# Builds "PSG Leg Studio.app" and a .dmg. Run on a Mac: bash packaging/build_mac.sh
# To sign and notarise, set CODESIGN_IDENTITY ("Developer ID Application: ...") and
# NOTARY_PROFILE (made once with: xcrun notarytool store-credentials).
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname)" = Darwin ] || { echo "A Mac app can only be built on a Mac."; exit 1; }
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Install Python 3.11 or newer from python.org first."; exit 1; }
"$PY" -m venv --clear .venv-build
.venv-build/bin/pip install -q --upgrade pip
.venv-build/bin/pip install -q -r requirements.txt pyinstaller pillow
.venv-build/bin/pyinstaller --noconfirm --clean packaging/app.spec
APP="dist/PSG Leg Studio.app"
echo "Checking the built app..."
"$APP/Contents/MacOS/PSG Leg Studio" --selftest
VER=$(.venv-build/bin/python -c 'import psgleg; print(psgleg.__version__)')
DMG="dist/PSG-Leg-Studio-$VER-$(uname -m).dmg"
STAGE=$(mktemp -d)
cp -R "$APP" "$STAGE/"; ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "PSG Leg Studio" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
if [ -n "${CODESIGN_IDENTITY:-}" ] && [ -n "${NOTARY_PROFILE:-}" ]; then
  codesign --force --sign "$CODESIGN_IDENTITY" "$DMG"
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
echo "Done: $DMG"

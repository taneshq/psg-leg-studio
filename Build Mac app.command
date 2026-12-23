#!/bin/bash
# Double-click to make a real Mac app and .dmg in the dist folder.
cd "$(dirname "$0")" || exit 1
exec > >(tee last-build.log) 2>&1
. packaging/python.sh
find_python || { echo "Python could not be found or downloaded."; exit 1; }
if PYTHON="$PY" bash packaging/build_mac.sh; then open dist; else echo "The build failed. Details are in last-build.log."; exit 1; fi

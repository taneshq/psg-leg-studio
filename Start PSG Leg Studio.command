#!/bin/bash
# Double-click to run PSG Leg Studio. The first start downloads what it needs into this folder.
cd "$(dirname "$0")" || exit 1
exec > >(tee last-run.log) 2>&1
stop() { echo; echo "$1"; echo "Details are in last-run.log in this folder."; exit 1; }
. packaging/python.sh
if ! .venv/bin/python -c 'import PyQt6.QtWidgets, numpy, scipy.signal' >/dev/null 2>&1; then
  echo "First start: setting up. This needs the internet and takes a few minutes."
  find_python || stop "Python could not be found or downloaded."
  echo "Using $PY"
  "$PY" -m venv --clear .venv || stop "The Python environment could not be made."
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt || stop "The download did not finish. Check the internet and try again."
fi
echo "Starting PSG Leg Studio. Keep this window open while you use it."
.venv/bin/python run.py "$@" || stop "PSG Leg Studio closed with an error."
echo "Closed normally."

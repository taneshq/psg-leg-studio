# Sets PY to a Python 3.11 or newer. If this computer has none, fetches a private copy into .tools.
ok() { [ -x "$1" ] && "$1" -c 'import sys, venv, ensurepip; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))' >/dev/null 2>&1; }
find_python() {
  PY=""
  for v in 3.13 3.12 3.14 3.11; do
    for d in /opt/homebrew/bin /usr/local/bin "$HOME/.homebrew/bin" "/Library/Frameworks/Python.framework/Versions/$v/bin"; do
      if ok "$d/python$v"; then PY="$d/python$v"; return 0; fi
    done
  done
  local p; p=$(command -v python3 || true)
  if [ -n "$p" ] && ok "$p"; then PY="$p"; return 0; fi
  echo "No suitable Python found. Downloading a private copy (only used by this app)..."
  if [ ! -x .tools/uv ]; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$PWD/.tools" sh || return 1
  fi
  export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
  .tools/uv python install 3.12 && PY=$(.tools/uv python find --managed-python 3.12)
}

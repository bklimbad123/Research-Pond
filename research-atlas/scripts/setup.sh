#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

atlas_python="${ATLAS_PYTHON:-}"
if [[ -z "$atlas_python" ]]; then
  for candidate in python3.12 python3.13 python3.14 python3.11 python3; do
    if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      atlas_python="$candidate"
      break
    fi
  done
fi
if [[ -z "$atlas_python" ]] || ! "$atlas_python" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "Research Pond needs Python 3.11 or newer. Set ATLAS_PYTHON to its executable." >&2
  exit 1
fi
"$atlas_python" -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run build

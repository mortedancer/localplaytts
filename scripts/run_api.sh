#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ -n "${LOCALPLAYTTS_PORT:-}" ]]; then
  case "$LOCALPLAYTTS_PORT" in
    8787|5090|3181|3182|3183)
      echo "port $LOCALPLAYTTS_PORT is reserved; use 41xx (default 4120)" >&2
      exit 1
      ;;
  esac
fi
if [[ ! -d .venv ]]; then
  if command -v python3.10 >/dev/null 2>&1; then
    python3.10 -m venv .venv
  else
    python3 -m venv .venv
  fi
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -q -U pip
python -m pip install -q -r requirements.txt
python -m pip install -q -e .
export LOCALPLAYTTS_HOST="${LOCALPLAYTTS_HOST:-127.0.0.1}"
export LOCALPLAYTTS_PORT="${LOCALPLAYTTS_PORT:-4120}"
exec python -m localplaytts --host "$LOCALPLAYTTS_HOST" --port "$LOCALPLAYTTS_PORT"

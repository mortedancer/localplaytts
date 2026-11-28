#!/usr/bin/env bash
# Thin wrapper around scripts/manage.py (Linux / macOS).
# restart drains the API (POST /admin/drain) and waits --drain-timeout seconds; pass --force to restart anyway.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PY="$ROOT/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi
exec "$PY" "$ROOT/scripts/manage.py" "$@"

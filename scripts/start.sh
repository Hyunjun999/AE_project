#!/usr/bin/env bash
# Start the real desk: backend/server.py with the keys in backend/.env.
#
#   scripts/start.sh               # in the foreground (Ctrl+C stops it)
#   scripts/start.sh --background  # detached; output goes to backend/server.log
#
# Uses .venv/bin/python when the repository has a .venv, otherwise $PYTHON or python3.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/backend"

if [ ! -f .env ]; then
  echo "backend/.env is missing. Copy backend/.env.example to backend/.env and fill in your keys." >&2
  exit 1
fi
PY="${PYTHON:-python3}"
[ -x "$ROOT/.venv/bin/python" ] && PY="$ROOT/.venv/bin/python"

if [ "${1:-}" = "--background" ]; then
  nohup "$PY" server.py >> server.log 2>&1 &
  echo "Desk started in the background (pid $!). Log: backend/server.log"
  echo "Stop it with: kill $!"
else
  exec "$PY" server.py
fi

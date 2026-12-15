#!/usr/bin/env bash
# Start the offline demo desk: sample data, no keys, nothing sent to Naver, Domeggook or the LLM.
#
#   scripts/start_demo.sh            # http://127.0.0.1:8001
#   scripts/start_demo.sh 8011       # another port
#   scripts/start_demo.sh 8011 --keep   # keep the changes made in the last demo session
#
# The database is rebuilt from backend/schema.sql and backend/seed/seed.sql at every start, in
# .demo/desk.db (or DESK_DB if set). backend/.env and backend/agent.db are never touched.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${DEMO_PORT:-8001}"
if [[ "${1:-}" =~ ^[0-9]+$ ]]; then PORT="$1"; shift; fi
export DESK_DB="${DESK_DB:-$ROOT/.demo/desk.db}"
PY="${PYTHON:-python3}"
[ -x "$ROOT/.venv/bin/python" ] && PY="$ROOT/.venv/bin/python"

cd "$ROOT/backend"
exec "$PY" demo_server.py --port "$PORT" "$@"

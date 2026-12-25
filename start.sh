#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"

PY="$ROOT/backend/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "Missing backend virtualenv at $PY" >&2
  exit 1
fi

# Stop existing processes cleanly if running
for name in api worker web; do
  PID_FILE="$LOG_DIR/$name.pid"
  if [[ -f "$PID_FILE" ]]; then
    OLD_PID="$(cat "$PID_FILE" || true)"
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
      kill "$OLD_PID" 2>/dev/null || true
      sleep 1
    fi
    rm -f "$PID_FILE"
  fi
done

WORKER_MODE="${VFLATE_WORKER_MODE:-vps}"
CPU_THREADS="${VFLATE_CPU_THREADS:-1}"

echo "Starting FastAPI backend on http://127.0.0.1:8000 ..."
(
  cd "$ROOT/backend"
  nohup "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 > "$LOG_DIR/api.log" 2>&1 &
  echo $! > "$LOG_DIR/api.pid"
)

echo "Starting Background Worker (mode=$WORKER_MODE, cpu-threads=$CPU_THREADS) ..."
(
  cd "$ROOT/backend"
  nohup "$PY" -m app.worker --mode "$WORKER_MODE" --cpu-threads "$CPU_THREADS" > "$LOG_DIR/worker.log" 2>&1 &
  echo $! > "$LOG_DIR/worker.pid"
)

echo "Starting Next.js Frontend on http://0.0.0.0:3000 ..."
(
  cd "$ROOT/frontend"
  nohup npx next start -H 0.0.0.0 -p 3000 > "$LOG_DIR/web.log" 2>&1 &
  echo $! > "$LOG_DIR/web.pid"
)

echo "Vflate PDF Studio started! Logs in $LOG_DIR"

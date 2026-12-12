#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

if [ -x "$BACKEND_DIR/.venv/bin/python" ]; then
  BACKEND_PY="$BACKEND_DIR/.venv/bin/python"
else
  BACKEND_PY="python3"
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo "[EcoPulse] Installing frontend dependencies..."
  (cd "$FRONTEND_DIR" && npm install)
fi

cleanup() {
  echo ""
  echo "[EcoPulse] Stopping dev servers..."
  [ -n "${BACK_PID:-}" ] && kill "$BACK_PID" 2>/dev/null || true
  [ -n "${FRONT_PID:-}" ] && kill "$FRONT_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[EcoPulse] Starting FastAPI Backend on http://127.0.0.1:8000 ..."
(cd "$BACKEND_DIR" && "$BACKEND_PY" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000) &
BACK_PID=$!

echo "[EcoPulse] Starting Vite Frontend on http://localhost:5173 ..."
(cd "$FRONTEND_DIR" && npm run dev) &
FRONT_PID=$!

echo "Frontend UI : http://localhost:5173"
echo "Backend API : http://127.0.0.1:8000/api/docs"
wait

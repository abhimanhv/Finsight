#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR/backend"

if [[ -x ".venv/bin/uvicorn" ]]; then
  UVICORN_CMD=".venv/bin/uvicorn"
else
  UVICORN_CMD="uvicorn"
fi

echo "Starting FinSight FastAPI backend on 0.0.0.0:8000..."
"$UVICORN_CMD" app.main:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

cleanup() {
  echo "Stopping FinSight FastAPI backend (PID $BACKEND_PID)..."
  kill "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Starting Cloudflare HTTPS tunnel to http://localhost:8000..."
npx --yes cloudflared tunnel --url http://localhost:8000

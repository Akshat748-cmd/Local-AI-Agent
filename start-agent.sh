#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_PYTHON="$BACKEND_DIR/.venv/bin/python"
RUN_DIR="$ROOT_DIR/data/run"
LOGS_DIR="$ROOT_DIR/data/logs"

NO_BROWSER=0
FORCE_DEV=0

for arg in "$@"; do
  case "$arg" in
    --no-browser)
      NO_BROWSER=1
      ;;
    --dev)
      FORCE_DEV=1
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--no-browser] [--dev]" >&2
      exit 1
      ;;
  esac
done

if [ ! -x "$VENV_PYTHON" ]; then
  echo "[ERROR] Python virtual environment not found at: $VENV_PYTHON" >&2
  exit 1
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo "[ERROR] Frontend dependencies not found at: $FRONTEND_DIR/node_modules" >&2
  exit 1
fi

mkdir -p "$RUN_DIR" "$LOGS_DIR"

# 1. Check Ollama
if curl -fsS --max-time 2 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
  echo "[OK] Ollama is reachable at http://127.0.0.1:11434"
else
  echo "Start Ollama first"
fi

# 2. Start Backend
echo "Starting FastAPI backend on http://127.0.0.1:8000..."
(
  cd "$BACKEND_DIR"
  nohup "$VENV_PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 \
    >"$LOGS_DIR/backend.stdout.log" 2>"$LOGS_DIR/backend.stderr.log" &
  echo $! >"$RUN_DIR/backend.pid"
)

# 3. Start Frontend
if [ "$FORCE_DEV" -eq 0 ] && [ -d "$FRONTEND_DIR/.next" ]; then
  FRONTEND_MODE="start"
else
  FRONTEND_MODE="dev"
fi

echo "Starting Next.js frontend (mode: $FRONTEND_MODE) on http://127.0.0.1:3000..."
(
  cd "$FRONTEND_DIR"
  nohup npm run "$FRONTEND_MODE" \
    >"$LOGS_DIR/frontend.stdout.log" 2>"$LOGS_DIR/frontend.stderr.log" &
  echo $! >"$RUN_DIR/frontend.pid"
)

# 4. Wait up to 60s for backend /api/health
READY=0
for _ in $(seq 1 60); do
  if curl -fsS --max-time 2 "http://127.0.0.1:8000/api/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done

if [ "$READY" -ne 1 ]; then
  echo "[ERROR] Backend failed to respond on http://127.0.0.1:8000/api/health within 60s." >&2
  echo "Check logs: $LOGS_DIR/backend.stderr.log" >&2
  exit 1
fi

echo "[OK] Backend is healthy at http://127.0.0.1:8000/api/health"
echo "[OK] Frontend is starting at http://127.0.0.1:3000"
echo "Logs: $LOGS_DIR"

if [ "$NO_BROWSER" -eq 0 ] && command -v open >/dev/null 2>&1; then
  open "http://127.0.0.1:3000"
fi

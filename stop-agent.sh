#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
RUN_DIR="$ROOT_DIR/data/run"

stop_pid_file() {
  local name="$1"
  local pid_file="$2"

  if [ ! -f "$pid_file" ]; then
    echo "[INFO] No PID file found for $name ($pid_file)"
    return 0
  fi

  local pid
  pid="$(tr -d '[:space:]' <"$pid_file" || true)"
  if [ -z "$pid" ]; then
    rm -f "$pid_file"
    return 0
  fi

  if kill -0 "$pid" 2>/dev/null; then
    echo "Stopping $name (PID $pid)..."
    kill -TERM "$pid" 2>/dev/null || true

    local waited=0
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 10 ]; do
      sleep 1
      waited=$((waited + 1))
    done

    if kill -0 "$pid" 2>/dev/null; then
      echo "Force killing $name (PID $pid)..."
      kill -KILL "$pid" 2>/dev/null || true
    fi
    echo "[OK] $name stopped."
  else
    echo "[INFO] $name (PID $pid) was already stopped."
  fi

  rm -f "$pid_file"
}

stop_pid_file "Backend" "$RUN_DIR/backend.pid"
stop_pid_file "Frontend" "$RUN_DIR/frontend.pid"

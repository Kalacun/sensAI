#!/usr/bin/env bash
#
# deploy_local.sh — restart the sensAI inference server on the local machine.
#
# Invoked by the `deploy` job in .github/workflows/release.yml, which runs on a
# self-hosted GitHub Actions runner installed on the local server. The hosted
# runners cannot reach a private local machine, so the runner lives *on* the
# deploy target and this script does the actual rollout:
#
#   1. (re)create a virtualenv and install webapp dependencies
#   2. stop the previously deployed server (PID file)
#   3. start the new build in the background (no --port: runs without the STM32
#      attached; the move-classifier still loads and /health stays serveable)
#   4. smoke-test the /health endpoint, fail the deploy if it never comes up
#
# Idempotent: safe to run on every push to the release branch.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${SENSAI_VENV:-$REPO_ROOT/.venv-deploy}"
RUN_DIR="${SENSAI_RUN_DIR:-$REPO_ROOT/.run}"
PID_FILE="$RUN_DIR/sensai.pid"
LOG_FILE="$RUN_DIR/sensai.log"
HOST="${SENSAI_HOST:-127.0.0.1}"
PORT="${SENSAI_PORT:-5000}"
HEALTH_URL="http://${HOST}:${PORT}/health"

mkdir -p "$RUN_DIR"

echo "==> Deploying sensAI from $REPO_ROOT"

# 1. dependencies -----------------------------------------------------------
if [ ! -d "$VENV_DIR" ]; then
  echo "==> Creating virtualenv at $VENV_DIR"
  python3 -m venv "$VENV_DIR"
fi
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"
python -m pip install --upgrade pip >/dev/null
pip install -r "$REPO_ROOT/webapp/requirements.txt"

# 2. stop the old server ----------------------------------------------------
if [ -f "$PID_FILE" ]; then
  OLD_PID="$(cat "$PID_FILE")"
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "==> Stopping previous server (PID $OLD_PID)"
    kill "$OLD_PID" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$OLD_PID" 2>/dev/null || break
      sleep 0.5
    done
    kill -9 "$OLD_PID" 2>/dev/null || true
  fi
  rm -f "$PID_FILE"
fi

# 3. start the new server ---------------------------------------------------
echo "==> Starting server on ${HOST}:${PORT}"
cd "$REPO_ROOT/webapp"
nohup python server.py --host "$HOST" --http-port "$PORT" >"$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" >"$PID_FILE"
echo "==> Server started (PID $NEW_PID), log → $LOG_FILE"

# 4. health check -----------------------------------------------------------
# Cold start imports torch and loads the model, which can take a while on the
# first deploy into a fresh venv, so we give it a generous window.
echo "==> Waiting for $HEALTH_URL"
for attempt in $(seq 1 90); do
  if ! kill -0 "$NEW_PID" 2>/dev/null; then
    echo "!! Server process died during startup. Last log lines:"
    tail -n 30 "$LOG_FILE" || true
    exit 1
  fi
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    echo "==> Health check passed:"
    curl -fsS "$HEALTH_URL"
    echo
    echo "==> Deploy OK"
    exit 0
  fi
  sleep 1
done

echo "!! Health check never passed after 90s. Last log lines:"
tail -n 30 "$LOG_FILE" || true
exit 1

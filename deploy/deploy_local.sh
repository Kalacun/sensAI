#!/usr/bin/env bash
# Restart the local sensAI demo server; does not configure public hosting.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Resolve relative overrides before changing directory.
cd "$REPO_ROOT"
VENV_DIR="${SENSAI_VENV:-$REPO_ROOT/.venv-deploy}"
RUN_DIR="${SENSAI_RUN_DIR:-$REPO_ROOT/.run}"
mkdir -p "$RUN_DIR"
RUN_DIR="$(cd "$RUN_DIR" && pwd)"
PID_FILE="$RUN_DIR/sensai.pid"
LOG_FILE="$RUN_DIR/sensai.log"
SENSAI_BIND_HOST="${SENSAI_HOST:-127.0.0.1}"
SENSAI_HTTP_PORT="${SENSAI_PORT:-5000}"
HEALTH_HOST="$SENSAI_BIND_HOST"
case "$HEALTH_HOST" in
  0.0.0.0) HEALTH_HOST=127.0.0.1 ;;
  ::) HEALTH_HOST='[::1]' ;;
  *:*) HEALTH_HOST="[$HEALTH_HOST]" ;;
esac
HEALTH_URL="http://${HEALTH_HOST}:${SENSAI_HTTP_PORT}/health"

if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi
VENV_DIR="$(cd "$VENV_DIR" && pwd)"
PYTHON="$VENV_DIR/bin/python"
"$PYTHON" -m pip install -r "$REPO_ROOT/webapp/requirements.txt"
# Validate assets before interrupting a working server.
"$PYTHON" - <<'PY'
from pathlib import Path
from webapp.server import load_model
load_model('DilatedCNN', Path('training/runs/move_classifier/weights/DilatedCNN_best.pt'),
           Path('training/dataset.npz'))
PY

if [ -f "$PID_FILE" ]; then
  OLD_PID="$(cat "$PID_FILE")"
  case "$OLD_PID" in
    ''|*[!0-9]*) echo 'Invalid PID file; inspect it before retrying.' >&2; exit 1 ;;
  esac
  if [ "$OLD_PID" -le 1 ]; then
    echo 'Refusing unsafe PID.' >&2
    exit 1
  fi
  if kill -0 "$OLD_PID" 2>/dev/null; then
    OLD_COMMAND="$(ps -p "$OLD_PID" -o args=)"
    case "$OLD_COMMAND" in
      *"$REPO_ROOT/webapp/server.py"*) ;;
      *) echo 'PID does not identify this server; inspect it before retrying.' >&2; exit 1 ;;
    esac
    kill "$OLD_PID"
    for _ in $(seq 1 20); do
      kill -0 "$OLD_PID" 2>/dev/null || break
      sleep 0.5
    done
    if kill -0 "$OLD_PID" 2>/dev/null; then
      echo 'Previous server did not stop; inspect it before retrying.' >&2
      exit 1
    fi
  fi
  rm -f "$PID_FILE"
fi

# Clearing the runner tracking ID keeps this intentional background service alive
# after a self-hosted Actions job exits. PID and logs remain in RUN_DIR.
RUNNER_TRACKING_ID="" nohup "$PYTHON" "$REPO_ROOT/webapp/server.py" \
  --host "$SENSAI_BIND_HOST" --http-port "$SENSAI_HTTP_PORT" >"$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" >"$PID_FILE"
cleanup_failed_start() {
  kill "$NEW_PID" 2>/dev/null || true
  rm -f "$PID_FILE"
}
trap cleanup_failed_start EXIT
trap 'exit 1' HUP INT TERM

for _ in $(seq 1 90); do
  if ! kill -0 "$NEW_PID" 2>/dev/null; then
    echo 'Server process died during startup.' >&2
    tail -n 30 "$LOG_FILE" || true
    exit 1
  fi
  if curl --max-time 2 -fsS "$HEALTH_URL" | "$PYTHON" -c \
    'import json,sys; d=json.load(sys.stdin); sys.exit(not (d.get("status")=="ok" and d.get("model_loaded") is True))' \
    >/dev/null 2>&1; then
    # Catch address-in-use failures even if another server answers the endpoint.
    sleep 1
    if kill -0 "$NEW_PID" 2>/dev/null; then
      trap - EXIT HUP INT TERM
      echo "Deploy OK: $HEALTH_URL (PID $NEW_PID); log: $LOG_FILE"
      exit 0
    fi
  fi
  sleep 1
done

echo 'Health check did not pass within the startup window.' >&2
tail -n 30 "$LOG_FILE" || true
exit 1

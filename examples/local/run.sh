#!/bin/sh
# agentgateway + a fake Telegram that taps the buttons + switchboard + a scripted agent, all on 127.0.0.1.
# Run from the repository root. Needs uv, Node (npx) and an agentgateway binary (AGENTGATEWAY, default ./agentgateway).
# Uses ports 3000, 8000, 8081 and 9109 and agentgateway's own stats ports. Stops everything it started.
set -eu
export DEMO_DIR="$(mktemp -d)"
export DEMO_GATEWAY_KEY=demo-key SWITCHBOARD_TOKEN=demo-token DEMO_BOT_TOKEN=demo-bot DEMO_APPROVER_ID=4242
export SWITCHBOARD_CONFIG=examples/local/switchboard.yaml SWITCHBOARD_TELEGRAM_API=http://127.0.0.1:8081
pids="" phone=""
# The fake Telegram holds a long poll open and would linger after a plain kill, so it gets SIGKILL.
trap 'kill $pids 2>/dev/null || true; [ -z "$phone" ] || kill -9 $phone 2>/dev/null || true' EXIT

wait_for() { # port
  uv run --frozen python - "$1" <<'PY'
import socket, sys, time
for _ in range(600):
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[1])), 1).close()
        sys.exit(0)
    except OSError:
        time.sleep(0.2)  # derive: 600 tries at 0.2 s give a slow first start two minutes
sys.exit(f"nothing listens on port {sys.argv[1]}; see the logs in the demo directory")
PY
}

uv sync --frozen --quiet
for port in 3000 8000 8081 9109; do
  uv run --frozen python -c 'import socket, sys; sys.exit(socket.socket().connect_ex(("127.0.0.1", int(sys.argv[1]))) != 0)' "$port" &&
    { echo "port $port is in use; stop what listens there first" >&2; exit 1; }
done
"${AGENTGATEWAY:-./agentgateway}" -f examples/local/gateway.yaml > "$DEMO_DIR/gateway.log" 2>&1 &
pids="$pids $!"
.venv/bin/python tests/smoke/telegram.py > "$DEMO_DIR/telegram.log" 2>&1 &
phone=$!
wait_for 3000
wait_for 8081
.venv/bin/switchboard > "$DEMO_DIR/switchboard.log" 2>&1 &
pids="$pids $!"
wait_for 8000
uv run --frozen python examples/local/agent.py
echo
echo "--- audit log ($DEMO_DIR/switchboard.log) ---"
grep '"event"' "$DEMO_DIR/switchboard.log"

#!/bin/bash
# Stops GrokBot's poller and its supervisor. The offset is saved, so no Telegram message is lost.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}
[ -f "$D/supervisor.pid" ] && kill "$(cat "$D/supervisor.pid")" 2>/dev/null
pkill -f "$S/supervise.sh" 2>/dev/null; pkill -f "$S/poller.py" 2>/dev/null
for i in $(seq 1 20); do pgrep -f "$S/poller.py" >/dev/null || break; sleep 0.5; done
rm -f "$D/supervisor.pid"
pgrep -f "$S/poller.py" >/dev/null && { echo "still running"; exit 1; }
echo stopped

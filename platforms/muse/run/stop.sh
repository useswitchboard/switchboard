#!/bin/bash
# Stops Muse's poller and its supervisor, and turns off the first hook's "poller down" check.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}
rm -f "$D/muse/enabled"
[ -f "$D/supervisor.pid" ] && kill "$(cat "$D/supervisor.pid")" 2>/dev/null
rm -f "$D/supervisor.pid"
pkill -f "$S/poller.py" 2>/dev/null
for _ in 1 2 3 4 5; do pgrep -f "$S/poller.py" >/dev/null || break; sleep 1; done
echo stopped

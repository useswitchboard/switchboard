#!/bin/bash
# Keeps Muse's poller running: restarts it when it exits, with a growing pause (5s up to 5 min, back to 5s after
# 10 healthy minutes). Stops for good when the poller says it can't run here: exit 2 (no token: the Muse connection
# isn't saved) or exit 3 (another poller holds the lock). start.sh runs this in the background; stop.sh ends it.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}; mkdir -p "$D"
echo $$ > "$D/supervisor.pid"
trap 'kill "$child" 2>/dev/null; rm -f "$D/supervisor.pid"; exit 0' TERM INT
pause=5
while :; do
  started=$(date +%s)
  python3 -I "$S/poller.py" & child=$!
  wait "$child"; code=$?
  if [ "$code" -eq 2 ] || [ "$code" -eq 3 ]; then
    echo "$(date -u +%FT%TZ) poller exited with $code (can't run here); not restarting" >&2
    rm -f "$D/supervisor.pid"; exit "$code"
  fi
  [ $(( $(date +%s) - started )) -ge 600 ] && pause=5
  echo "$(date -u +%FT%TZ) poller exited with $code; restarting in ${pause}s" >&2
  sleep "$pause"; pause=$(( pause * 2 )); [ "$pause" -gt 300 ] && pause=300
done

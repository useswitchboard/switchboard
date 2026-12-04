#!/bin/bash
# Starts Muse's poller (the bot's only Telegram poller) under run/supervise.sh, detached, if it isn't running yet.
# The token comes from the Muse connection custom.telegram-bot, never from the environment. Also turns on the first
# hook's "poller down" check (muse/enabled), so the Muse restarts it after its computer is replaced.
# Logs: relay.log and relay.err in the state dir (the repo, by default).
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}; mkdir -p "$D/muse"
touch "$D/muse/enabled"
if [ -f "$D/supervisor.pid" ] && kill -0 "$(cat "$D/supervisor.pid")" 2>/dev/null; then echo already running; exit 0; fi
pgrep -f "$S/poller.py" >/dev/null && { echo "already running (without a supervisor: run stop.sh, then start.sh)"; exit 0; }
setsid nohup bash "$S/supervise.sh" >> "$D/relay.log" 2>> "$D/relay.err" < /dev/null & echo started

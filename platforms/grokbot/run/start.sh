#!/bin/bash
# Starts GrokBot's poller (the bot's only Telegram poller) under run/supervise.sh, in the background, if it isn't
# running yet. The supervisor restarts it if it crashes. Needs TELEGRAM_BOT_TOKEN, RELAY_WEBHOOK_URL and
# RELAY_WEBHOOK_SECRET in the environment. Logs: relay.log and relay.err in the state dir (the repo, by default).
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}; mkdir -p "$D"
if [ -f "$D/supervisor.pid" ] && kill -0 "$(cat "$D/supervisor.pid")" 2>/dev/null; then echo already running; exit 0; fi
pgrep -f "$S/poller.py" >/dev/null && { echo "already running (without a supervisor: run stop.sh, then start.sh)"; exit 0; }
nohup bash "$S/supervise.sh" >> "$D/relay.log" 2>> "$D/relay.err" < /dev/null & echo started

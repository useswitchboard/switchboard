#!/bin/bash
# GrokBot install, in one command (setup steps 1, 2 and 4). Run it from the cloned repo with the setup environment:
#   TELEGRAM_BOT_TOKEN (from the Grok Bot secret), RELAY_WEBHOOK_URL, RELAY_WEBHOOK_SECRET [, RELAY_PLATFORM=grokbot]
#   bash platforms/grokbot/run/install.sh [--migrate-from <old install dir>]
# It moves an older install's state over, stops every other poller of this bot, checks the token, network, webhook
# and avatar (relay/doctor.py), renders the avatar preview, starts the supervised poller and checks it stays up.
# Last line: INSTALLED, or FAILED: <reason>. Never prints the token or the webhook secret.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}; mkdir -p "$D"
export RELAY_PLATFORM=${RELAY_PLATFORM:-grokbot}
fail() { echo "FAILED: $*"; exit 1; }

OLD=""
[ "$1" = "--migrate-from" ] && OLD=$2
[ -z "$OLD" ] && [ -d /workspace/telegram-relay-kit ] && [ "$(cd /workspace/telegram-relay-kit && pwd)" != "$R" ] && OLD=/workspace/telegram-relay-kit

# 1. An older install (relay.py): stop it and anything that restarts it, then bring its state over.
pkill -f '/relay\.py' 2>/dev/null && echo "ok: stopped an old relay.py"
pkill -f 'forwarder\.py' 2>/dev/null && echo "ok: stopped an old forwarder.py"
if [ -n "$OLD" ] && [ -d "$OLD" ]; then
  for f in access.json offset routes.json context.json avatar.png direct_routes.json direct_names.json direct_setup.json; do
    if [ -f "$OLD/$f" ] && [ ! -f "$D/$f" ]; then cp -p "$OLD/$f" "$D/$f" && echo "ok: moved $f from $OLD"; fi
  done
  for dir in sessions direct; do
    if [ -d "$OLD/$dir" ] && [ ! -d "$D/$dir" ]; then cp -rp "$OLD/$dir" "$D/$dir" && echo "ok: moved $dir/ from $OLD"; fi
  done
  chmod 600 "$D"/*.json 2>/dev/null; [ -d "$D/direct" ] && chmod 700 "$D/direct" && chmod 600 "$D"/direct/* 2>/dev/null
fi

# 2. Only one poller per token: stop ours (it restarts below on the current code).
bash "$S/stop.sh" >/dev/null && echo "ok: no Switchboard poller running"

# 3. Token, network, webhook and avatar.
out=$(python3 -I "$R/relay/doctor.py" grokbot); word=$(echo "$out" | tail -n1)
echo "$out" | sed '$d'
[ "$word" = OK ] || fail "$word"

# 4. The avatar, fitted to Telegram's circle: look at the preview before the owner claims the bot.
AV=${RELAY_AVATAR:-$D/avatar.png}
mkdir -p "$D/media"
if python3 -I "$R/relay/avatar.py" fit "$AV" "$D/media/avatar.fitted.png" >/dev/null 2>&1; then
  echo "ok: avatar preview: $D/media/avatar.fitted.preview.png"
else
  fail "the avatar picture can't be read: save a PNG at $D/avatar.png"
fi

# 5. Start it, and check it stays up without new errors.
errs=$( [ -f "$D/relay.err" ] && wc -c < "$D/relay.err" || echo 0 )
bash "$S/start.sh" >/dev/null
sleep "${RELAY_INSTALL_WAIT:-6}"
pgrep -f "$S/poller.py" >/dev/null || fail "the poller stopped: $(tail -c +$((errs + 1)) "$D/relay.err" 2>/dev/null | tail -n 3)"
new=$(tail -c +$((errs + 1)) "$D/relay.err" 2>/dev/null | grep -iE 'error|traceback|failed' | tail -n 3)
[ -n "$new" ] && fail "relay.err: $new"
echo "ok: poller running (supervised)"
echo INSTALLED

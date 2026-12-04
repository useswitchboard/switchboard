#!/bin/bash
# Muse install, in one command. Run it on the Muse's computer, from the cloned repo, once the Muse connection
# custom.telegram-bot holds the bot token (credentials.request_api_access; the token never enters the environment):
#   bash platforms/muse/run/install.sh
# It stops a running Switchboard poller, checks the token, network and avatar (relay/doctor.py muse), renders the
# avatar preview, starts the supervised poller and checks it stays up, and writes the main hook's script.
# Last line: INSTALLED, or FAILED: <reason>. Never prints the token.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd); D=${RELAY_STATE_DIR:-$R}; mkdir -p "$D"
export RELAY_PLATFORM=${RELAY_PLATFORM:-muse}
[ -z "$TELEGRAM_BOT_TOKEN" ] && export RELAY_TOKEN_CREDENTIAL=${RELAY_TOKEN_CREDENTIAL:-custom.telegram-bot}
fail() { echo "FAILED: $*"; exit 1; }

# 1. Only one poller per token: stop ours (it restarts below on the current code).
bash "$S/stop.sh" >/dev/null && echo "ok: no Switchboard poller running"

# 2. Token, network and avatar.
out=$(python3 -I "$R/relay/doctor.py" muse); word=$(echo "$out" | tail -n1)
echo "$out" | sed '$d'
[ "$word" = OK ] || fail "$word"

# 3. The avatar, fitted to Telegram's circle: look at the preview before the owner claims the bot.
AV=${RELAY_AVATAR:-$D/avatar.png}
mkdir -p "$D/media"
if python3 -I "$R/relay/avatar.py" fit "$AV" "$D/media/avatar.fitted.png" >/dev/null 2>&1; then
  echo "ok: avatar preview: $D/media/avatar.fitted.preview.png"
else
  fail "the avatar picture can't be read: save a PNG at $D/avatar.png"
fi

# 4. Start it, and check it stays up without new errors.
errs=$( [ -f "$D/relay.err" ] && wc -c < "$D/relay.err" || echo 0 )
bash "$S/start.sh" >/dev/null
sleep "${RELAY_INSTALL_WAIT:-6}"
pgrep -f "$S/poller.py" >/dev/null || fail "the poller stopped: $(tail -c +$((errs + 1)) "$D/relay.err" 2>/dev/null | tail -n 3)"
new=$(tail -c +$((errs + 1)) "$D/relay.err" 2>/dev/null | grep -iE 'error|traceback|failed' | tail -n 3)
[ -n "$new" ] && fail "relay.err: $new"
echo "ok: poller running (supervised)"
echo INSTALLED

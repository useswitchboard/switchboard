#!/bin/bash
# Updates Switchboard and restarts the poller on the new code. Run it with the same environment as at setup
# (TELEGRAM_BOT_TOKEN, RELAY_WEBHOOK_URL, RELAY_WEBHOOK_SECRET). The offset is saved, so no message is lost.
# The telegram-relay MCP server (replies only) loads its code when Grok Bot starts it: restart it too if replies changed.
set -e
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd)
git -C "$R" pull --ff-only
bash "$S/stop.sh"
bash "$S/start.sh"

#!/bin/bash
# Pulls the latest Switchboard and restarts Muse's poller on it.
S=$(cd "$(dirname "$0")" && pwd); R=$(cd "$S/../../.." && pwd)
git -C "$R" pull --ff-only && bash "$S/stop.sh" && bash "$S/start.sh"

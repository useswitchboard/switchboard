# Switchboard's Muse hook detector. Sourced (not run) by the stub cli.py writes to ~/hooks/scripts/<lane>.sh, after
# `source "$HATCH_HOOK_RUNTIME"` (which gives wake, silent and log), with SB_QUEUE (the lane), SB_FIRST (the first
# lane) and SB_STATE set. Muse runs it every few seconds. It only looks at files: no network, no token. It ends with
# exactly one wake or silent:
#   silent  when a worker is still answering this lane (it takes new events itself before it finishes), unless it
#           has been at it for 3 minutes (then it probably died: a new one starts)
#   wake    when the lane has an event it hasn't woken for yet, or events have waited 5 min since the last wake
#   wake    (first lane only) when the poller is down while Switchboard is on, at most every 5 min
#   silent  otherwise
Q="$SB_STATE/muse/q/$SB_QUEUE"
BUSY="$SB_STATE/muse/busy/$SB_QUEUE"
ST="$HOME/hooks/state/switchboard"
mkdir -p "$ST"
W="$ST/$SB_QUEUE.woke"
DRY=${HATCH_HOOK_DRY_RUN:-0}

mark() {   # remember a wake; dry runs change nothing
  if [ "$DRY" != "1" ]; then printf '%s\n' "$2" > "$1"; fi
}
age() {    # seconds since a file was written (a big number when it's missing)
  if [ -e "$1" ]; then echo $(( $(date +%s) - $(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1") )); else echo 999999; fi
}

files=$(ls -1 "$Q" 2>/dev/null | grep -E '^[0-9]+\.json$' | sort || true)
count=$(printf '%s' "$files" | grep -c . || true)
newest=$(printf '%s\n' "$files" | tail -n 1)
last=$(cat "$W" 2>/dev/null || true)

down=0
if [ "$SB_QUEUE" = "${SB_FIRST:-switchboard-1}" ] && [ -e "$SB_STATE/muse/enabled" ]; then
  if flock -n "$SB_STATE/poll.lock" true 2>/dev/null; then down=1; fi
fi

if [ -n "$newest" ] && [ "$(age "$BUSY")" -lt 180 ]; then
  silent "worker busy" "{\"waiting\":$count}"
elif [ -n "$newest" ] && [ "$newest" != "$last" ]; then
  mark "$W" "$newest"
  wake "telegram" "{\"lane\":\"$SB_QUEUE\",\"waiting\":$count}"
elif [ -n "$newest" ] && [ "$(age "$W")" -ge 300 ]; then
  mark "$W" "$newest"
  wake "telegram (still waiting)" "{\"lane\":\"$SB_QUEUE\",\"waiting\":$count}"
elif [ "$down" = "1" ] && [ "$(age "$ST/down")" -ge 300 ]; then
  mark "$ST/down" "$(date +%s)"
  log "poller down" "{\"lane\":\"$SB_QUEUE\"}"
  wake "poller down" "{\"lane\":\"$SB_QUEUE\",\"waiting\":$count}"
else
  silent "nothing new" "{\"waiting\":$count}"
fi

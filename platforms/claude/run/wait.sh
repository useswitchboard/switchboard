#!/bin/bash
# The wake-up loop is wait.py (it prints the ACTIONS the router runs). This wrapper keeps the old path working.
exec python3 -I "$(dirname "$0")/wait.py" "$@"

#!/usr/bin/env python3
"""Switchboard Chat's connector as a local stdio MCP server, for MCP directories that list a server by running it
(Glama runs `python3 -m server.connector.local` in Docker to check it and score its tools).

Switchboard Chat is a hosted service: the connector is at /mcp on the hosted address (server/config.py HOSTED). This server
answers initialize and tools/list exactly as the hosted connector does (the same name, instructions, tools and descriptions,
built from the same code), and every tool call answers how to connect the hosted connector. No bot, no network, no
credentials: it only reads the repo.

Run it: python3 -m server.connector.local (newline-delimited JSON-RPC on stdin and stdout). Stdlib only.
"""
import json, os, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server.config import HOSTED  # noqa: E402

STATE = tempfile.mkdtemp(prefix="switchboard-local-")
os.environ.setdefault("CLOUD_PUBLIC_URL", HOSTED)   # the listing is the hosted connector's: its links and icon
os.environ["CLOUD_STATE_DIR"] = STATE

from server import app  # noqa: E402
from server.hosted.start import H  # noqa: E402
from server.apps.telegram.bot import TelegramBot  # noqa: E402

CALL_TEXT = (f"Switchboard Chat runs as a hosted service, so this local copy only lists its tools. To use it, connect "
             f"{HOSTED}/mcp, or ask your agent to follow {HOSTED}/setup.md.")


class Listing(H):
    """What the hosted connector answers someone who may only list its tools (H.list_only), kept instead of sent."""
    def __init__(self): self.list_only(b'{"id": 1, "method": "tools/list"}')
    def _json(self, obj, extra=None): self.tools = obj["result"]["tools"]


def tools():
    """The tools Claude sees on the hosted connector: one offline bot's, as every bot lists the same ones."""
    t = TelegramBot("0", "0:local", os.path.join(STATE, "bot"), lambda *a: None)
    t.extra_tools, t.extra_args = app.ACCOUNT_EXTRAS   # as server/app.py hands every bot it starts
    app.BOTS["0"] = t
    return Listing().tools


def handle(msg, listed):
    """One JSON-RPC message -> the response, or None for a notification."""
    method, mid, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None: return None
    if method == "initialize":
        pv = p.get("protocolVersion")
        result = {"protocolVersion": pv if pv in app.PROTOCOLS else app.PROTOCOLS[-1], "capabilities": {"tools": {}},
                  "serverInfo": app.server_info(), "instructions": app.INSTRUCTIONS}
    elif method == "ping": result = {}
    elif method == "tools/list": result = {"tools": listed}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": CALL_TEXT}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    listed = tools()
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        try: msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            out = [r for r in (handle(m, listed) for m in msg) if r] if isinstance(msg, list) else handle(msg, listed)
        if out:
            sys.stdout.write(json.dumps(out) + "\n"); sys.stdout.flush()


if __name__ == "__main__":
    main()

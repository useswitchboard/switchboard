"""A stand-in for what Claude Code's cloud environment gives a session: get_session, as a stdio MCP server.

Without it Claude stops at the first step of the setup, or makes up a session id."""
import json, sys

SESSION = "session_01AiDecisionTest"
TOOL = {"name": "get_session", "description": "This session: its id and title.", "inputSchema": {"type": "object", "properties": {}}}


def answer(method, params):
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}}, "serverInfo": {"name": "session", "version": "1"}}
    if method == "tools/list": return {"tools": [TOOL]}
    if method == "tools/call": return {"content": [{"type": "text", "text": json.dumps({"id": SESSION, "title": "Start Switchboard"})}]}
    return {}


if __name__ == "__main__":
    for line in sys.stdin:
        m = json.loads(line)
        if m.get("id") is None: continue   # a notification
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": answer(m["method"], m.get("params") or {})}), flush=True)

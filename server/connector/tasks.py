"""MCP tasks (protocol 2026-07-28, the io.modelcontextprotocol/tasks extension), for Claude Duet's waker.

A waker that holds a tool call open stops for good when Claude ends its session's process in the middle of one: nothing starts
it again. A task has no call to lose: wake_duet comes back at once, Claude asks for the task's state (tasks/get) by itself,
and the result brings the session back. The task lives with the bot (Bot.wake_task), so a restart of this server doesn't end
it: here is only what the protocol says. Stdlib only."""
import datetime, time

PROTOCOL = "2026-07-28"
EXT = "io.modelcontextprotocol/tasks"
NOW = "io.modelcontextprotocol/model-immediate-response"   # what the model reads when a call became a task
POLL_MS = 1000


def about(params):
    """What a request says of its app: (protocol version, whether it takes tasks, the app's name and version)."""
    m = (params or {}).get("_meta") or {}
    caps, app = m.get("io.modelcontextprotocol/clientCapabilities") or {}, m.get("io.modelcontextprotocol/clientInfo") or {}
    return m.get("io.modelcontextprotocol/protocolVersion"), EXT in (caps.get("extensions") or {}), app


def _iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def view(task_id, created, ttl_s, text=None):
    """A task as the protocol shows it: working, or completed with this text."""
    v = {"taskId": task_id, "status": "working" if text is None else "completed", "createdAt": _iso(created),
         "lastUpdatedAt": _iso(time.time()), "ttlMs": int(ttl_s * 1000), "pollIntervalMs": POLL_MS}
    if text is not None: v["result"] = {"resultType": "complete", "content": [{"type": "text", "text": text}]}
    return v

"""The agent under test: the `claude` command line, locked to the local test server and the stand-in session tools.

It has no built-in tools and none of the person's settings, and it's stopped at once if it reports any other MCP server or
tool: the machine may have the real Switchboard connector, which a test must never reach."""
import json, os, re, signal, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVERS = ("switchboard", "session")
PROMPT = "Start Switchboard"
ENVIRONMENT = "This environment has no shell. Its MCP_TOOL_TIMEOUT is 300000."
# the person's login; every other setting of Claude, and every token of ours, stays out
LOGIN = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
DROP = ("CLAUDE", "ANTHROPIC_", "MCP_", "TELEGRAM_", "WHATSAPP_", "MANAGER_", "RELAY_", "CLOUD_", "RENDER_", "DATABASE_", "POSTHOG_")


# Claude Code shortens long tool descriptions, and next_events' guide is one. With tool search, which is on by default, a tool's
# description may have 16,384 characters. Without built-in tools, as here, there's no tool search, and the limit is 4,096.
# So the test sets the limit a usual session has. (code.claude.com/docs/en/env-vars, CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH)
GUIDE_LIMIT, SINCE = 16384, (2, 1, 280)   # the first version that has the setting


def environment(env, guide_limit=GUIDE_LIMIT):
    """The environment for claude, from the person's own."""
    out = {k: v for k, v in env.items() if k in LOGIN or not k.startswith(DROP)}
    return dict(out, MCP_CONNECTION_NONBLOCKING="0", MCP_TOOL_TIMEOUT="300000", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
                CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH=str(guide_limit))


def unexpected(init):
    """What Claude has that this test didn't give it: other MCP servers, or tools of its own."""
    servers = [s.get("name") for s in init.get("mcp_servers") or [] if s.get("name") not in SERVERS]
    tools = [t for t in init.get("tools") or [] if not t.startswith(tuple(f"mcp__{s}__" for s in SERVERS))]
    return servers + tools


class Agent:
    def __init__(self, world, model, budget, env, claude="claude", guide_limit=GUIDE_LIMIT):
        self.world, self.t0 = world, time.time()
        self.stopped_for = None   # why the harness stopped it: something it must not have
        self.init = self.result = None
        self.said, self.turns = [], set()
        self.limit_hit = self.no_answer = False   # the usage limit; and whether Claude is still trying to reach its API
        self.folder = tempfile.mkdtemp(prefix="switchboard-ai-claude-")   # its working folder: empty but for the config
        config = os.path.join(self.folder, "mcp.json")
        with open(config, "w") as f:
            json.dump({"mcpServers": {
                "switchboard": {"type": "http", "url": world.base + "/mcp", "headers": {"Authorization": "Bearer " + world.token}},
                "session": {"type": "stdio", "command": sys.executable, "args": ["-I", os.path.join(HERE, "session_stub.py")]}}}, f)
        command = [sys.executable, claude] if claude.endswith(".py") else [claude]
        self.errors = tempfile.TemporaryFile("w+", encoding="utf-8")
        self.p = subprocess.Popen(command + [
            "-p", PROMPT, "--mcp-config", config, "--strict-mcp-config", "--setting-sources", "", "--tools", "",
            "--allowedTools", ",".join(f"mcp__{s}" for s in SERVERS), "--append-system-prompt", ENVIRONMENT,
            "--output-format", "stream-json", "--verbose", "--no-session-persistence",
            "--max-budget-usd", str(budget), "--model", model],
            cwd=self.folder, env=environment(env, guide_limit), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=self.errors,
            text=True, encoding="utf-8")
        self.reader = threading.Thread(target=self._read, daemon=True); self.reader.start()

    def _read(self):
        for line in self.p.stdout:
            try: m = json.loads(line)
            except ValueError: continue
            kind = m.get("type")
            if kind == "system" and m.get("subtype") == "init":
                self.init = m
                if unexpected(m): self._forbidden("Claude reported " + ", ".join(unexpected(m)))
            elif kind == "system" and m.get("subtype") == "api_retry": self.no_answer = True
            elif kind == "assistant":
                self.no_answer = False
                self.turns.add(m["message"].get("id"))
                for c in m["message"].get("content") or []:
                    if c.get("type") == "text" and c["text"].strip(): self._note("said", c["text"])
                    if c.get("type") == "tool_use":
                        name = c["name"]
                        if name.startswith("mcp__") and name.split("__")[1] not in SERVERS: self._forbidden("Claude called " + name)
                        self._note("called", name.split("__")[-1] + " " + json.dumps(c.get("input"), ensure_ascii=False))
            elif kind == "user" and isinstance(m.get("message", {}).get("content"), list):
                for c in m["message"]["content"]:
                    if c.get("type") == "tool_result": self._note("got", _text(c.get("content")))
            elif kind == "rate_limit_event":
                self.limit_hit |= (m.get("rate_limit_info") or {}).get("status") == "rejected"
            elif kind == "result": self.result = m

    def _note(self, what, text): self.said.append({"t": round(time.time() - self.t0, 1), "what": what, "text": text})

    def _forbidden(self, why):
        self.stopped_for = why; self.p.kill()

    def running(self): return self.p.poll() is None

    def finish(self):
        """End the session. An interrupt first: Claude then still reports what the run cost."""
        self.ended_itself = not self.running()
        for sig, seconds in ((signal.SIGINT, 10), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
            if not self.running(): break
            self.p.send_signal(sig)
            try: self.p.wait(seconds)
            except subprocess.TimeoutExpired: pass
        self.reader.join(3)

    def problem(self, passed):
        """Why this run says nothing about the AI (no login, a usage limit, no connection…), or None. After finish().
        passed: every check was fine, so it had what it needed."""
        if self.stopped_for: return "STOPPED FOR SAFETY: " + self.stopped_for
        self.errors.seek(0); errors = self.errors.read().strip()[-300:]
        if not self.init: return "claude didn't start: " + (self._result_text() or errors or f"exit code {self.p.returncode}")
        down = [s for s in SERVERS if {x.get("name"): x.get("status") for x in self.init.get("mcp_servers") or []}.get(s) != "connected"]
        if down: return "claude didn't connect to the test's MCP server: " + ", ".join(down)
        version = str(self.init.get("claude_code_version") or "")
        if [int(n) for n in re.findall(r"\d+", version)][:3] < list(SINCE):
            return f"claude {version or '(unknown version)'} is too old: before {'.'.join(map(str, SINCE))} it can't be given the whole guide"
        if passed: return None
        if self.limit_hit: return "the usage limit is reached"
        if self.no_answer: return "the Claude API didn't answer"
        if self.ended_itself and self.over_budget(): return None   # a run that costs this much is a failed one
        if self.ended_itself and (not self.result or self.result.get("is_error")):
            return "claude stopped with an error: " + (self._result_text() or errors or f"exit code {self.p.returncode}")
        return None

    def over_budget(self): return "budget" in str((self.result or {}).get("subtype"))

    def _result_text(self):
        r = self.result or {}
        return str(r.get("result") or r.get("errors") or "")[:300] if r else ""

    def about(self):
        """What ran, for the record: Claude's version and model, whose login, and what it had."""
        keep = ("model", "claude_code_version", "apiKeySource", "mcp_servers", "tools", "plugins", "skills", "agents")
        return {k: (self.init or {}).get(k) for k in keep}

    def cost(self): return (self.result or {}).get("total_cost_usd")


def _text(content):
    if isinstance(content, list): return "\n".join(str(c.get("text") or f"[{c.get('type')}]") for c in content)
    return str(content)

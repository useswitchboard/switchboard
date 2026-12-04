# GrokBot platform (Grok Bot agents)

## Architecture

```mermaid
flowchart TB
    tg["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+VGVsZWdyYW08L3RpdGxlPjxwYXRoIGZpbGw9IiMyNkE1RTQiIGQ9Ik0xMS45NDQgMEExMiAxMiAwIDAgMCAwIDEyYTEyIDEyIDAgMCAwIDEyIDEyIDEyIDEyIDAgMCAwIDEyLTEyQTEyIDEyIDAgMCAwIDEyIDBhMTIgMTIgMCAwIDAtLjA1NiAwem00Ljk2MiA3LjIyNGMuMS0uMDAyLjMyMS4wMjMuNDY1LjE0YS41MDYuNTA2IDAgMCAxIC4xNzEuMzI1Yy4wMTYuMDkzLjAzNi4zMDYuMDIuNDcyLS4xOCAxLjg5OC0uOTYyIDYuNTAyLTEuMzYgOC42MjctLjE2OC45LS40OTkgMS4yMDEtLjgyIDEuMjMtLjY5Ni4wNjUtMS4yMjUtLjQ2LTEuOS0uOTAyLTEuMDU2LS42OTMtMS42NTMtMS4xMjQtMi42NzgtMS44LTEuMTg1LS43OC0uNDE3LTEuMjEuMjU4LTEuOTEuMTc3LS4xODQgMy4yNDctMi45NzcgMy4zMDctMy4yMy4wMDctLjAzMi4wMTQtLjE1LS4wNTYtLjIxMnMtLjE3NC0uMDQxLS4yNDktLjAyNGMtLjEwNi4wMjQtMS43OTMgMS4xNC01LjA2MSAzLjM0NS0uNDguMzMtLjkxMy40OS0xLjMwMi40OC0uNDI4LS4wMDgtMS4yNTItLjI0MS0xLjg2NS0uNDQtLjc1Mi0uMjQ1LTEuMzQ5LS4zNzQtMS4yOTctLjc4OS4wMjctLjIxNi4zMjUtLjQzNy44OTMtLjY2MyAzLjQ5OC0xLjUyNCA1LjgzLTIuNTI5IDYuOTk4LTMuMDE0IDMuMzMyLTEuMzg2IDQuMDI1LTEuNjI3IDQuNDc2LTEuNjM1eiIvPjwvc3ZnPg==' width='40' height='40'/><br/>Telegram"]
    subgraph box["Grok Bot's computer"]
        poller["run/poller.py<br/>single poller · access · Thinking…"]
        mcp["relay/server.py (MCP)<br/>replies only"]
    end
    routine["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+R3Jva0JvdDwvdGl0bGU+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iI2ZmZiIvPjxnIHRyYW5zZm9ybT0idHJhbnNsYXRlKDIuNCAyLjQpIHNjYWxlKC44KSIgZmlsbD0iIzAwMCIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNIDIxLjY3NSA4LjM2NCBDIDIyLjE4MSA5LjcxMSAyMi40MDEgMTEuMTYwIDIyLjMxOCAxMi41OTYgQyAyMi4yNDAgMTMuOTQ3IDIxLjg5MyAxNS4yODEgMjEuMzA1IDE2LjUwMCBDIDE5LjI4NiAyMC42NzQgMTQuNzA3IDIzLjAwMCAxMC4xNDUgMjIuMTY3IEMgOS4wNjQgMjEuOTcwIDguMDE1IDIxLjU5OSA3LjA0OSAyMS4wNzMgQyA2LjAxMCAyMC41MDYgNS4wNzAgMTkuNzU4IDQuMjgzIDE4Ljg3NCBDIDMuNDM4IDE3LjkyNyAyLjc3MiAxNi44MjQgMi4zMjUgMTUuNjM2IEMgMS44MTkgMTQuMjg5IDEuNTk5IDEyLjg0MCAxLjY4MiAxMS40MDQgQyAxLjc2MCAxMC4wNTMgMi4xMDcgOC43MTkgMi42OTUgNy41MDAgQyA0LjcxNCAzLjMyNiA5LjI5MyAxLjAwMCAxMy44NTUgMS44MzMgQyAxNC45MzYgMi4wMzAgMTUuOTg1IDIuNDAxIDE2Ljk1MSAyLjkyNyBDIDE3Ljk5MCAzLjQ5NCAxOC45MzAgNC4yNDIgMTkuNzE3IDUuMTI2IEMgMjAuNTYyIDYuMDczIDIxLjIyOCA3LjE3NyAyMS42NzUgOC4zNjQgWiBNIDEyLjAxMiA2LjEzNyBMIDEyLjMwOSA2LjEzOSBMIDEyLjU5OSA2LjE5OCBMIDEyLjg3MSA2LjMxNCBMIDEzLjExNCA2LjQ4NSBMIDEzLjMxMCA2LjcwNiBMIDEzLjQ5MCA2Ljk0MyBMIDEzLjY2NSA3LjE4MyBMIDEzLjgzOCA3LjQyMyBMIDE0LjAxMCA3LjY2NiBMIDE0LjE3OCA3LjkxMSBMIDE0LjM0NCA4LjE1NyBMIDE0LjUwOSA4LjQwNSBMIDE0LjY3MCA4LjY1MyBMIDE0LjgzMCA4LjkwMyBMIDE0Ljk4NiA5LjE1NSBMIDE1LjEyNCA5LjQxOCBMIDE1LjIwNiA5LjcwMyBMIDE1LjIyMiA5Ljk5OCBMIDE1LjE3MSAxMC4yOTAgTCAxNS4wNTIgMTAuNTYyIEwgMTQuODcyIDEwLjc5NyBMIDE0LjY0MSAxMC45ODIgTCAxNC4zNzQgMTEuMTA4IEwgMTQuMDgzIDExLjE2OCBMIDEzLjc4NyAxMS4xNjAgTCAxMy41MDAgMTEuMDg2IEwgMTMuMjM1IDEwLjk1NCBMIDEzLjAwMyAxMC43NjcgTCAxMi44MTcgMTAuNTM3IEwgMTIuNjU5IDEwLjI4NyBMIDEyLjQ5NyAxMC4wMzcgTCAxMi4zMzQgOS43OTAgTCAxMi4xNzAgOS41NDIgTCAxMi4wMDMgOS4yOTYgTCAxMS44MzcgOS4wNTEgTCAxMS42NjcgOC44MDcgTCAxMS40OTUgOC41NjUgTCAxMS4zMjIgOC4zMjMgTCAxMS4xNDggOC4wODQgTCAxMC45NzggNy44MzkgTCAxMC44NjkgNy41NjUgTCAxMC44MzkgNy4yNzEgTCAxMC44OTAgNi45NzkgTCAxMS4wMTYgNi43MTIgTCAxMS4yMDkgNi40ODYgTCAxMS40NDkgNi4zMTIgTCAxMS43MjEgNi4xOTUgWiBNIDE2LjM4NSA0LjA1NSBMIDE2LjY1MyA0LjA4MiBMIDE2LjkxMSA0LjE1OSBMIDE3LjE1NyA0LjI3MiBMIDE3LjM4NiA0LjQxMiBMIDE3LjYwMCA0LjU3NiBMIDE3Ljc5MyA0Ljc2NCBMIDE3Ljk3MiA0Ljk2NyBMIDE4LjE0NCA1LjE3NSBMIDE4LjMxMyA1LjM4NiBMIDE4LjQ3NSA1LjYwMSBMIDE4LjYzMyA1LjgxOCBMIDE4Ljc4NyA2LjA0MSBMIDE4LjkzNCA2LjI2NyBMIDE5LjA3NyA2LjQ5NSBMIDE5LjIxNCA2LjcyOCBMIDE5LjM0NyA2Ljk2MyBMIDE5LjQ3NCA3LjIwMCBMIDE5LjU5NCA3LjQ0MSBMIDE5LjY4NSA3LjY5NiBMIDE5LjczNiA3Ljk2MCBMIDE5LjczNCA4LjIyOSBMIDE5LjY1OSA4LjQ4NiBMIDE5LjQ4OCA4LjY5MiBMIDE5LjIzOSA4Ljc4OCBMIDE4Ljk3MSA4Ljc2OSBMIDE4LjcyMCA4LjY3MyBMIDE4LjQ5NCA4LjUyOCBMIDE4LjI5MyA4LjM0NyBMIDE4LjExOSA4LjE0MSBMIDE3Ljk3MiA3LjkxNSBMIDE3Ljg0NiA3LjY3NyBMIDE3LjcxNiA3LjQ0MiBMIDE3LjU4MiA3LjIwNiBMIDE3LjQ0MiA2Ljk3NiBMIDE3LjI5OCA2Ljc0OCBMIDE3LjE1MCA2LjUyMyBMIDE2Ljk5NyA2LjMwMCBMIDE2LjgzOCA2LjA4MyBMIDE2LjY3NiA1Ljg2OCBMIDE2LjUwOCA1LjY1NSBMIDE2LjMzNiA1LjQ0OSBMIDE2LjE1OCA1LjI0NSBMIDE2LjAwMSA1LjAyNiBMIDE1Ljg4NCA0Ljc4MyBMIDE1LjgzNyA0LjUxOSBMIDE1LjkxMSA0LjI2NCBMIDE2LjEyMSA0LjEwMSBaIj48L3BhdGg+PC9nPjwvc3ZnPg==' width='40' height='40'/><br/>Webhook ROUTINE (router)<br/>one run per event"]
    sessions["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+R3Jva0JvdDwvdGl0bGU+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iI2ZmZiIvPjxnIHRyYW5zZm9ybT0idHJhbnNsYXRlKDIuNCAyLjQpIHNjYWxlKC44KSIgZmlsbD0iIzAwMCIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNIDIxLjY3NSA4LjM2NCBDIDIyLjE4MSA5LjcxMSAyMi40MDEgMTEuMTYwIDIyLjMxOCAxMi41OTYgQyAyMi4yNDAgMTMuOTQ3IDIxLjg5MyAxNS4yODEgMjEuMzA1IDE2LjUwMCBDIDE5LjI4NiAyMC42NzQgMTQuNzA3IDIzLjAwMCAxMC4xNDUgMjIuMTY3IEMgOS4wNjQgMjEuOTcwIDguMDE1IDIxLjU5OSA3LjA0OSAyMS4wNzMgQyA2LjAxMCAyMC41MDYgNS4wNzAgMTkuNzU4IDQuMjgzIDE4Ljg3NCBDIDMuNDM4IDE3LjkyNyAyLjc3MiAxNi44MjQgMi4zMjUgMTUuNjM2IEMgMS44MTkgMTQuMjg5IDEuNTk5IDEyLjg0MCAxLjY4MiAxMS40MDQgQyAxLjc2MCAxMC4wNTMgMi4xMDcgOC43MTkgMi42OTUgNy41MDAgQyA0LjcxNCAzLjMyNiA5LjI5MyAxLjAwMCAxMy44NTUgMS44MzMgQyAxNC45MzYgMi4wMzAgMTUuOTg1IDIuNDAxIDE2Ljk1MSAyLjkyNyBDIDE3Ljk5MCAzLjQ5NCAxOC45MzAgNC4yNDIgMTkuNzE3IDUuMTI2IEMgMjAuNTYyIDYuMDczIDIxLjIyOCA3LjE3NyAyMS42NzUgOC4zNjQgWiBNIDEyLjAxMiA2LjEzNyBMIDEyLjMwOSA2LjEzOSBMIDEyLjU5OSA2LjE5OCBMIDEyLjg3MSA2LjMxNCBMIDEzLjExNCA2LjQ4NSBMIDEzLjMxMCA2LjcwNiBMIDEzLjQ5MCA2Ljk0MyBMIDEzLjY2NSA3LjE4MyBMIDEzLjgzOCA3LjQyMyBMIDE0LjAxMCA3LjY2NiBMIDE0LjE3OCA3LjkxMSBMIDE0LjM0NCA4LjE1NyBMIDE0LjUwOSA4LjQwNSBMIDE0LjY3MCA4LjY1MyBMIDE0LjgzMCA4LjkwMyBMIDE0Ljk4NiA5LjE1NSBMIDE1LjEyNCA5LjQxOCBMIDE1LjIwNiA5LjcwMyBMIDE1LjIyMiA5Ljk5OCBMIDE1LjE3MSAxMC4yOTAgTCAxNS4wNTIgMTAuNTYyIEwgMTQuODcyIDEwLjc5NyBMIDE0LjY0MSAxMC45ODIgTCAxNC4zNzQgMTEuMTA4IEwgMTQuMDgzIDExLjE2OCBMIDEzLjc4NyAxMS4xNjAgTCAxMy41MDAgMTEuMDg2IEwgMTMuMjM1IDEwLjk1NCBMIDEzLjAwMyAxMC43NjcgTCAxMi44MTcgMTAuNTM3IEwgMTIuNjU5IDEwLjI4NyBMIDEyLjQ5NyAxMC4wMzcgTCAxMi4zMzQgOS43OTAgTCAxMi4xNzAgOS41NDIgTCAxMi4wMDMgOS4yOTYgTCAxMS44MzcgOS4wNTEgTCAxMS42NjcgOC44MDcgTCAxMS40OTUgOC41NjUgTCAxMS4zMjIgOC4zMjMgTCAxMS4xNDggOC4wODQgTCAxMC45NzggNy44MzkgTCAxMC44NjkgNy41NjUgTCAxMC44MzkgNy4yNzEgTCAxMC44OTAgNi45NzkgTCAxMS4wMTYgNi43MTIgTCAxMS4yMDkgNi40ODYgTCAxMS40NDkgNi4zMTIgTCAxMS43MjEgNi4xOTUgWiBNIDE2LjM4NSA0LjA1NSBMIDE2LjY1MyA0LjA4MiBMIDE2LjkxMSA0LjE1OSBMIDE3LjE1NyA0LjI3MiBMIDE3LjM4NiA0LjQxMiBMIDE3LjYwMCA0LjU3NiBMIDE3Ljc5MyA0Ljc2NCBMIDE3Ljk3MiA0Ljk2NyBMIDE4LjE0NCA1LjE3NSBMIDE4LjMxMyA1LjM4NiBMIDE4LjQ3NSA1LjYwMSBMIDE4LjYzMyA1LjgxOCBMIDE4Ljc4NyA2LjA0MSBMIDE4LjkzNCA2LjI2NyBMIDE5LjA3NyA2LjQ5NSBMIDE5LjIxNCA2LjcyOCBMIDE5LjM0NyA2Ljk2MyBMIDE5LjQ3NCA3LjIwMCBMIDE5LjU5NCA3LjQ0MSBMIDE5LjY4NSA3LjY5NiBMIDE5LjczNiA3Ljk2MCBMIDE5LjczNCA4LjIyOSBMIDE5LjY1OSA4LjQ4NiBMIDE5LjQ4OCA4LjY5MiBMIDE5LjIzOSA4Ljc4OCBMIDE4Ljk3MSA4Ljc2OSBMIDE4LjcyMCA4LjY3MyBMIDE4LjQ5NCA4LjUyOCBMIDE4LjI5MyA4LjM0NyBMIDE4LjExOSA4LjE0MSBMIDE3Ljk3MiA3LjkxNSBMIDE3Ljg0NiA3LjY3NyBMIDE3LjcxNiA3LjQ0MiBMIDE3LjU4MiA3LjIwNiBMIDE3LjQ0MiA2Ljk3NiBMIDE3LjI5OCA2Ljc0OCBMIDE3LjE1MCA2LjUyMyBMIDE2Ljk5NyA2LjMwMCBMIDE2LjgzOCA2LjA4MyBMIDE2LjY3NiA1Ljg2OCBMIDE2LjUwOCA1LjY1NSBMIDE2LjMzNiA1LjQ0OSBMIDE2LjE1OCA1LjI0NSBMIDE2LjAwMSA1LjAyNiBMIDE1Ljg4NCA0Ljc4MyBMIDE1LjgzNyA0LjUxOSBMIDE1LjkxMSA0LjI2NCBMIDE2LjEyMSA0LjEwMSBaIj48L3BhdGg+PC9nPjwvc3ZnPg==' width='40' height='40'/><br/>Chat BOTS (Grok Bots)<br/>one per chat or topic"]
    tg -- "long poll (getUpdates)" --> poller
    poller -- "direct: that chat's events" --> chatwh["Chat webhook routine<br/>muted · one per chat Bot"]
    poller -- "router: the owner's DM and chats without a direct route" --> routine
    chatwh -- "handles the event" --> sessions
    routine -- "handoff, until a direct route exists" --> sessions
    sessions -- "MCP tools: send · progress · edit · react · send_file" --> mcp
    mcp -- replies --> tg
```

Incoming events and replies take different paths. Claude's router stays alive, so its `wait.py` can wake it; GrokBot has no session that stays alive: each event starts a fresh routine run. So events must be pushed to a webhook, and something must keep polling Telegram between runs. That's GrokBot's own poller, `run/poller.py`, kept alive by `run/supervise.sh`.

The routine on the setup Bot is the **router**, like Claude's router session, with one difference: **your DM with the bot is answered by the routine's own Bot**, the one you set Switchboard up in, so the DM is the same conversation as that Bot. Every other chat (groups, topics, other people's DMs) gets its own **chat Bot** (a Grok Bot agent, GrokBot's equivalent of a Claude worker session). A router routine run is isolated: it cannot message other agents, so until the chat has a direct route the router hands the event to the parent Bot, which messages the chat Bot. Once the chat is listed in `direct_routes.json`, the poller posts that chat's events straight to the chat Bot's own webhook routine and the router does not see them. That is what keeps group replies fast. The chat Bot replies straight to Telegram with the same MCP server as on Claude (`relay/server.py`), which sees that the poller already serves the bot and offers only the reply tools. See [Direct routing](#direct-routing).

The bookkeeping is code, not prompt: the poller handles system events, group cleanup, `/status` and the setup notices itself, and hands the router a `route` that says exactly what to do, including a ready HANDOFF block. `run/cli.py` writes every routing file. No agent edits JSON by hand.

| Component | Where it runs | Role |
|---|---|---|
| `run/poller.py` | the GrokBot agent's Linux box, in the background (`run/start.sh` → `run/supervise.sh`) | The single Telegram poller, built on the shared relay (`relay/`). It applies the same access rules, typing indicator, Thinking…, loop guards and owner commands as on Claude. It handles `owner_claimed`, `group_added`, `pairing_request`, `group_migrated` (the relay already moved the chat's files to its new id) and `group_removed` (forgets the chat) and `/status` itself, posts the group setup notices, and POSTs every other event. A group listed in `direct_routes.json` goes to that chat Bot's webhook; everything else goes to the router with a `route` field. A failed direct webhook is posted to the router for that event. The offset only advances after a successful delivery. |
| `run/supervise.sh` | the agent's box | Restarts the poller if it crashes, with backoff (5 s up to 5 min). It does not restart on missing configuration (exit 2) or when another poller holds the lock (exit 3). `run/start.sh`, `run/stop.sh` and `run/update.sh` (pull, then restart) drive it. |
| `run/install.sh` | the agent's box, once | Stops older pollers (`relay.py`, `forwarder.py`), moves an older install's state over (`--migrate-from <dir>`), runs `relay/doctor.py grokbot`, previews the avatar, starts the supervisor and checks that the poller stays up. Its last line is `INSTALLED` or `FAILED: <reason>`. |
| `relay/server.py` | the agent's box, started by Grok Bot as a command (stdio) MCP server | The reply tools: `send`, `progress`, `claim`, `edit`, `react`, `send_file`, `set_group_photo` and `set_group_description`. Because the poller holds the bot, it never polls and doesn't offer `start_polling` or the Claude router's tools. It runs from the same repo folder as the poller, so they share state: Thinking…, typing and progress are cleared on send. Reference: [relay/README.md](../../relay/README.md#tools). |
| `run/cli.py` | the agent's box | Every routing-state change (`route set`, `direct write-secret`, `direct set`, `direct drop`, `forget`, `status`), the approval notice, and the reply fallback when the MCP tools aren't available (`send` and `progress`, text on stdin). Never prints a secret or a webhook URL. |
| **Webhook routine** (the router) | the setup Bot | Woken for the owner's DM and for any chat that has no direct route yet. Answers the owner's DM itself. For any other chat, finds or creates the chat's Bot, saves it with `cli.py route set`, and wakes the parent Bot with the HANDOFF from `route`. |
| **Chat webhook routine** | each chat Bot, muted | Woken by the poller for one chat once `direct_routes.json` lists it. Handles that event itself and replies with the MCP `send` tool. |
| **Chat Bots** | Grok Bot platform, one per chat (a whole supergroup, topics included) | The actual assistant, like Claude's worker sessions: its own memory, tools and chat. It answers with the MCP `send` tool, and it creates its own webhook routine when the parent Bot asks. |

## Session model (same behavior as Claude)

| | Claude | GrokBot |
|---|---|---|
| Router | the router session | the webhook routine |
| Owner's DM | a worker **session**, like any chat | **the router's own Bot** (the setup Bot): the only difference |
| One per chat | a worker **session**, one **per forum topic** | a chat **Bot**, one **per supergroup** (all its topics) |
| Key | `<chat_id>`, or `<chat_id>:<thread_id>` for a topic | always `<chat_id>`; replies still go to the event's topic |
| Routes | `routes.json`: key → session_id | `routes.json`: key → the chat Bot's name and ID |
| New chat | `create_session` with the Worker prompt | create a Grok Bot with the Chat Bot prompt |
| Event in | `send_message` → `EVENT <json>` | the poller POSTs the event to the chat Bot's webhook. Until that direct route exists, the router hands it to the parent Bot, which messages the chat Bot `EVENT <json>` |
| Reply out | worker → `REPLY` → router → `forward_worker_message` | the chat Bot calls `send` itself |
| Which one | the worker for the key | the Bot named by the bot's **tag/title** in that group (existing or created), else "Telegram: <group>" |
| `/new` | archive the worker; the next message starts a fresh one | on the direct path, the chat Bot's routine starts that chat over. On the fallback path: a fresh chat Bot for a "Telegram: <group>" Bot (`route.new_bot`; delete the old one in the app); a titled Bot gets `NEW <key>` |
| `/stop`, or the Stop button | `interrupt_session` | on the direct path, the chat Bot's routine stops. On the fallback path, the parent Bot messages the chat Bot `STOP`. Either way, until the next message there the relay drops what the chat Bot still sends for it (`send`/`progress`/`send_file` return `dropped: …`) |
| `/status` | `wait.py` answers from `routes.json` | the poller answers from `routes.json` |
| Progress | `PROGRESS <target>` → the `progress` tool | the chat Bot calls `progress` itself |
| Approval | an `APPROVAL` line; the owner's tap returns `[approval] …` | the same, through `send` |
| Removed from a group | archive that group's workers | the poller forgets the chat: routes, direct route, name, notices and secret (delete its Bots in the app) |
| Group became a supergroup (new chat id) | the relay moves the routes; the same worker carries on | the relay moves the route, direct route, name, notices and secret; the same chat Bot carries on. Nothing is posted |
| Direct route | — | `direct_routes.json`: key → the chat Bot's webhook URL. Secret in `direct/<chat_id>.secret` |

## Direct routing

A router routine run is isolated. It cannot message another agent, and it cannot create a routine on another Bot. Sending every group event through the router, then the parent Bot, then the chat Bot took a minute or more. Direct routing takes those two hops out.

Each chat Bot owns a muted webhook routine: it delivers nowhere in the Grok Bot app. The poller reads three files in the relay state dir (the repo, unless `RELAY_STATE_DIR` is set) on every delivery, so adding or removing a route needs no restart:

- `direct_routes.json`: chat id → that chat Bot's webhook URL (`https://`, or `http://` with `RELAY_DIRECT_ALLOW_HTTP=1`)
- `direct/<chat_id>.secret`: the routine's bearer secret, mode 600
- `direct_names.json`: the Bot name each route was set up for

For a listed group it POSTs `{"event", "update"}` to that URL with `Authorization: Bearer <secret>`. It stays on the router webhook when the event has no `group` (DMs, the owner's included), when the chat has no usable entry (no URL, a bad URL, no secret), or when the bot's tag in that group changed (see below). One chat Bot serves a whole supergroup, so one direct route covers all of its topics. A direct webhook that fails (a 4xx immediately, anything else after 3 tries) is posted to the router for that event, so one dead chat webhook does not hold up every other chat.

### The handoff

For a chat without a direct route, the router's body carries `route`, worked out by the poller (`route_for()` in `run/poller.py`):

```json
{"kind": "handoff", "key": "<chat_id>", "group": "<title>", "bot_name": "<name>", "known_bot": {"id": "…", "name": "…"} | null,
 "new_bot": false, "direct": "missing|present|replace", "old_name": null, "notify": "<chat_id>[:<thread_id>]", "handoff": "<the block below>"}
```

The routine finds or creates the Bot named `bot_name` (or uses `known_bot`), saves it with `cli.py route set`, and wakes the parent Bot with `handoff`, `<BOT_ID>` filled in:

```
HANDOFF
chat_id: <key>
group: <group title, or the DM sender's name>
bot_name: <name>
bot_id: <id, or none if the router could not create the Bot>
direct: missing|present|replace
notify: <where to post in the group>
old_name: <the previous Bot, only when the chat moved>
register: python3 -I …/cli.py direct set <chat_id> <WEBHOOK_URL> "<name>" --notify <target> [--old-name "<old>"]
FAILED <reason, only when the routine failed>
EVENT <the event JSON, unchanged> | NEW <key> | STOP | SETUP
```

`register:` is there unless the route is `present`. The parent then (step 6 of [prompts/setup.md](prompts/setup.md)):

1. If `bot_id` is `none`, creates the Bot with the [Chat Bot prompt](prompts/chat_bot.md) and saves it with `cli.py route set`.
2. If there's a `register:` line, asks the chat Bot to set up its webhook. The chat Bot creates the routine with the [webhook routine prompt](prompts/chat_webhook.md), writes the secret with `cli.py direct write-secret` (it reads the platform's `ROUTINE_WEBHOOK_SECRET_*` variable and never prints it), and replies with the URL only. The parent runs the `register:` line with that URL: `cli.py direct set` saves the route and the Bot name, clears the setup notices, and posts `✅ Direct connection ready: replies will be faster now.` in the group (plus a line about the old Bot when there's an `old_name`).
3. Messages the chat Bot the last line, unless it's `SETUP`.

**Setup notices.** While a group has no direct route, the poller posts one `⚙️ Setting up this group…` line on its first message and one `⚙️ Still setting up… ⏳ Your message is queued.` on the next, then nothing (`direct_setup.json` remembers which, per Bot name). The owner's DM gets none. Another person's DM whose chat Bot doesn't exist yet gets `⚙️ Starting a new session for this chat… ⏳ It'll take a few moments.` as a progress message, which the chat Bot's first reply removes.

**Existing Bots need the owner's own words.** A Grok Bot the parent just created takes the briefing. A Bot that already existed (a titled Bot found by name) can refuse or hold the chat until the owner approves it in the Grok Bot app. The parent then runs `cli.py notice approval`, which posts [prompts/approval_notice.md](prompts/approval_notice.md) in the group: the sentence to send that Bot, and the other option, a `Telegram: <group>` title, which gets a fresh Bot that needs no approval.

**Title changes.** The bot's tag in a group picks its Bot. The poller reroutes a group only when the tag changed: `bot_title` was added, renamed, or confirmed removed (`""`). A failed lookup omits `bot_title` and keeps the route, and renaming the Telegram group doesn't reroute an untagged chat. On a change the poller sends the event to the router with `direct: replace` and `old_name`, and announces setup again for the new Bot. Titles are re-read every 10 minutes; button taps and commands don't carry `bot_title`, so the next group message starts the move.

**Rollback.** `cli.py direct drop <chat_id>` sends that chat back through the router (the next message announces setup again). `cli.py forget <chat_id>` drops everything about a chat, which is what the poller does on `group_removed`. Leave the chat Bot and its routine in place if you only wanted the slow path back.

`direct_routes.json`, `direct_names.json`, `direct_setup.json` and `direct/` are gitignored. Never print a URL or a secret, and never send them to Telegram.

## Setup

Paste `Set up https://github.com/useswitchboard/switchboard/blob/main/SETUP.md` into Grok Bot: it guides you ([SETUP.md](../../SETUP.md)), and offers to create a dedicated Bot if you paste it into one that's already in use. The prompt it runs is [SETUP_PROMPT.md](SETUP_PROMPT.md). The token goes in as a Grok Bot **secret**, never in the chat.

Manual equivalent, on the agent's box:
```
git clone https://github.com/useswitchboard/switchboard /workspace/switchboard
# TELEGRAM_BOT_TOKEN comes from the platform secret store, never typed in chat
export RELAY_WEBHOOK_URL=<routine webhook URL> RELAY_WEBHOOK_SECRET=<random secret>
bash /workspace/switchboard/platforms/grokbot/run/install.sh     # ends with INSTALLED or FAILED: <reason>
python3 -I /workspace/switchboard/relay/prompts.py grokbot/routine BOT_NAME="<bot name>"   # the routine's prompt
```
`install.sh` stops older pollers and moves an older install over (`--migrate-from <dir>`; it looks in `/workspace/telegram-relay-kit` by default). Only one process may poll a bot token. `relay/doctor.py grokbot` runs the same checks on their own.

**Avatar.** GrokBot uses **its own picture**, never a generated one: the Bot saves it as `avatar.png` in the repo (or points `RELAY_AVATAR` at it). With no picture, the Telegram bot keeps Telegram's default avatar, and there's no `/newavatar`. The relay fits it to Telegram's circular crop before setting it: a 1024×1024 PNG on black (transparent areas and a solid background become black, holes in the shape included), with the shape centered on its mass and scaled to 98% of the circle. Give it a sharp picture of 1024 px or more. `install.sh` writes the preview to `media/avatar.fitted.preview.png`; `python3 -I relay/avatar.py fit <picture> out.png` does the same by hand.

Then add the relay's MCP server. Grok Bot supports local **stdio** MCP servers that run on the Bot's cloud computer ([MCP support](https://docs.grok.com/grok-bot/mcp)), and a Bot can add one by command itself, so the setup prompt has the Bot do it ([Connect an app](https://docs.grok.com/grok-bot/computer-and-apps#connect-an-app)):
```
Name:    telegram-relay
Command: python3 -I /workspace/switchboard/relay/server.py
```
No settings are needed. The server needs `TELEGRAM_BOT_TOKEN` from the Bot's secret store, never in the command. To add it by hand instead: in the desktop app, **Connect apps**, then **Add a custom connector**, with type **Command**. A command server is available to all your Bots, and its tools appear from the next message.

If the server can't be added, the Bots reply with `run/cli.py send` instead: the result in Telegram is the same.

**Routine limits.** Each Telegram event starts one routine run. Grok Bot allows each routine up to 200 runs an hour, and all your routines together up to 300 ([Rate limits](https://docs.grok.com/grok-bot/skills-routines-and-automations#rate-limits)). A run past either limit fails with `Automation run rate limit exceeded`. In busy groups, keep `/mode mention` (the default) and the member rate limit (`RELAY_MEMBER_RATE`) on. System events and `/status` no longer cost a run.

## Updating

```
bash /workspace/switchboard/platforms/grokbot/run/update.sh     # git pull --ff-only, then restart the poller
```
The poller's environment must be the same as at setup. The offset is saved, so no Telegram messages are lost. Adding or removing a chat in `direct_routes.json` does not need a restart. The `telegram-relay` MCP server (replies only) loads its code when Grok Bot starts it, so restart it too if the change touches replies. Routine and Bot prompts aren't updated by a pull: re-print them with `relay/prompts.py` and paste them where they changed.

## Prompts

The prompts are files, rendered by code (`python3 -I relay/prompts.py <name> [VAR=value …]`, `--vars` lists the variables). Tests check that each renders and that the setup page shows the same text.

| File | Used for |
|---|---|
| [prompts/setup.md](prompts/setup.md) | the setup paste (the code block in [SETUP_PROMPT.md](SETUP_PROMPT.md)), and the parent Bot's handoff steps |
| [prompts/routine.md](prompts/routine.md) | the router routine (`BOT_NAME`) |
| [prompts/chat_bot.md](prompts/chat_bot.md) | each chat Bot (`BOT_NAME`) |
| [prompts/chat_webhook.md](prompts/chat_webhook.md) | a chat Bot's own webhook routine (`CHAT_ID`, `GROUP`, `BOT_NAME`) |
| [prompts/approval_notice.md](prompts/approval_notice.md) | `cli.py notice approval` |
| [prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md) | the `brief` the poller adds to group photo and description commands |

## Platform-only alternative (without the relay)

If you can't run the relay, the platform's own Telegram webhook can wake the routine directly. Put the access rules in the routine prompt: an owner allowlist, group mentions and replies only, and a 5-message bot loop cap. You lose the relay's features: Thinking…, receipts, button clearing, loop guards, owner commands, the avatar and rate limits.

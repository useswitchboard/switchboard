# GrokBot platform (Grok Bot agents)

## Architecture

Switchboard Cloud holds the bot and receives its Telegram webhooks; Grok Bot answers through the **Switchboard connector** (a remote MCP server) and is woken through its own **webhook routines**. Nothing runs on the Bot's computer: no repo, no poller, no bot token. How the server itself works is in [cloud/ARCHITECTURE.md](../../cloud/ARCHITECTURE.md).

```mermaid
flowchart TB
    tg["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+VGVsZWdyYW08L3RpdGxlPjxwYXRoIGZpbGw9IiMyNkE1RTQiIGQ9Ik0xMS45NDQgMEExMiAxMiAwIDAgMCAwIDEyYTEyIDEyIDAgMCAwIDEyIDEyIDEyIDEyIDAgMCAwIDEyLTEyQTEyIDEyIDAgMCAwIDEyIDBhMTIgMTIgMCAwIDAtLjA1NiAwem00Ljk2MiA3LjIyNGMuMS0uMDAyLjMyMS4wMjMuNDY1LjE0YS41MDYuNTA2IDAgMCAxIC4xNzEuMzI1Yy4wMTYuMDkzLjAzNi4zMDYuMDIuNDcyLS4xOCAxLjg5OC0uOTYyIDYuNTAyLTEuMzYgOC42MjctLjE2OC45LS40OTkgMS4yMDEtLjgyIDEuMjMtLjY5Ni4wNjUtMS4yMjUtLjQ2LTEuOS0uOTAyLTEuMDU2LS42OTMtMS42NTMtMS4xMjQtMi42NzgtMS44LTEuMTg1LS43OC0uNDE3LTEuMjEuMjU4LTEuOTEuMTc3LS4xODQgMy4yNDctMi45NzcgMy4zMDctMy4yMy4wMDctLjAzMi4wMTQtLjE1LS4wNTYtLjIxMnMtLjE3NC0uMDQxLS4yNDktLjAyNGMtLjEwNi4wMjQtMS43OTMgMS4xNC01LjA2MSAzLjM0NS0uNDguMzMtLjkxMy40OS0xLjMwMi40OC0uNDI4LS4wMDgtMS4yNTItLjI0MS0xLjg2NS0uNDQtLjc1Mi0uMjQ1LTEuMzQ5LS4zNzQtMS4yOTctLjc4OS4wMjctLjIxNi4zMjUtLjQzNy44OTMtLjY2MyAzLjQ5OC0xLjUyNCA1LjgzLTIuNTI5IDYuOTk4LTMuMDE0IDMuMzMyLTEuMzg2IDQuMDI1LTEuNjI3IDQuNDc2LTEuNjM1eiIvPjwvc3ZnPg==' width='40' height='40'/><br/>Telegram"]
    subgraph cloud["Switchboard Cloud"]
        relay["the bot's copy of relay/<br/>access · Thinking…"]
        sink["its copy of run/sink.py<br/>route_for · notices · /status"]
        mcp["Switchboard connector<br/>reply and routing tools"]
    end
    routine["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+R3Jva0JvdDwvdGl0bGU+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iI2ZmZiIvPjxnIHRyYW5zZm9ybT0idHJhbnNsYXRlKDIuNCAyLjQpIHNjYWxlKC44KSIgZmlsbD0iIzAwMCIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNIDIxLjY3NSA4LjM2NCBDIDIyLjE4MSA5LjcxMSAyMi40MDEgMTEuMTYwIDIyLjMxOCAxMi41OTYgQyAyMi4yNDAgMTMuOTQ3IDIxLjg5MyAxNS4yODEgMjEuMzA1IDE2LjUwMCBDIDE5LjI4NiAyMC42NzQgMTQuNzA3IDIzLjAwMCAxMC4xNDUgMjIuMTY3IEMgOS4wNjQgMjEuOTcwIDguMDE1IDIxLjU5OSA3LjA0OSAyMS4wNzMgQyA2LjAxMCAyMC41MDYgNS4wNzAgMTkuNzU4IDQuMjgzIDE4Ljg3NCBDIDMuNDM4IDE3LjkyNyAyLjc3MiAxNi44MjQgMi4zMjUgMTUuNjM2IEMgMS44MTkgMTQuMjg5IDEuNTk5IDEyLjg0MCAxLjY4MiAxMS40MDQgQyAxLjc2MCAxMC4wNTMgMi4xMDcgOC43MTkgMi42OTUgNy41MDAgQyA0LjcxNCAzLjMyNiA5LjI5MyAxLjAwMCAxMy44NTUgMS44MzMgQyAxNC45MzYgMi4wMzAgMTUuOTg1IDIuNDAxIDE2Ljk1MSAyLjkyNyBDIDE3Ljk5MCAzLjQ5NCAxOC45MzAgNC4yNDIgMTkuNzE3IDUuMTI2IEMgMjAuNTYyIDYuMDczIDIxLjIyOCA3LjE3NyAyMS42NzUgOC4zNjQgWiBNIDEyLjAxMiA2LjEzNyBMIDEyLjMwOSA2LjEzOSBMIDEyLjU5OSA2LjE5OCBMIDEyLjg3MSA2LjMxNCBMIDEzLjExNCA2LjQ4NSBMIDEzLjMxMCA2LjcwNiBMIDEzLjQ5MCA2Ljk0MyBMIDEzLjY2NSA3LjE4MyBMIDEzLjgzOCA3LjQyMyBMIDE0LjAxMCA3LjY2NiBMIDE0LjE3OCA3LjkxMSBMIDE0LjM0NCA4LjE1NyBMIDE0LjUwOSA4LjQwNSBMIDE0LjY3MCA4LjY1MyBMIDE0LjgzMCA4LjkwMyBMIDE0Ljk4NiA5LjE1NSBMIDE1LjEyNCA5LjQxOCBMIDE1LjIwNiA5LjcwMyBMIDE1LjIyMiA5Ljk5OCBMIDE1LjE3MSAxMC4yOTAgTCAxNS4wNTIgMTAuNTYyIEwgMTQuODcyIDEwLjc5NyBMIDE0LjY0MSAxMC45ODIgTCAxNC4zNzQgMTEuMTA4IEwgMTQuMDgzIDExLjE2OCBMIDEzLjc4NyAxMS4xNjAgTCAxMy41MDAgMTEuMDg2IEwgMTMuMjM1IDEwLjk1NCBMIDEzLjAwMyAxMC43NjcgTCAxMi44MTcgMTAuNTM3IEwgMTIuNjU5IDEwLjI4NyBMIDEyLjQ5NyAxMC4wMzcgTCAxMi4zMzQgOS43OTAgTCAxMi4xNzAgOS41NDIgTCAxMi4wMDMgOS4yOTYgTCAxMS44MzcgOS4wNTEgTCAxMS42NjcgOC44MDcgTCAxMS40OTUgOC41NjUgTCAxMS4zMjIgOC4zMjMgTCAxMS4xNDggOC4wODQgTCAxMC45NzggNy44MzkgTCAxMC44NjkgNy41NjUgTCAxMC44MzkgNy4yNzEgTCAxMC44OTAgNi45NzkgTCAxMS4wMTYgNi43MTIgTCAxMS4yMDkgNi40ODYgTCAxMS40NDkgNi4zMTIgTCAxMS43MjEgNi4xOTUgWiBNIDE2LjM4NSA0LjA1NSBMIDE2LjY1MyA0LjA4MiBMIDE2LjkxMSA0LjE1OSBMIDE3LjE1NyA0LjI3MiBMIDE3LjM4NiA0LjQxMiBMIDE3LjYwMCA0LjU3NiBMIDE3Ljc5MyA0Ljc2NCBMIDE3Ljk3MiA0Ljk2NyBMIDE4LjE0NCA1LjE3NSBMIDE4LjMxMyA1LjM4NiBMIDE4LjQ3NSA1LjYwMSBMIDE4LjYzMyA1LjgxOCBMIDE4Ljc4NyA2LjA0MSBMIDE4LjkzNCA2LjI2NyBMIDE5LjA3NyA2LjQ5NSBMIDE5LjIxNCA2LjcyOCBMIDE5LjM0NyA2Ljk2MyBMIDE5LjQ3NCA3LjIwMCBMIDE5LjU5NCA3LjQ0MSBMIDE5LjY4NSA3LjY5NiBMIDE5LjczNiA3Ljk2MCBMIDE5LjczNCA4LjIyOSBMIDE5LjY1OSA4LjQ4NiBMIDE5LjQ4OCA4LjY5MiBMIDE5LjIzOSA4Ljc4OCBMIDE4Ljk3MSA4Ljc2OSBMIDE4LjcyMCA4LjY3MyBMIDE4LjQ5NCA4LjUyOCBMIDE4LjI5MyA4LjM0NyBMIDE4LjExOSA4LjE0MSBMIDE3Ljk3MiA3LjkxNSBMIDE3Ljg0NiA3LjY3NyBMIDE3LjcxNiA3LjQ0MiBMIDE3LjU4MiA3LjIwNiBMIDE3LjQ0MiA2Ljk3NiBMIDE3LjI5OCA2Ljc0OCBMIDE3LjE1MCA2LjUyMyBMIDE2Ljk5NyA2LjMwMCBMIDE2LjgzOCA2LjA4MyBMIDE2LjY3NiA1Ljg2OCBMIDE2LjUwOCA1LjY1NSBMIDE2LjMzNiA1LjQ0OSBMIDE2LjE1OCA1LjI0NSBMIDE2LjAwMSA1LjAyNiBMIDE1Ljg4NCA0Ljc4MyBMIDE1LjgzNyA0LjUxOSBMIDE1LjkxMSA0LjI2NCBMIDE2LjEyMSA0LjEwMSBaIj48L3BhdGg+PC9nPjwvc3ZnPg==' width='40' height='40'/><br/>Webhook ROUTINE (router)<br/>one run per event"]
    sessions["<img src='data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHZpZXdCb3g9IjAgMCAyNCAyNCIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj48dGl0bGU+R3Jva0JvdDwvdGl0bGU+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iI2ZmZiIvPjxnIHRyYW5zZm9ybT0idHJhbnNsYXRlKDIuNCAyLjQpIHNjYWxlKC44KSIgZmlsbD0iIzAwMCIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNIDIxLjY3NSA4LjM2NCBDIDIyLjE4MSA5LjcxMSAyMi40MDEgMTEuMTYwIDIyLjMxOCAxMi41OTYgQyAyMi4yNDAgMTMuOTQ3IDIxLjg5MyAxNS4yODEgMjEuMzA1IDE2LjUwMCBDIDE5LjI4NiAyMC42NzQgMTQuNzA3IDIzLjAwMCAxMC4xNDUgMjIuMTY3IEMgOS4wNjQgMjEuOTcwIDguMDE1IDIxLjU5OSA3LjA0OSAyMS4wNzMgQyA2LjAxMCAyMC41MDYgNS4wNzAgMTkuNzU4IDQuMjgzIDE4Ljg3NCBDIDMuNDM4IDE3LjkyNyAyLjc3MiAxNi44MjQgMi4zMjUgMTUuNjM2IEMgMS44MTkgMTQuMjg5IDEuNTk5IDEyLjg0MCAxLjY4MiAxMS40MDQgQyAxLjc2MCAxMC4wNTMgMi4xMDcgOC43MTkgMi42OTUgNy41MDAgQyA0LjcxNCAzLjMyNiA5LjI5MyAxLjAwMCAxMy44NTUgMS44MzMgQyAxNC45MzYgMi4wMzAgMTUuOTg1IDIuNDAxIDE2Ljk1MSAyLjkyNyBDIDE3Ljk5MCAzLjQ5NCAxOC45MzAgNC4yNDIgMTkuNzE3IDUuMTI2IEMgMjAuNTYyIDYuMDczIDIxLjIyOCA3LjE3NyAyMS42NzUgOC4zNjQgWiBNIDEyLjAxMiA2LjEzNyBMIDEyLjMwOSA2LjEzOSBMIDEyLjU5OSA2LjE5OCBMIDEyLjg3MSA2LjMxNCBMIDEzLjExNCA2LjQ4NSBMIDEzLjMxMCA2LjcwNiBMIDEzLjQ5MCA2Ljk0MyBMIDEzLjY2NSA3LjE4MyBMIDEzLjgzOCA3LjQyMyBMIDE0LjAxMCA3LjY2NiBMIDE0LjE3OCA3LjkxMSBMIDE0LjM0NCA4LjE1NyBMIDE0LjUwOSA4LjQwNSBMIDE0LjY3MCA4LjY1MyBMIDE0LjgzMCA4LjkwMyBMIDE0Ljk4NiA5LjE1NSBMIDE1LjEyNCA5LjQxOCBMIDE1LjIwNiA5LjcwMyBMIDE1LjIyMiA5Ljk5OCBMIDE1LjE3MSAxMC4yOTAgTCAxNS4wNTIgMTAuNTYyIEwgMTQuODcyIDEwLjc5NyBMIDE0LjY0MSAxMC45ODIgTCAxNC4zNzQgMTEuMTA4IEwgMTQuMDgzIDExLjE2OCBMIDEzLjc4NyAxMS4xNjAgTCAxMy41MDAgMTEuMDg2IEwgMTMuMjM1IDEwLjk1NCBMIDEzLjAwMyAxMC43NjcgTCAxMi44MTcgMTAuNTM3IEwgMTIuNjU5IDEwLjI4NyBMIDEyLjQ5NyAxMC4wMzcgTCAxMi4zMzQgOS43OTAgTCAxMi4xNzAgOS41NDIgTCAxMi4wMDMgOS4yOTYgTCAxMS44MzcgOS4wNTEgTCAxMS42NjcgOC44MDcgTCAxMS40OTUgOC41NjUgTCAxMS4zMjIgOC4zMjMgTCAxMS4xNDggOC4wODQgTCAxMC45NzggNy44MzkgTCAxMC44NjkgNy41NjUgTCAxMC44MzkgNy4yNzEgTCAxMC44OTAgNi45NzkgTCAxMS4wMTYgNi43MTIgTCAxMS4yMDkgNi40ODYgTCAxMS40NDkgNi4zMTIgTCAxMS43MjEgNi4xOTUgWiBNIDE2LjM4NSA0LjA1NSBMIDE2LjY1MyA0LjA4MiBMIDE2LjkxMSA0LjE1OSBMIDE3LjE1NyA0LjI3MiBMIDE3LjM4NiA0LjQxMiBMIDE3LjYwMCA0LjU3NiBMIDE3Ljc5MyA0Ljc2NCBMIDE3Ljk3MiA0Ljk2NyBMIDE4LjE0NCA1LjE3NSBMIDE4LjMxMyA1LjM4NiBMIDE4LjQ3NSA1LjYwMSBMIDE4LjYzMyA1LjgxOCBMIDE4Ljc4NyA2LjA0MSBMIDE4LjkzNCA2LjI2NyBMIDE5LjA3NyA2LjQ5NSBMIDE5LjIxNCA2LjcyOCBMIDE5LjM0NyA2Ljk2MyBMIDE5LjQ3NCA3LjIwMCBMIDE5LjU5NCA3LjQ0MSBMIDE5LjY4NSA3LjY5NiBMIDE5LjczNiA3Ljk2MCBMIDE5LjczNCA4LjIyOSBMIDE5LjY1OSA4LjQ4NiBMIDE5LjQ4OCA4LjY5MiBMIDE5LjIzOSA4Ljc4OCBMIDE4Ljk3MSA4Ljc2OSBMIDE4LjcyMCA4LjY3MyBMIDE4LjQ5NCA4LjUyOCBMIDE4LjI5MyA4LjM0NyBMIDE4LjExOSA4LjE0MSBMIDE3Ljk3MiA3LjkxNSBMIDE3Ljg0NiA3LjY3NyBMIDE3LjcxNiA3LjQ0MiBMIDE3LjU4MiA3LjIwNiBMIDE3LjQ0MiA2Ljk3NiBMIDE3LjI5OCA2Ljc0OCBMIDE3LjE1MCA2LjUyMyBMIDE2Ljk5NyA2LjMwMCBMIDE2LjgzOCA2LjA4MyBMIDE2LjY3NiA1Ljg2OCBMIDE2LjUwOCA1LjY1NSBMIDE2LjMzNiA1LjQ0OSBMIDE2LjE1OCA1LjI0NSBMIDE2LjAwMSA1LjAyNiBMIDE1Ljg4NCA0Ljc4MyBMIDE1LjgzNyA0LjUxOSBMIDE1LjkxMSA0LjI2NCBMIDE2LjEyMSA0LjEwMSBaIj48L3BhdGg+PC9nPjwvc3ZnPg==' width='40' height='40'/><br/>Chat BOTS (Grok Bots)<br/>one per chat or topic"]
    tg -- "webhook" --> relay --> sink
    sink -- "direct: that chat's events (signed)" --> chatwh["Chat webhook routine<br/>muted · one per chat Bot"]
    sink -- "router: the owner's DM and chats without a direct route (signed)" --> routine
    chatwh -- "handles the event" --> sessions
    routine -- "handoff, until a direct route exists" --> sessions
    sessions -- "connector tools: send · progress · edit · react" --> mcp
    mcp -- replies --> tg
```

Incoming events and replies take different paths. GrokBot has no session that stays alive: each event starts a fresh routine run, so the cloud pushes every event to a webhook. Each bot gets its own copy of `run/sink.py` as its event sink (`cloud/grokbot.py`), which holds the routing code (`route_for`, the HANDOFF block, setup notices, `/status`, direct routes).

The routine on the setup Bot is the **router**, like Claude's router session, with one difference: **your DM with the bot is answered by the routine's own Bot**, the one you set Switchboard up in, so the DM is the same conversation as that Bot. Every other chat (groups, topics, other people's DMs) gets its own **chat Bot** (a Grok Bot agent, GrokBot's equivalent of a Claude worker session). A router routine run is isolated: it cannot message other agents, so until the chat has a direct route the router hands the event to the parent Bot, which messages the chat Bot. Once the chat has a direct route, the cloud posts that chat's events straight to the chat Bot's own webhook routine and the router does not see them. That is what keeps group replies fast. Every Bot replies straight to Telegram with the connector's `send` tool. See [Direct routing](#direct-routing).

The bookkeeping is code, not prompt: the cloud handles system events, group cleanup, `/status` and the setup notices itself, and hands the router a `route` that says exactly what to do, including a ready HANDOFF block. Connector tools write every routing file. No agent edits JSON by hand.

**Keys come from the cloud, and wakes are signed.** A Bot can't pass a routine secret it generated to a connector, so the connector's `webhook_key` tool issues the key, the Bot creates its routine with that key, and only the routine's URL comes back. Every POST carries `Authorization: t=<unix seconds>,v1=<hex HMAC-SHA256(key, "<t>.<raw body>")>`, which Grok Bot checks. `webhook_key` names that header every time it issues a key, and the setup and Chat Bot prompts repeat it: a Bot that picks its own header (one chose `X-Switchboard-Signature`) gets a 401 on every POST. A routine URL must be `https` on a Grok Bot host (`cursor.sh` or `cursor.com`).

| Component | Where it runs | Role |
|---|---|---|
| `cloud/tenant.py` | the cloud | One bot: its Telegram webhook and its own copy of `relay/`, with the same access rules, typing indicator, Thinking…, loop guards and owner commands as on Claude. |
| `cloud/grokbot.py` | the cloud | GrokBot's side of a bot: loads `run/sink.py` as the event sink once the router webhook is set, signs every POST, and offers the GrokBot tools (below). Until the router webhook is set, a DM gets "⏳ Connecting Grok Bot to me…". |
| `run/sink.py` (the bot's copy) | the cloud | Handles `owner_claimed`, `pairing_request`, `group_migrated` (the relay already moved the chat's files to its new id) and `group_removed` (forgets the chat) and `/status` itself, posts the group setup notices, and POSTs every other event. `group_added` goes to the router as a handoff ending in `SETUP`, so a group's Bot and direct route are set up when the bot joins, not on the first message. A group with a direct route goes to that chat Bot's webhook; everything else goes to the router with a `route` field. A failed direct webhook is posted to the router for that event; a 401 or 403 also drops the route, so it is registered again. If the router webhook fails too, the cloud answers Telegram with an error, so Telegram sends the update again. |
| The connector | the cloud | The reply tools (`send`, `progress`, `claim`, `edit`, `react`, `fetch_image`, `fetch_file`, `set_group_description`) and the GrokBot tools (`prompt`, `webhook_key`, `set_router_webhook`, `set_chat_bot`, `set_direct_webhook`, `drop_direct`, `chats`, `approval_notice`). `webhook_key` returns a key once, when it issues it; no tool returns a webhook URL. |
| **Webhook routine** (the router) | the setup Bot | Woken for the owner's DM and for any chat that has no direct route yet. Answers the owner's DM itself. For any other chat, finds or creates the chat's Bot, saves it with `set_chat_bot`, and wakes the parent Bot with the HANDOFF from `route`. |
| **Chat webhook routine** | each chat Bot, muted | Woken by the cloud for one chat once it has a direct route. Handles that event itself and replies with `send`. |
| **Chat Bots** | Grok Bot platform, one per chat (a whole supergroup, topics included) | The actual assistant, like Claude's worker sessions: its own memory, tools and chat. It answers with `send`, and it creates its own webhook routine when the parent Bot asks. |

## Session model (same behavior as Claude)

| | Claude | GrokBot |
|---|---|---|
| Router | the router session | the webhook routine |
| Owner's DM | a worker **session**, like any chat | **the router's own Bot** (the setup Bot): the only difference |
| One per chat | a worker **session**, one **per forum topic** | a chat **Bot**, one **per supergroup** (all its topics) |
| Key | `<chat_id>`, or `<chat_id>:<thread_id>` for a topic | always `<chat_id>`; replies still go to the event's topic |
| Routes | `routes.json`: key → session_id | `routes.json`: key → the chat Bot's name and ID |
| New chat | `create_session` with the Worker prompt | create a Grok Bot with the Chat Bot prompt |
| Event in | `next_events` → `send_message` → `EVENT <json>` | the cloud POSTs the event to the chat Bot's webhook. Until that direct route exists, the router hands it to the parent Bot, which messages the chat Bot `EVENT <json>` |
| Reply out | worker → `REPLY` → `forward_worker_message` | the chat Bot calls `send` itself |
| Which one | the worker for the key | the Bot named by the bot's **tag/title** in that group (existing or created), else "Telegram: <group>" |
| `/new` | archive the worker; the next message starts a fresh one | on the direct path, the chat Bot's routine starts that chat over. On the fallback path: a fresh chat Bot for a "Telegram: <group>" Bot (`route.new_bot`; delete the old one in the app); a titled Bot gets `NEW <key>` |
| `/stop`, or the Stop button | `interrupt_session` | on the direct path, the chat Bot's routine stops. On the fallback path, the parent Bot messages the chat Bot `STOP`. Either way, until the next message there the relay drops what the chat Bot still sends for it (`send`/`progress` return `dropped: …`) |
| `/status` | the planner answers from `routes.json` | the cloud answers from `routes.json` |
| Progress | `PROGRESS <target>` → the `progress` tool | the chat Bot calls `progress` itself |
| Approval | an `APPROVAL` line; the owner's tap returns `[approval] …` | the same, through `send` |
| Removed from a group | archive that group's workers | the cloud forgets the chat: routes, direct route, name, notices and key (delete its Bots in the app) |
| Group became a supergroup (new chat id) | the relay moves the routes; the same worker carries on | the relay moves the route, direct route, name, notices and key; the same chat Bot carries on. Nothing is posted |
| Direct route | — | `direct_routes.json`: key → the chat Bot's webhook URL. Its key in `direct/<chat_id>.secret` |

## Direct routing

A router routine run is isolated. It cannot message another agent, and it cannot create a routine on another Bot. Sending every group event through the router, then the parent Bot, then the chat Bot took a minute or more. Direct routing takes those two hops out.

Each chat Bot owns a muted webhook routine: it delivers nowhere in the Grok Bot app. The cloud reads three files in the bot's state on every delivery, so adding or removing a route applies at once:

- `direct_routes.json`: chat id → that chat Bot's webhook URL
- `direct/<chat_id>.secret`: the routine's signing key, issued by `webhook_key`
- `direct_names.json`: the Bot name each route was set up for

For a listed group it POSTs `{"event", "update"}` to that URL, signed with that key. It stays on the router webhook when the event has no `group` (DMs, the owner's included), when the chat has no usable entry (no URL, a bad URL, no key), or when the bot's tag in that group changed (see below). One chat Bot serves a whole supergroup, so one direct route covers all of its topics. A direct webhook that fails (a 4xx immediately, anything else after 3 tries) is posted to the router for that event, so one dead chat webhook does not hold up every other chat. A 401 or 403 means the routine will never accept our signature (a wrong key, or a signature header other than `Authorization`), so the cloud also drops the route: the event reaches the router with `direct: missing`, its HANDOFF has a `register:` line that sets the webhook up again with a fresh key, and the group gets `⚙️ Lost my direct connection to "<Bot>". Reconnecting… ⏳ Your message is queued.`

### The handoff

For a chat without a direct route, the router's body carries `route`, worked out in code (`route_for()` in `run/sink.py`):

```json
{"kind": "handoff", "key": "<chat_id>", "group": "<title>", "bot_name": "<name>", "known_bot": {"id": "…", "name": "…"} | null,
 "new_bot": false, "direct": "missing|present|replace", "old_name": null, "notify": "<chat_id>[:<thread_id>]", "handoff": "<the block below>"}
```

The routine finds or creates the Bot named `bot_name` (or uses `known_bot`), saves it with `set_chat_bot`, and wakes the parent Bot with `handoff`, `<BOT_ID>` filled in:

```
HANDOFF
chat_id: <key>
group: <group title, or the DM sender's name>
bot_name: <name>
bot_id: <id, or none if the router could not create the Bot>
direct: missing|present|replace
notify: <where to post in the group>
old_name: <the previous Bot, only when the chat moved>
register: Switchboard set_direct_webhook {"chat_id": "<chat_id>", "url": "<WEBHOOK_URL>", "bot_name": "<name>", "notify": "<target>"[, "old_name": "<old>"]}
FAILED <reason, only when the routine failed>
EVENT <the event JSON, unchanged> | NEW <key> | STOP | SETUP
```

`register:` is there unless the route is `present`. The parent then (step 4 of [prompts/cloud_setup.md](prompts/cloud_setup.md)):

1. If `bot_id` is `none`, creates the Bot with the Chat Bot prompt (`prompt` with name `chat_bot`) and saves it with `set_chat_bot`.
2. If there's a `register:` line, asks the chat Bot to set up its webhook. The chat Bot calls `webhook_key` with the chat id, creates the routine with that key and the [webhook routine prompt](prompts/cloud_chat_webhook.md), and replies with the URL only. The parent makes the `register:` call with that URL: `set_direct_webhook` saves the route, the key and the Bot name, and posts `✅ Direct connection ready: replies will be faster now.` in the group (plus a line about the old Bot when there's an `old_name`).
3. Messages the chat Bot the last line, unless it's `SETUP`.

**Setup on join.** When the bot is added to a group with no direct route, the sink POSTs `group_added` to the router with a handoff ending in `SETUP`: the routine finds or creates the group's Bot and the parent registers its webhook, with no notice in the group (the relay's welcome is enough) until `✅ Direct connection ready`. If that POST fails, it is only logged, and the group's first message sets it up as before.

**Setup notices.** While a group has no direct route, the cloud posts one `⚙️ Setting up this group…` line on its first message and one `⚙️ Still setting up… ⏳ Your message is queued.` on the next, then nothing (`direct_setup.json` remembers which, per Bot name). The owner's DM gets none. Another person's DM whose chat Bot doesn't exist yet gets `⚙️ Starting a new session for this chat… ⏳ It'll take a few moments.` as a progress message, which the chat Bot's first reply removes.

**Existing Bots need the owner's own words.** A Grok Bot the parent just created takes the briefing. A Bot that already existed (a titled Bot found by name) can refuse or hold the chat until the owner approves it in the Grok Bot app. The parent then calls `approval_notice`, which posts [prompts/approval_notice.md](prompts/approval_notice.md) in the group: the sentence to send that Bot, and the other option, a `Telegram: <group>` title, which gets a fresh Bot that needs no approval.

**Title changes.** The bot's tag in a group picks its Bot. The cloud reroutes a group only when the tag changed: `bot_title` was added, renamed, or confirmed removed (`""`). A failed lookup omits `bot_title` and keeps the route, and renaming the Telegram group doesn't reroute an untagged chat. On a change the event goes to the router with `direct: replace` and `old_name`, and setup is announced again for the new Bot. Titles are re-read every 10 minutes; button taps and commands don't carry `bot_title`, so the next group message starts the move.

**Rollback.** `drop_direct` sends a chat back through the router (the next message announces setup again). Leave the chat Bot and its routine in place if you only wanted the slow path back. `chats` lists every chat, its Bot and its path (direct or router).

Never print a URL or a key, and never send them to Telegram.

## Setup

Paste `https://mcp.useswitchboard.chat/setup.md` into Grok Bot. That page is [cloud/SETUP.md](../../cloud/SETUP.md). Grok Bot adds the Switchboard connector (a remote HTTPS MCP server; it registers itself), and the user taps **Connect** and picks Telegram (the manager bot creates their new bot) or WhatsApp (they paste their agent's key on the sign-in page). Then Grok Bot calls the connector's `prompt` tool with name `setup` and follows [prompts/cloud_setup.md](prompts/cloud_setup.md):

1. `webhook_key` with no chat id: the router routine's signing key.
2. Create the "Switchboard router" webhook routine with that key, and the prompt `prompt` returns for name `routine`. It delivers its results to the setup Bot, never muted: its handoffs wake the parent through that delivery. A muted router (one Bot chose "report to no one") holds every HANDOFF as a quiet result until the parent's next turn, so groups never get a direct route.
3. `set_router_webhook` with the routine's URL. From then on every Telegram event wakes that routine, and the bot says "🟢 I'm ready".

**Avatar.** GrokBot uses **its own mark**, never a generated picture: the cloud sets `cloud/static/grokbot-avatar.png` as the bot's profile photo as it is.

**Routine limits.** Each Telegram event starts one routine run. Grok Bot allows each routine up to 200 runs an hour, and all your routines together up to 300 ([Rate limits](https://docs.grok.com/grok-bot/skills-routines-and-automations#rate-limits)). A run past either limit fails with `Automation run rate limit exceeded`. In busy groups, keep `/mode mention` (the default) and the member rate limit (20 messages an hour per member) on. System events and `/status` don't cost a run.

**Not on GrokBot.** The connector doesn't offer `send_file` or `set_group_photo` to Grok Bot, so a chat Bot can't send a file or set a group photo.

## Prompts

The prompts are files, rendered by code on the server: the connector's `prompt` tool returns them filled in (`python3 -I relay/prompts.py <name> [VAR=value …]` prints one, `--vars` lists the variables). Tests check that each renders.

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | `prompt` name `setup`: the setup steps, and the parent Bot's handoff steps |
| [prompts/cloud_routine.md](prompts/cloud_routine.md) | `prompt` name `routine`: the router routine (`BOT_NAME`) |
| [prompts/cloud_chat_bot.md](prompts/cloud_chat_bot.md) | `prompt` name `chat_bot`: each chat Bot (`BOT_NAME`) |
| [prompts/cloud_chat_webhook.md](prompts/cloud_chat_webhook.md) | `prompt` name `chat_webhook`: a chat Bot's own webhook routine (`CHAT_ID`, `GROUP`, `BOT_NAME`) |
| [prompts/approval_notice.md](prompts/approval_notice.md) | the `approval_notice` tool |
| [prompts/group_photo_task.md](prompts/group_photo_task.md), [prompts/group_desc_task.md](prompts/group_desc_task.md) | the `brief` the cloud adds to group photo and description commands |
| `INSTRUCTIONS` in `cloud/grokbot.py` | the connector's server instructions for Grok Bot |

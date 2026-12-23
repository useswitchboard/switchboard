# Grok Build platform (formerly Cursor)

## Architecture

Switchboard Cloud holds the bot and receives its messages; Grok Build answers through a **Switchboard MCP server** and is woken through a **webhook automation**. The automation runs in Grok Build's cloud, so the bot answers with the app closed. Nothing is installed: no repo, no poller, no bot token. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

Delivery is GrokBot's ([its ARCHITECTURE.md](../grokbot/ARCHITECTURE.md)): one webhook answers every chat of the bot, each wake carries the ANSWER block, and `/status`, `/new` and `/stop` are handled in code. This is what differs:

| | GrokBot | Grok Build |
|---|---|---|
| Connector address | `<server>/mcp` | `<server>/grok-build` |
| Who adds the connector | the Bot | the person (a chat can't) |
| Who creates the webhook | the Bot (a routine) | the person, on Switchboard's one-time page (an automation) |
| The webhook's key | the server issues it, and signs each wake with it | Grok Build issues it, and each wake carries it (`Authorization: Bearer <key>`) |
| After an answer | the run ends | the run waits a little for the next message (`wait_for_more`) |
| Name and picture | the Bot's own | "Grok Build" and its mark |

**Why its own address.** Both apps sign in with the same OAuth callback (`www.cursor.com`), so the callback can't tell them apart. The address can: a sign-in for `<server>/grok-build` is Grok Build's (`OWN_URL` in `server/account/oauth.py`), as Muse's `/muse` is.

## Why a webhook

| Way to wake it | In Grok Build |
|---|---|
| MCP events | not available: a chat can't subscribe to them |
| **Webhook automation** | **used**: runs in the cloud, costs nothing between messages |
| Background MCP tasks | not available |
| A long-polling chat | would have to keep running, and use the plan, between messages |

A run takes 10 to 15 seconds from the message to the answer. So once it has answered, the run calls `wait_for_more`, which stays open for `CLOUD_GROKBUILD_MORE_S` (45) seconds: a message that arrives meanwhile goes to that run instead of a new one, and is answered in about half the time. If the run went away, the message wakes a new one.

## Setup

```mermaid
sequenceDiagram
    actor P as Person
    participant G as Grok Build
    participant S as Switchboard
    P->>G: pastes the setup link in a chat
    G-->>P: how to add the MCP server
    P->>S: adds it and signs in: picks the messaging app and the bot
    P->>G: says it's done
    G->>S: prompt, bots, automation
    S-->>G: a one-time page
    G-->>P: the page's link
    P->>G: from the page: creates the automation, which opens filled in
    P->>S: pastes the webhook address and auth header on the page
    S->>G: checks them with a test wake
    Note over S: the bot says "🟢 I'm ready"
```

- **The page** (`GrokBuild.setup_page`) is for one bot, works once, and for an hour. Its link to Grok Build's editor (`prefill`) carries the automation: name, webhook trigger, the prompt and the Switchboard MCP server as its tool. Memories are off, so nothing said in one chat is carried into another.
- **The auth header** goes from the person's clipboard to the page: never through a chat or a tool call. It's never logged, and it's kept with the bot's state, which is sealed in its snapshot.
- **The check** (`GrokBuild.connect`): the address must be a Grok host's automation webhook, and Grok Build must accept the header, before anything is saved. The test wake's body is `{"check": true}`; its run ends without calling anything.

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | `prompt` name `setup`: the setup steps |
| [prompts/cloud_automation.md](prompts/cloud_automation.md) | the automation's instructions, in the page's link |
| `INSTRUCTIONS` in `server/agents/grokbuild/__init__.py` | the connector's server instructions for Grok Build |

An automation keeps the prompt it was created with. To update it, run setup again and replace the old automation.

**Not on Grok Build.** Like GrokBot, it has no `send_file` or `set_group_photo`.

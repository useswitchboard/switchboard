# Grok Build platform (formerly Cursor)

## Architecture

Switchboard Cloud holds the bot and receives its messages. One Grok Build **chat**, the one the person set Switchboard up in, listens for them and answers through a **Switchboard MCP server**. A cloud chat answers with the app and the browser closed. A chat on the person's computer answers while the computer is on and awake, with Grok Build open. No repo, no bot token, nothing to paste. How the server itself works is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md).

```mermaid
sequenceDiagram
    actor P as Person
    participant S as Switchboard
    participant C as The chat's computer
    participant G as The chat
    G->>S: listen
    S-->>G: the waiting command, and how to answer
    G->>C: runs the command, and waits for it (AwaitShell)
    loop until a message comes
        C->>S: GET /grok-build/bell/<bell> (held up to 50 s)
        S-->>C: wait
    end
    P->>S: a message to the bot
    S-->>C: wake
    C-->>G: the command ends: WAKE
    G->>S: messages
    S-->>G: the ANSWER block
    G->>S: send
    S-->>P: the answer
    G->>C: runs the command again
```

- **The bell** (`GrokBuild.ring`) says only `wake`, `wait` or `stop`: no text, no credentials. Its id is random. The messages come through the signed-in connector (`messages`).
- **Waiting costs no model calls**: the chat sleeps in one `AwaitShell` call while the command loops. A call asked for 119 minutes ended after about 54 (2026-12-23), and the chat then waits again in the same turn.
- **The timer.** A cloud chat sets one for itself with Grok Build's `subscribe_timer`. It starts the chat again if its turn ends, and the chat calls `listen` again. While the chat listens, the timer's messages, and anything the person types there, are held until the turn ends: the chat is the bot's.
- **Cloud, or the person's computer.** A cloud chat (Premium plan or above) is the better place, since a chat on the computer stops when the computer does. So the setup asks first: here, knowing that, or in a cloud chat. `listen` refuses a chat that isn't in the cloud until its person said yes (`ON_COMPUTER`).
- **On the computer**, the app asks the person before each command that leaves its sandbox, with Run and no "always". So the chat runs one command that doesn't end (`lasting_command`), approved once: it prints `WAKE <number>` for each batch, and `messages` gives the number to wait for next (`AwaitShell`'s `pattern`). For the connector's tools the app offers Always Run, and the person is told to choose it. Closing Grok Build's window on a Mac changes nothing. Quitting the app kills the command, after a warning: the person then opens the chat and sends "continue". The chat's id is `$CURSOR_CONVERSATION_ID`. It has no `subscribe_timer`.
- **One chat at a time.** A chat that takes the bot over gets a new bell. The old chat's command prints STOP, and that chat ends. The same chat calling `listen` again keeps its bell.
- **If it stops**, the owner is told in Telegram or WhatsApp once, with a link to the chat (`Bot._watchdog_tick`). A computer sleeps every night, so for a chat there the owner is told only when messages wait for it, once until the chat reads them, at most once in 6 hours, and not that it's back (`_computer_tick`). A batch the command announced and the chat doesn't take, since it waits for the person's approval, counts as not listening too.

| | GrokBot | Grok Build |
|---|---|---|
| Connector address | `<server>/mcp` | `<server>/grok-build`, or GrokBot's |
| Who adds the connector | the Bot | the person (a chat on the computer opens a filled-in screen for them) |
| What answers | a new routine run per message | the chat that listens |
| Name and picture | the Bot's own | "Grok Build" and its mark |

**Why its own address.** Both apps register the same OAuth callback (`www.cursor.com`), so the callback can't tell them apart. The address can: a sign-in for `<server>/grok-build` is Grok Build's (`OWN_URL` in `server/account/oauth.py`), as Muse's `/muse` is.

**On GrokBot's connector.** A connector GrokBot added is in Grok Build's list too, already signed in, and calls from the two apps look the same (`User-Agent: Cursor/1.0.0`, seen 2026-12-23). So Grok Build says who it is: it passes `agent: "grok-build"` to `prompt` and `add_bot`, and gets a new bot next to GrokBot's. A bot becomes Grok Build's, name and picture included, when its chat calls `listen` (`Grok.answers_for`).

## Why a chat that listens

What we tried on 2026-12-23, in Switchboard's order of preference:

| Way to wake it | In Grok Build |
|---|---|
| MCP events | not released: automations have an MCP event trigger in their data, but the editor calls it invalid and won't save it |
| Webhook automation | works, but its key is made only in the automation's editor: the person has to paste an address and a key into Switchboard. A message also starts a new run (10 to 25 s) |
| Background MCP tasks | not available |
| A background command that wakes an idle chat | the tool's text promises it, but a finished command didn't wake a chat whose turn had ended |
| **A chat that waits for a command** | **used**: nothing to paste, answers in 5 to 6 s |

## Adding the connector

What matters is where the chat runs, not where it's opened: a cloud chat uses the connectors of the account, in the browser and in the desktop app. A chat on the computer doesn't see those, only the ones added on that computer. The install link below adds one there (`install_link`). When the account has a connector of the same name, the app closes the screen and saves nothing (2026-12-24), so ours is called Switchboard Local.

**Signing in differs.** The app registers two return addresses, `https://www.cursor.com/agents/mcp/oauth/callback` and `http://localhost:8787/callback`. The website signs in with the first and the desktop app with the second, on the person's own computer. `register` keeps https addresses only, so `_returns_to` in `server/account/oauth.py` allows exactly that one, and only for an app that registered the first.

A cloud chat can't add a connector or show a prefilled one. What we tried on 2026-12-23:

- **The install link** (`cursor://anysphere.cursor-deeplink/mcp/install`, or `cursor.com/install-mcp`) opens a filled-in screen, only in the desktop app, and saves the connector in `~/.cursor/mcp.json` on that computer. A new cloud chat asked for it answered "not found", and Grok Build's docs say the same: "Hosted Cloud Agents don't read `~/.cursor/mcp.json`" ([MCP](https://docs.grok.com/build/agents-window/mcp)).
- **The dashboard's form** (`?mcp=add`) ignores a name or URL in its address. The web app's "New MCP Server" leads to the same dashboard.

So without a connector, a cloud chat's person adds it on Grok Build's page, and its Sign In card then shows in the chat (`mcp_auth`).

## Prompts

| File | Used for |
|---|---|
| [prompts/cloud_setup.md](prompts/cloud_setup.md) | `prompt` name `setup`: the setup steps |
| [prompts/cloud_listen.md](prompts/cloud_listen.md) | `listen`'s result: how to wait, and how to answer |
| `INSTRUCTIONS` in `server/agents/grokbuild/__init__.py` | the connector's server instructions for Grok Build |

**Not on Grok Build.** Like GrokBot, it has no `send_file` or `set_group_photo`.

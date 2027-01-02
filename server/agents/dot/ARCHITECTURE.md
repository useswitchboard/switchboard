# Dots platform (ChatGPT's personal assistant)

## Architecture

**Dots** is ChatGPT's personal assistant, which uses the account's connectors. It runs a bot through the **Switchboard connector**, a custom MCP server added in ChatGPT, and answers every chat of it itself. A message to the bot wakes Dots with an **MCP event**, in its own chat. The bot takes Dots' own name and picture.

How the server itself works, on the hosted service and [on your own](#on-a-server-of-your-own), is in [server/ARCHITECTURE.md](../../ARCHITECTURE.md). The ANSWER block's format and the reply tools: [What `next_events` returns](../claude/ARCHITECTURE.md#what-next_events-returns).

```mermaid
flowchart TB
    subgraph sb["Switchboard"]
        tick["event_tick (on a new message)<br/>holds a new batch"]
        ne["next_events<br/>at once, or 30 s after a reply"]
        tools["reply tools"]
    end
    subgraph gpt["ChatGPT"]
        hook["event webhook"]
        dot["Dots"]
    end
    tick -- "bot.inbox: the ANSWER block (signed)" --> hook -- "a new turn in Dots' chat" --> dot
    dot -- "next_events (after a reply)" --> ne
    ne -- "a quick follow-up" --> dot
    dot -- "send · progress · skip" --> tools
```

**Which agent.** Dots signs in through ChatGPT's connector (OAuth callback `https://chatgpt.com/connector/oauth/<id>`), so its token is marked `chatgpt` at sign-in. At `router_setup` the server knows Dots by its MCP client: plain User-Agent `openai-mcp/1.0.0` (seen 2026-12-15; `chatgpt_kind` in `server/app.py`; the model can't pass it).

**Sessions.** ChatGPT opens a new MCP session for every tool call, so the server can't tell its chats apart by session: Dots passes `dot` as `session_id` to `router_setup`, stored as `chatgpt:<id>` (`chatgpt_session` in `server/app.py`).

**Dots' name.** `router_setup` takes `name` from Dots only. Dots reads it from its saved profile; ChatGPT lets the user rename their assistant, and after a rename Dots calls `router_setup` again. The bot is named "Dot" without one. Tested: a Dots assistant renamed "Habibibibi" named its bot that.

**Dots' picture.** Without its own, the bot shows Blossie, Dots' default look, from ChatGPT's own assets (`server/static/dot-avatar.png`). Dots passes its profile picture's URL as `picture` in its first `router_setup` call (only from `persistent.oaistatic.com` or a host ending in `.oaiusercontent.com`, where ChatGPT gives a signed address that names a region: `CLOUD_DOT_PICTURE_HOSTS`; `dot_picture` in `server/bot.py`). If it didn't, the reply's PICTURE step comes first, before the events step: placed after it, Dots subscribed and ended its turn without the picture (2026-12-16), and the log now says `dot: no picture in router_setup`. Dots' private profile tool also returns its look as a PNG preview, and Dots' workspace can send it out with `curl`. So `router_setup` also returns a PICTURE link, `POST /dot-avatar/<bot>/<token>`, which is one-time and good for 10 minutes. Dots saves its PNG and uploads it there. The server takes PNG or JPEG up to 1 MB, puts it on Dots' soft blue background (`framed` in `server/bot.py`) and makes it the bot's picture, which wins over the default. Dots asks the owner before it sends to a new address; if the owner says no, the bot keeps Blossie. Tested 2026-12-15: a 512×512 PNG; Telegram showed it on the bot. Never a generated picture.

**MCP events wake Dots.** The connector declares `events` (for ChatGPT tokens only) and the event `bot.inbox` with `{"bot": "@<bot>"}` ([OpenAI: MCP Events](https://developers.openai.com/plugins/build/mcp-events), `server/connector/mcp_events.py`). `router_setup` tells Dots to subscribe (its LISTEN line). ChatGPT calls `events/subscribe` with a webhook URL and a `whsec_` secret; the server checks the bot is the sign-in's, verifies the callback with a challenge, and keeps the subscription in `_cloud/events.json`. When a message arrives (and every second, as a fallback), `event_tick` holds a new batch and POSTs it as a signed event (Standard Webhooks), again after `REWAKE_S` if it isn't picked up. A chat that subscribes while a batch waits gets it at once. If Dots' bot moves to another chat, its subscription ends (`EVENTS.moved`) and a renewal is refused. When the connector is connected again, the subscriptions of the earlier sign-in end at `router_setup` (`EVENTS.connected_again`): ChatGPT still answers 200 for them, but they wake nobody, and Dots takes them for good ones, so LISTEN then says to subscribe anew. A chat that was connected again often doesn't set up again by itself: it says it listens and calls `next_events` (seen with the real Dots, 2026-12-28). A sign-in that none of the bot's subscriptions belong to then gets `ROUTER_NOT_SET_UP` with what to do (`EVENTS.only_other_sign_ins`). The event runs in Dots' own chat, not a separate task: Dots wakes and answers. Dots never loops in its own chat: its `next_events` returns at once (except the one open call after a reply, below), and adds `NOT_SUBSCRIBED` (subscribe now) when it has no subscription. A turn the person starts begins with one `next_events` call (`Loop (Dots)` in `server/connector/guides.py`), so an event that came while Dots was busy is still answered. ChatGPT may not run an event that arrives while Dots' turn is still going, so when Dots calls `send` or `skip` while a batch is held, the result ends with `MORE_WAITING` and Dots calls `next_events` again before its turn ends (`TURN_END_TOOLS` in `server/bot.py`). 
**An event Dots doesn't pick up.** If an idle Dots hasn't picked up an event's batch after `DOT_MISSED_S` (`CLOUD_DOT_MISSED_S`, 150 s, from the batch's first event or Dots' last call, whichever came later), the bot DMs the owner "Dots didn't pick up new messages… send: continue": once per batch, however often it is sent again (`wake_missed` in `router.json`, so a restart doesn't repeat it). From then on, while that batch waits, nothing shows "typing", and a new DM is answered with the same note, at most once a minute (`away_note`). Only the owner gets it, in their own chat with the bot and never in a group: someone they let in, who writes in a DM, hears that the owner has to fix the connection first (`AWAY_OTHERS`). When Dots subscribes anew after its subscription was ended (below), the batch goes out again and gets its 150 s anew; only then the owner hears it again.

A busy Dots isn't reported: ChatGPT starts no run while one goes on, so the batch waits for the turn's next call. The rule is Claude Duet's (`_overdue` in `server/bot.py`). From when Dots took messages until it hears `NO ACTIONS`, it may be on a long task, and it has 15 minutes from its last call (`RELAY_TYPING_TTL`, as long as "typing" lasts). So when Dots stops in the middle of an answer, the owner hears it after 15 minutes, not 150 s. What the server can't tell:

- Whether a turn that ended with `send` or `skip`, without the `next_events` call that `NEXT` asks for, is over. It counts as busy, up to those 15 minutes.
- What Dots does before its first call about an event, or in a turn its person started and in which it took no messages. It counts as idle then, so 150 s without a call are reported.
- What Dots was at before the server restarted. It counts as busy until it hears `NO ACTIONS`, or for 15 minutes from the start.

A chat that was just set up, or set up again, counts as idle.

**"I'm ready" waits for the subscription.** Only a subscription lets a message wake Dots, and some Dots call `router_setup` and never subscribe. So with none at `router_setup`, `cloud_ready.json` gets `events_pending`, and the first successful `events/subscribe` sends "🟢 I'm ready" (`now_listening` in `server/bot.py`). Those that subscribe do it 11 to 29 s after `router_setup`. After `DOT_SUBSCRIBE_S` (`CLOUD_DOT_SUBSCRIBE_S`, 60 s) the owner is told once that a step is missing, with the words to send to Dots: they name the event, because "continue" got an answer and no subscription. Until it subscribes, the status, `/start`, the note on a DM and the hello in a group say so too, nothing shows "typing", and the owner hears neither "stopped listening" nor "is back". Messages are kept, and go out as an event once it subscribes. A bot that was ready before keeps its mark: set up again, it says "I'm ready" again only if its owner was told of the missing step. An ordinary chat or a Codex thread may loop instead, so its "I'm ready" doesn't wait; nor does Dots' on a server without events. Not known: why a Dots skips the step. Many of those weren't Dots: [a ChatGPT chat on Instant](../chatgpt/ARCHITECTURE.md#a-chat-on-instant) looked the same to the server until January 2027. A bot such a chat left behind (its session id isn't `dot`) gives its owner the words for that chat instead (`INSTANT_NOTE`).

**When the subscription is ended.** ChatGPT can send `events/unsubscribe` at any time: because Dots, its person or ChatGPT itself ended it, which the server can't tell. If that was the bot's last subscription, the bot goes back to waiting for one (`unsubscribed` in `server/bot.py`: `events_pending` again, with `events_ended`). "Typing" stops at once. If no new subscription comes within `DOT_GONE_S` (`CLOUD_DOT_GONE_S`, 10 s: a chat may only be replacing its own), the owner is told once that Dots no longer gets the bot's messages, with the words to send to Dots. From there it's the same as above: messages are kept, the status, `/start` and the note on a DM say so. With the new subscription what waited goes out as an event, and the owner's note says that it's back: no second "I'm ready". Only the owner gets these words, in their own chat with the bot and never in a group: someone they let in, who writes in a DM, hears that the owner has to fix the connection first (`AWAY_OTHERS`). If it ends again later, that's [the same message](../../ARCHITECTURE.md#one-message-per-outage) until Dots wrote in a chat. Each end, note and new subscription is also reported (`reports.subscription`), so whoever runs the server can count them. So is, once per end that the owner was told of, that it leaves somebody without an answer (`_unanswered_tick`): `unheard` when no event ever woke this Dots (`events_never`, from its setup until it names a batch) and what the last one brought still waits, whatever it was, or `waits` once a message that expects an answer does, at once or whenever one comes (the watchdog looks every 30 s). So an owner who ended a working Dots on purpose, such as for the night, has neither until somebody writes. What ChatGPT sent along with the end, and what it answered to each event, is reported too (`reports.event`), to find out why it ended: only the fields' names and a state such as `paused`, never a text, an id or a key (`shape` in `server/connector/mcp_events.py`). Nothing is said when the bot has another subscription, or when it is being connected again: that has its own flow (`EVENTS.connected_again`, `EVENTS.moved`). A subscription that only runs out isn't reported this way: the owner hears "Dots stopped listening" after 6 minutes. An ordinary chat or a Codex thread may loop instead, so its owner isn't told of the end. It counts as listening until then, and has the 6 minutes that a loop has.

**When it keeps being ended.** ChatGPT can end each new subscription within minutes of an event it took, with no event ever waking Dots (seen with one account, 2026-12-29 to 31; why isn't known). Subscribing again doesn't help then. So `cloud_ready.json` counts the ends the owner was told about while a batch waited that Dots had been sent and never picked up (`events_cut`). From the second in a row (`DOT_CUT_OFTEN`), the note on it no longer says to subscribe again: it asks the owner what ChatGPT's Scheduled page says about the bot's task, and brings them to the support (`support_link`) with a button (on WhatsApp the link is in the text). The first time, that's a new message, as it asks something else of them; from then on that one is edited. Pausing or deleting the task on that page ends the subscription (tested 2026-12-29), so what it shows says whether that happened. A server without a support keeps the usual words. The first call that names an event's batch (`take_event`) sets the count back, and so does another chat that takes over, or the connector connected again. `next_events` doesn't: Dots calls it when its person sends "continue", which says nothing about events. An end counts only when the event had the messages in it (`bot.inbox`, not over 48,000 characters), as only then a pick-up can be told from a fetch.

**The event carries the messages.** `bot.inbox`'s data has the whole ANSWER block (`answer`) and a batch id (`batch`), so the chat answers in its first call, with no `next_events` first. ChatGPT takes 14-20 s to start a run for any event (measured 2026-12-23 with a one-tool server; typing the same request takes 3 s), so a trip less counts. The chat passes the batch in every `send`, `progress`, `claim` and `skip`; the first call that names it picks the held batch up (`take_event` in `server/bot.py`). A run whose batch `next_events` or an earlier event already handed over gets `ALREADY_HANDLED`, so nothing is answered twice. If newer messages came while the chat was waking, its first `send` or `skip` isn't done: it returns `NOT_SENT` with everything, to answer together. A block over 48,000 characters isn't carried: the event says to fetch it. `bot.message` is the older event, with only a preview, for chats that subscribed before `bot.inbox`; they fetch with `next_events` as before. A bot subscribed to both gets only `bot.inbox`.

**One open call after a reply.** `send` and `skip` end with `NEXT`: the chat calls `next_events` once more with `wait_s` 30 (`CLOUD_LINGER_S`). A message that comes meanwhile is returned by that call and starts no event, so a quick follow-up skips ChatGPT's start time. Messages that come in the few seconds before that call opens wait for it (`LINGER_DUE_S`), instead of starting a second run. At `NO ACTIONS` the turn ends, and events wake the chat again.

Tested on staging, 2026-12-15 (with `bot.message`): a custom connector (added by URL) gets `events/list` after Refresh tools; Dots subscribed when asked, the event ran in Dots' own chat, and three DMs within two minutes were each answered in 26-37 s (event sent about 5 s after the message). ChatGPT's task definition shows `"max_iterations_per_hour": 2` with `"timing_mode": "condition_watch"`: that limits scheduled runs, not events.

The waiter task Dots used before events (`wait_dot`, removed 2026-12-16) is gone; a waiter still running from then gets `EVENTS` and finishes.

| Component | Where it runs | Role |
|---|---|---|
| `server/app.py` | the server | `chatgpt_kind`: plain `openai-mcp` is Dots; `POST /dot-avatar/<bot>/<token>`, the one-time picture upload. |
| `server/bot.py` | the server | `router_setup` for Dots: its `name` and `picture` (`dot_picture`, `take_dot_avatar`, `framed`), the PICTURE step; `next_events` returns at once (`NOT_SUBSCRIBED`), or waits `LINGER_S` after a reply; `DOT_MISSED_S` and the owner's DM. |
| `server/connector/guides.py` | the server | `Setup (ChatGPT)` (Dots' name and picture in the first call) and `Loop (Dots)` in the ANSWER guide (`next_events`' description). |
| `server/static/dot-avatar.png` | the server | Blossie, the bot's picture until Dots gives its own. |

## The loop

How a message is answered, once it runs:

```mermaid
sequenceDiagram
    participant S as Switchboard
    participant G as ChatGPT
    participant D as Dots
    Note over S: a message arrives, event_tick: held as a batch
    S->>G: POST bot.inbox: the ANSWER block and its batch id (signed)
    G->>D: a new turn, in Dots' own chat
    D->>S: send · progress · skip, with the batch
    S-->>D: NEXT (or MORE_WAITING: more came meanwhile)
    D->>S: next_events (wait_s 30)
    S-->>D: a quick follow-up to answer, or NO ACTIONS
    Note over D: ends its turn
    opt idle, and not picked up after 150 s (DOT_MISSED_S), or 15 min after its last call while busy
        Note over S: the owner gets "Dots didn't pick up new messages… send: continue"
    end
```

## Session model

Dots runs a bot and answers every chat of it.

| | Dots |
|---|---|
| Waking | MCP events: each starts a new turn in Dots' chat |
| Wait per call | none, except one `next_events` call of up to 30 s after a reply |
| Session id | `dot`, stored as `chatgpt:dot` |
| When it never subscribed | after a minute the bot tells the owner which step is missing, and what to send to Dots |
| When its subscription is ended | "typing" stops, and after 10 s the bot tells the owner what to send to Dots |
| When it's ended again, and Dots never picked up an event | the bot asks the owner to write to the support, if the server has one |
| When it stops answering | a missed event DMs the owner to send "continue" to Dots |
| `/status` | says Dots answers every chat |

**One Dots per ChatGPT account.** Dots is one assistant per account, so it runs one bot.

## Setup

How setup goes, step by step:

```mermaid
sequenceDiagram
    actor P as Person
    participant G as ChatGPT
    participant D as Dots
    participant S as Switchboard
    P->>G: Plugins → Add custom MCP server (Switchboard Chat, the URL)
    G->>S: OAuth sign-in (chatgpt.com callback)
    P->>S: Connect: signs in, picks Telegram or WhatsApp and the bot
    P->>D: "done, start listening" / "Start Switchboard"
    D->>D: reads its saved profile: name and picture
    D->>S: router_setup {"session_id": "dot", "name": …, "picture": …}
    S-->>D: RUNNING @bot (Dots' name and picture), the LISTEN line
    opt no picture given
        S-->>D: a PICTURE link
        D->>S: POST /dot-avatar/#lt;bot#gt;/#lt;token#gt; (its PNG)
    end
    D->>G: subscribe to bot.inbox {"bot": "@bot"}
    G->>S: events/subscribe (webhook URL, whsec_ secret), challenge
    S-->>P: the bot says "I'm ready"
    Note over D: ends its turn
```

1. In ChatGPT: open chatgpt.com/plugins → **Add** → **Add custom MCP server**: name `Switchboard Chat`, URL `https://mcp.useswitchboard.chat/mcp`; tick "I understand" and **Create as a plugin**. ChatGPT opens the sign-in page: **Log in with Telegram** (the manager bot creates the bot, or the person picks one of theirs), or WhatsApp. Then tell Dots "done, start listening".
2. To Dots: "Start Switchboard".
3. Dots calls `router_setup` with `session_id` "dot", its name and picture. `RUNNING @<bot>` means it runs the bot. Dots then subscribes to `bot.inbox` (the LISTEN line) and ends its turn. The bot says "I'm ready" once the subscription is there.

End-to-end test: [docs/e2e/dot.md](../../../docs/e2e/dot.md).

### On a server of your own

With `python3 -m server` ([the guide](../../../docs/self-hosting.md)) there is no sign-in. The person adds the custom MCP server with the address that `python3 -m server setup` printed (`<address>/mcp/<key>`) and **No authentication**. The server needs a public address. The rest is the same: the events, and Dots' own name and picture.

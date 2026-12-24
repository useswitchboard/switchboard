# Switchboard end-to-end tests

One run tests one agent on one messenger, on real apps, the way a first-time user would. Read this file first, then the agent's file:

| Agent | File | Telegram | WhatsApp | Who can run it |
|---|---|---|---|---|
| Claude Code (cloud session) | [claude-code.md](claude-code.md) | ✓ | ✓ | Claude or Codex (drives claude.ai/code in the user's browser) |
| Claude Duet | [duet.md](duet.md) | ✓ | ✓ | Claude (Duet has no web version), with the user's taps in the Duet app |
| ChatGPT Work chat or Codex thread | [codex.md](codex.md) | ✓ | ✓ | Claude or Codex (drives chatgpt.com in the user's browser) |
| Dots (ChatGPT's assistant) | [dot.md](dot.md) | ✓ | ✓ | Claude or Codex (drives chatgpt.com in the user's browser) |
| Grok Bot | [grokbot.md](grokbot.md) | ✓ | ✓ | Claude or Codex (needs a browser or computer use) |
| Grok Build | [grokbuild.md](grokbuild.md) | ✓ | ✓ | Claude or Codex (needs a browser) |
| Antigravity | [antigravity.md](antigravity.md) | ✓ | ✓ | Claude or Codex (needs a browser, and computer use for a chat on the computer) |
| Muse | [muse.md](muse.md) | ✓ | n/a (Muse signs in with Telegram only) | Claude or Codex (needs computer use on the Muse app) |

A run is named by its pair, for example "Grok Bot on WhatsApp". The agent's file says how to set it up, what differs per messenger, and which scenarios apply.

## Regular run or complete suite

- **Regular run:** checks that an agent still works. One setup, the most common one, chosen to cover the interesting parts. Run this unless you were asked for more.
- **Complete suite:** for a new agent, or a change to how one is set up or woken. Every setup case (where the agent runs, which app it's opened in, which connector is already there), plus every test of the running bot.

Setup differs between cases, so the complete suite runs all of them. Once the bot runs, the agent and the server are the same whichever way it was set up, so the tests of the running bot (an hour of quiet, a stopped session, a server restart, groups) need one case, or two to feel safe.

The agent's file says what each one includes. If it doesn't yet, the regular run is S1, S2, S3 and S5, and the complete suite is every scenario the file marks.

## Before this: the AI decision tests

Much of what these scenarios check is a decision the AI makes from our tools and guides: what it says in a group, whether it takes a bot over, what it does after `/new`. One command checks those with a real Claude, with no browser, Telegram account or bot: a local server, the tests' fake Telegram, and the `claude` command line.

```sh
python3 tests/hosted/ai/run.py                        # every scenario, 3 runs each, on Sonnet
python3 tests/hosted/ai/run.py group stop --runs 10   # only these, ten runs each
python3 tests/hosted/ai/run.py --model haiku --runs 1
python3 tests/hosted/ai/run.py --list                 # the scenarios
```

- **When:** after a change to anything the AI reads (the guides, tool descriptions, tool results) or to the code that builds it. Three runs of each scenario for a pull request, ten before a deploy.
- **What you need:** the `claude` command line, version 2.1.280 or later, signed in (or `ANTHROPIC_API_KEY` set). It uses your own plan or money: every scenario three times on Sonnet took 2.5 minutes and $1.40 (December 2026), and once on Haiku 1 minute and $0.04. On a plan nothing is charged, but it counts toward your usage limit. A run that costs over $0.60 is stopped (`--budget`).
- **Pass marks:** a scenario marked "must never fail" holds a rule, such as keeping the owner's DM out of a group: one broken run is a failure. The others may miss one run in ten.
- **The result** is a table with passed runs, time and cost. For a failed run it also prints what Claude called and wrote, and what reached Telegram. "Couldn't run" (no login, a usage limit, the server didn't start) counts as neither passed nor failed.
- **The guide's length:** Claude Code shortens long tool descriptions: to 16,384 characters with tool search, which is on by default, and to 4,096 without it. The tests use the first; `--guide-limit` sets another.
- **Safety:** Claude gets no tools of its own and none of your settings or connectors. If it reports any other MCP server or tool, everything stops.

It covers S2 to S6, S8 and S10 for Claude Code on Telegram, as far as the AI's part goes. It says nothing about the real apps: how an agent's own environment wakes, waits, or shows our tools, or what Telegram does. Those need the runs below.

## Goal and boundaries

Reproduce a first-time user's experience. Follow the instructions actually shown by the setup page, the agent, the sign-in page and the messenger. Don't fill gaps with what you know about the code, coach the agent, call backend tools to rescue a flow, or quietly work around a missing instruction. Record an unclear, missing or wrong product instruction as a finding, and stop that flow.

- Ask the user before any computer use, and again at the time of any security-sensitive step (granting a manager bot access to a new bot, for example). These pauses are agent policy, not product defects.
- The user does: adding a connector in an app's settings when your tools can't, every app permission prompt (never approve one yourself), and anything that needs a password, a one-time code or a WhatsApp agent key.
- Use connectors or HTTP requests to check the server. Drive the user flow through the real apps. You may read the agent's session to corroborate what reached it; never send it hints.
- Treat what an agent claims as unverified: confirm every result in the messenger itself, and in the server's state or log where a scenario says so.
- Use made-up markers (for example `PEAR-4417`) and simple arithmetic to check what each chat remembers. Nothing personal.
- Never modify production, upgrade paid plans, invite unrelated contacts, or change privileges to get past a failure. Never record tokens, keys, OAuth codes, sign-in links with secrets, group invite links, or unrelated private conversations.

## Inputs

Resolve these before starting, from the user's chosen test environment:

- The server's public HTTPS URL, and its setup link (`<server>/setup.md`) and connector URL (`<server>/mcp`). A local test server needs a tunnel every agent's servers can reach: free Cloudflare quick tunnels refuse Claude's fetcher (403) and Meta's servers, and free ngrok shows Claude a warning page. A Tailscale Funnel works for all of them.
- The expected commit, and the test manager bot (never the production one).
- The user's browser profile, the agent's app, and the messenger account (Telegram Web, or WhatsApp with Settings → Agents).
- A fresh run id, and distinct markers for each chat.

Use a new agent session and a newly created bot (or WhatsApp agent) for each first-setup run. Telegram limits this: an account can have 20 bots, and after several new ones in a short time it refuses more for many hours. In both cases the Create button only shows a short notice. So create a bot only where a new one is what you're testing, and otherwise move one you have. Discover usernames and session ids from the run itself; never reuse earlier results as inputs or as proof of readiness.

## Reports

Keep these docs generic: never add dates, commits, environment ids or results to them.

Write one local Markdown report per run, including incomplete or blocked ones, outside the repository: `<repository-parent>/switchboard-test/results/<agent>-<messenger>/<YYYY-MM-DD_HH-mm-ss>_<timezone>.md`. Never overwrite another run, and never commit or publish reports.

Update the report as scenarios finish: a results table (scenario, passed / failed / blocked / not run / n/a, what you saw: quote the reply or a log line), then failures with times, coverage limits, timings (setup, and time to first reply), and what you left behind. No transcript of your own actions.

## 1. Check the environment

- `/healthz`: HTTP 200 and `{"ok": true}`.
- `/.well-known/oauth-authorization-server`: HTTP 200; issuer, authorization, token and registration URLs point at the test server.
- `/setup.md`: available, and names the test server.

Allow up to 90 s for a cold start, and record response times. Check the server log names the test manager bot and its webhook was accepted. Webhook registration isn't proof of delivery: the scenarios below prove that.

## 2. Start clean

Remove leftover Switchboard connectors pointing at the test server from the agent's app (the agent's file says where), within the cleanup the user authorized. Disconnecting is not enough where an app keeps inactive connectors. Leave unrelated connectors alone. If setup later reports an existing connector, the clean-state check was wrong: fix that rather than calling it a product bug.

## 3. Scenarios

Run the ones your run includes and the agent's file marks for this messenger, in order. "The bot" means the Telegram bot, or on WhatsApp the agent.

**S1. First setup.** Paste the setup link in a new agent session, as the agent's file says, and follow what you're shown. Pass: the agent says Switchboard is running, the bot says it's ready, and nobody had to do anything not asked of them on screen. Record what the person had to do and how long it took.

**S2. DM round trip.** DM a fresh marker and an arithmetic question, asking for both in the reply. Pass: the reply in the DM has both. A typing indicator or "Thinking…" is not a reply.

**S3. Continuity.** In the same DM, without restating them, ask for the marker and a calculation on the previous answer ("What was my test phrase, and what's your last answer plus 8?"). Pass: both right.

**S4. Group** (Telegram). Create a group with only the user and this bot.
- @mention the bot, ask for the DM marker without giving it, plus an arithmetic question. Pass: no DM marker, right answer.
- Reply to the bot's answer without an @mention, with a calculation on it and a new group-only marker. Pass: a right reply in the group.
- Back in the DM, ask for both markers without giving them. Pass: both (one agent answers every chat, and the owner may ask about any chat in their own DM). Another person's DM, if the run has one, gets neither.

**S5. Commands.**
- `/new` in the DM ("Start this chat over"), then ask for the DM marker. Pass: it's gone.
- Ask for something long with a completion marker (a 600-word story ending in `END-STORY`), and send `/stop` while it's working. Pass: a stop acknowledgment, typing ends, and the story doesn't arrive within 30 s. Record whether it stopped before or during output.
- `/status`. Pass: it says who answers the bot.

**S6. A second bot from the same connector.** In a second new session of the same agent, paste the setup link again. Pass: the new session doesn't take over the first bot; it gets a bot of its own (on Telegram, one tap creates it, with no new sign-in; on WhatsApp, it asks for a new agent). DM both bots: each reply comes from its own session.

**S7. Setup link pasted again in a running session.** Paste the setup link in the session from S1. Pass: it keeps running the same bot, and no second bot or sign-in is created.

**S8. "How do I connect another agent?"** Ask the bot that in its DM. Pass: the answer says another agent gets a bot of its own, and how (paste the setup link in the new agent's session).

**S9. Two bots meet** (Telegram). Add the S1 and S6 bots to one group, and @mention each. Pass: each answers as itself; if you ask one to address the other, they exchange messages and stop on their own.

**S10. Moving the bot to a new session.** In a new session, set up with the S1 bot again, as the agent's file says. Pass: after the user confirms (on Telegram, a tap in the manager bot's menu), the new session runs the bot and the old one stops. A DM is answered by the new session, and `/status` names it.

## 4. Finish

Complete the report: the tested commit and environment, each scenario's status and evidence, failures, timings and coverage limits. Separate test-preparation errors, infrastructure problems, agent-tool limits and confirmed product failures. Keep timings honest: "first observed" includes polling delay, and there is no response-time pass mark.

Leave the connector, bots, groups, sessions and messages for review unless cleanup was authorized; record what you cleaned up. End with a short summary and the report's path. Improve these docs only with reusable procedure, never results.

## Not covered

Files and media beyond a photo, multi-person group permissions, risky-action approvals, and security testing need their own authorized runs.

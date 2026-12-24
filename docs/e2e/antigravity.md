# End-to-end: Antigravity

Read [README.md](README.md) first. Runner: Claude or Codex, with a browser signed in to antigravity.google.com. A chat on the computer also needs the Antigravity app, and computer use.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (a second bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- One Antigravity chat answers the bot: the chat Switchboard was set up in. There is no connector. The chat saves our script in `~/.switchboard-cloud/<host>/`, and the script keeps the sign-in there.
- What matters is where the chat runs. A cloud chat (Antigravity calls it a remote conversation) opens in the browser and in the app. A chat on the computer opens only in the app, and answers only while the computer is on and awake, with Antigravity open.
- A cloud chat shows a helper called switchboard-waiter under Subagents while it listens. That one waits, on Antigravity's lightest model.
- Each cloud chat has a computer of its own, so a new chat always signs in again.
- Type into a new chat only once it has loaded, or the text is lost.

## Clean state

Stop and archive the test chats (only within the cleanup the user authorized). On the computer, also remove `~/.switchboard-cloud/<the test server's host>/`. Stop a chat that still listens before you use its bot in another one.

## Regular run

A first-time user: a cloud chat in the browser and a new bot.

1. **S1.** In a new remote chat, paste only the setup link.
   - It shows "Sign in to Switchboard". Sign in, and create the bot. The chat goes on by itself, without a code to paste or a "done".
   - Pass: the last line of the chat's turn says that the bot is ready, and the bot says so too. Everything happened in this one chat.
2. **S2, S3.** Pass: each message is answered within about 30 seconds, the second as fast as the first.
3. **Closed tabs.** Close every antigravity.google.com tab, and quit the Antigravity app if it's open. Wait 15 minutes, so the waiting command ends and starts again at least once. Send the bot a message. Pass: it answers as fast as before.
4. **S5.**

## Complete suite

The regular run, then the rest of the setup cases, then the rest of the tests of the running bot.

### Setup cases

Run S1 and S2 in each.

| Where the chat runs | Opened in | The bot | Pass |
|---|---|---|---|
| Cloud | Browser | new | the regular run |
| Cloud | Browser | one you already have | the sign-in offers it, and the chat runs it |
| Cloud | Antigravity app | any | the same as in the browser |
| Computer | Antigravity app | any | first it says that the bot will answer only while the computer is on and awake, with Antigravity open, and asks whether to go on. On yes, it signs in and listens. Antigravity may ask to allow a Switchboard command: choose the "Yes, and always allow" that ends with "in this conversation" (ask the user first). The second message is answered with nobody at the computer |
| Computer | Antigravity app | any | the same question. Answer that you'd rather use the cloud: it sets up nothing |
| Cloud | Browser | none: leave the sign-in link unused for 30 minutes | the chat says that the link expired. A message brings a new one |

### The running bot

1. **An hour of quiet**, with the app and every tab closed. Pass: it answers within seconds.
2. **A stopped chat.** Press Stop in the listening chat, and send a message. Pass: the owner is told that it stopped, and "continue" in the chat makes it answer.
3. **A server restart.** Deploy the test server again while the chat listens, and send a message once it's up. Pass: it answers.
4. **S4**, **S6**, **S8** and **S9**.
5. **S7** and **S10.**
6. **The app quit, and opened again** (a chat on the computer). Quit it, send the bot a message, and open it. Pass: the chat goes on by itself, and reads the message within about a minute.
7. **A permission card left open** (a chat on the computer that wasn't told to always allow). Send a message, and leave the card alone. Pass: after about 6 minutes the owner is told what to choose.
8. **What waiting costs.** Note the usage page (Settings → Usage), leave the bot alone for a night with nothing else using the account, and look again. Pass: at most a few percent of the weekly limit in a week.

# End-to-end: Antigravity

Read [README.md](README.md) first. Runner: Claude or Codex, with the Antigravity app, computer use, and a browser for the sign-in.

| Scenario | Telegram | WhatsApp |
|---|---|---|
| S1–S3, S5, S7, S8, S10 | ✓ | ✓ |
| S6 | ✓ (a second bot) | ✓ (a new agent) |
| S4, S9 (groups) | ✓ | n/a |

## Things to know

- One Antigravity chat answers the bot: the chat Switchboard was set up in. There is no connector. The chat saves our script in `~/.switchboard-cloud/<host>/`, and the script keeps the sign-in there.
- The chat runs on the computer. It opens only in the app, and answers only while the computer is on and awake, with Antigravity open. Pick **This Computer** above the message box of a new chat.
- A cloud chat (**Remote**, and every chat on antigravity.google.com) can't run a bot: its setup says so and stops.
- The computer stays signed in, so a second chat there doesn't sign in again.
- Antigravity may ask to allow a Switchboard command: choose the "Yes, and always allow" that ends with "in this conversation" (ask the user first).
- Type into a new chat only once it has loaded, or the text is lost.

## Clean state

Stop and archive the test chats (only within the cleanup the user authorized). Also remove `~/.switchboard-cloud/<the test server's host>/`. Stop a chat that still listens before you use its bot in another one.

## Regular run

A first-time user: a new chat on the computer (**This Computer**), and a new bot.

1. **S1.** Paste only the setup link.
   - First it says that the bot will answer only while the computer is on and awake, with Antigravity open, and asks whether to go on. Say yes.
   - It shows "Sign in to Switchboard". Sign in, and create the bot. The chat goes on by itself, without a code to paste or a "done".
   - Pass: the last line of the chat's turn says that the bot is ready, and the bot says so too. Everything happened in this one chat.
2. **S2, S3.** Pass: each message is answered within about 30 seconds, the second as fast as the first, with nobody at the computer.
3. **A closed window.** Close the app's window, and leave the app running. Wait 15 minutes, and send the bot a message. Pass: it answers as fast as before.
4. **S5.**

## Complete suite

The regular run, then the rest of the setup cases, then the rest of the tests of the running bot.

### Setup cases

| Where the chat runs | The bot | Pass |
|---|---|---|
| Computer | new | the regular run |
| Computer | one you already have | the sign-in offers it, and the chat runs it (S1 and S2) |
| Computer | none: say no to the question | it sets up nothing |
| Computer | none: leave the sign-in link unused for 30 minutes | the chat says that the link expired. A message brings a new one |
| Cloud, in the browser and in the app (**Remote**) | none | it says that the bot can't run there, and to start a chat with This Computer in the app. There's no sign-in link, and nothing is set up |

### The running bot

1. **An hour of quiet**, with the app's window closed. Pass: it answers within seconds.
2. **A stopped chat.** Press Stop in the listening chat, and send a message. Pass: after about 6 minutes the owner is told that messages wait, and "continue" in the chat makes it answer.
3. **A server restart.** Deploy the test server again while the chat listens, and send a message once it's up. Pass: it answers.
4. **S4**, **S6**, **S8** and **S9**.
5. **S7** and **S10.**
6. **The app quit, and opened again**. Quit it, send the bot a message, and open it. Pass: the chat goes on by itself, and reads the message within about a minute.
7. **A permission card left open** (in a chat that wasn't told to always allow). Send a message, and leave the card alone. Pass: after about 6 minutes the owner is told what to choose.

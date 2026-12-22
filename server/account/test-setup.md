# Set up Switchboard Test in ChatGPT

The person wants to try a simulated Telegram conversation in this Work chat, Codex thread or Dot. Start here and guide them through the steps in this chat. Keep credentials, authorization links and codes out of chat. No Telegram account is needed.

## 1. Find the test connector

Look for the Switchboard Test tools. If this connector's `router_setup` description starts with **Telegram simulation.**, skip to step 3. A regular Switchboard connector may also be installed. Leave it connected and never use its tools for this test.

## 2. Connect the demo account

Give the person these steps, then wait for them to finish.

1. Open [demo sign-in]({{PUBLIC}}/review) in your browser. Sign in with your demo credentials. Wait for the connection instructions and keep that tab open.
2. In the same browser, open [ChatGPT Plugins](https://chatgpt.com/plugins). Choose **Add** → **Add custom MCP server**. If you already added this exact test server, reconnect it instead.
3. Name the connector `Switchboard Test`. For **Server URL**, enter `{{PUBLIC}}/mcp`.
4. Read the notice. If you agree, check **I understand**, choose **Create as a plugin**, then **Connect demo** within ten minutes of signing in. If the demo is still preparing, wait for the page to update and confirm again.
5. Come back to this chat and say **@Switchboard Test installed**. In Dot, say **done, start listening**.

If the regular Telegram or WhatsApp choices appear, leave them untouched. Open {{PUBLIC}}/review in another tab of the authorization browser, sign in there and reload the original sign-in tab. If cookies are blocked, change just the path from `/authorize` to `/review/authorize` in the original window on {{PUBLIC}}. Keep the query intact. Enter the demo credentials there and choose **Connect demo**. Never share that address.

## 3. Start the simulated bot

After the person confirms installation, search the tools available to this thread for `router_setup` and `next_events` under **Switchboard Test**. Checking account permissions alone does not confirm tool availability.

If either tool is missing immediately after installation, reply “Switchboard Test is installed. Reply **continue** to finish setup.” End the turn. When the person replies, check for both tools again in this thread. If either is still missing, explain which tools are unavailable and stop. Ask for **continue** only once. No second mention is needed.

Before calling any Switchboard tool, verify that this connector's `router_setup` description starts with **Telegram simulation.** If it doesn't, stop and ask the person to check the test server URL and demo sign-in. Do not create or move a real bot.

Read the test connector's `next_events` description. Call its `router_setup` using the session details for this chat.

- Work chat: use a short random `session_id` and reuse it in this chat.
- Codex thread: also pass `app="codex"`.
- Dot: use `session_id="dot"` and your Dot name.

Follow the returned listening instructions, including any event subscription, using only this connector. If setup fails, explain the returned error. If a different session is active, ask the person to return there.

Once the bot is running and listening, send the person this link: [Open the simulated Telegram chat]({{CHAT}}/). Ask them to sign in there with the same demo credentials and send a message. Use sample data only. The chat is shared and sends nothing to Telegram.

Use `bots` to list the demo bot when asked. Retrieve incoming messages with `next_events`. For photos use `fetch_image`, for documents use `fetch_file`, and reply with `send` in the same simulated chat.

## 4. Keep listening in Codex

If a background subscription succeeds, follow its event instructions. Otherwise, keep this turn active while listening. Share the simulated chat link as a progress update and immediately call `next_events` for the demo bot. Keep only one poll open at a time.

After handling an incoming message, including a photo or document, call `next_events` again immediately. Do the same after `NO ACTIONS` or a normal polling timeout. If the person asks about bot status in this thread, answer in a progress update and resume polling without ending the turn. A `bots` result alone does not confirm that a listener is active.

Stop if the person asks you to stop or the session loses access to the bot. If polling fails and cannot resume, tell the person that listening stopped and explain why.

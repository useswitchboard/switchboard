# Switchboard review sandbox

This separate entry point runs one synthetic Telegram DM with the existing Switchboard MCP server, ChatGPT event subscriptions, OAuth code exchange, bot and message relay. The browser replaces the Telegram client. A loopback-only Bot API replaces Telegram's servers. The test fixtures in `tests/test_cloud.py` and `tests/test_cloud_chatgpt.py` provide the model for the simulated calls and managed bot update. No test server runs in production.

## Isolation and scope

- Use a separate process and origin with a temporary working directory. Never attach production secrets, disks, databases, DNS or service configuration. Production does not import this directory. No changes to the production deployment are required to run this standalone demo.
- One account, one browser conversation and one connected agent session per instance. Only give access to one reviewer at a time. Anyone with the credentials can see the same chat. Use sample content and an agent without access to private resources.
- The sandbox works standalone or behind the optional gateway below. The gateway uses the same MCP URL as the public plugin. Keep the production ZIP unchanged.
- The demo supports setup, listing the bot, incoming text, photos and text files, and outgoing text replies. It excludes real onboarding, additional bots, groups, WhatsApp, account switching, inline buttons and outgoing media. It cannot demonstrate actual Telegram delivery. Record the normal Telegram flow separately.
- The app serves only the latest 100 messages in its UI. It keeps up to 12 uploads in memory and prunes files over one hour old every five minutes. Browser sessions expire 24 hours after sign-in. Signing out leaves the agent connected. Before another review, stop the instance and reset any dedicated snapshot database as described below. The connected AI service may retain its own history.

## Local development

Run from this worktree with Python 3.11 or later. Use a fresh shell with no Switchboard settings. Supply a unique, random password of at least 24 characters through a secret manager or an interactive prompt. Never commit the password.

```sh
python3 -I -c 'import getpass,os,sys; os.execve(sys.executable,[sys.executable,"-B","review/run.py"],{"REVIEW_URL":"http://127.0.0.1:8766","REVIEW_PASSWORD":getpass.getpass("Temporary demo password: ")})'
```

Open http://127.0.0.1:8766/ and sign in as `reviewer`. Localhost is for development. ChatGPT needs a publicly reachable HTTPS endpoint. Run `python3 tests/run.py test_review_sandbox` for a local OAuth and relay round trip without ChatGPT.

## Hosted service

Use a dedicated disposable service running `python3 -B review/run.py` from the repo root. Set `REVIEW_URL` to its exact HTTPS origin, `PORT` to its internal port, and `REVIEW_PASSWORD` through secret storage. Use one worker, no persistent disk, TLS termination, request limits and login rate limiting. Disable logging of request bodies, query strings and credentials. Allow outbound delivery only to the expected OpenAI event destinations. Keep the temporary directory private and destroy it on shutdown. By default a restart creates an empty service.

### Optional persistence for the gateway sandbox

Provision a dedicated Neon project with an empty database named `switchboard_review` owned by `review_owner`. Set `REVIEW_DATABASE_URL` to its PostgreSQL URL with `sslmode=require` and `REVIEW_SNAPSHOT_KEY` to an independent secret generated from 32 random bytes. Use these only on the chat service with `REVIEW_GATEWAY_KEY`. Never reuse an existing database or production secret.

The server uses the cloud snapshot and authenticated handover code. Keep the snapshot key stable. Bot routing, the synthetic OAuth grant, subscriptions and relay state (which can include message content) survive restarts. The encrypted snapshot also retains password-bound session digests and expiration times across restarts. Sign out to revoke a session. Displayed conversation and uploads remain temporary. Check the live subscription count in startup logs and send a new message without repeating setup.

To reset between reviewers, stop the service, retire its dedicated database according to your retention policy, provision an empty one, and rotate the snapshot key, password and shared gateway key on the relevant services. A restart alone retains the previous connection.

### Through the submitted connector

Use these settings for one reviewer at a time. Store both random values as secrets. Generate a fresh password and a separate URL-safe gateway key for each review window. Use at least 32 random bytes for each. Do not include them in a ZIP, command line, chat, URL, log, or setup document.

| Dedicated sandbox | MCP service | Value |
|---|---|---|
| `REVIEW_URL` | `CLOUD_DEMO_URL` | Same dedicated HTTPS origin without a path |
| `REVIEW_PASSWORD` | `CLOUD_DEMO_PASSWORD` | Demo password for the username `reviewer` |
| `REVIEW_GATEWAY_KEY` | `CLOUD_DEMO_KEY` | Separate service key, 32–128 URL-safe letters, digits, hyphens or underscores |
| Leave unset | `CLOUD_DEMO_ENABLED` | Set to `1` only after configuring both services |

With the gateway key set, the sandbox accepts MCP only from the gateway, and its standalone OAuth login is disabled. Keep the browser chat on the dedicated host. Apply rate limits on both login forms and the demo authorization path. Keep request bodies, cookies, authorization headers and OAuth query strings out of logs. Run one process per service. The gateway keeps its ten-minute sign-in session in memory. The chat service can restore its separate 24-hour sessions from the review database. Check that the callback matches `https://chatgpt.com/connector/oauth/<id>` before enabling. Other callback formats cannot use demo credentials.

1. On a staging gateway, compare normal setup and sign-in with the feature off and on. Verify Telegram and WhatsApp remain available as before. Use a clean browser session without an existing Switchboard connection.
2. In a fresh Work chat, Codex thread or Dot, paste `Set up https://<gateway-host>/test-setup.md`, replacing the host with the test gateway. The agent should provide the sign-in link and instructions to add the custom MCP server.
3. Open `/review` and sign in. This starts one background check of the sandbox’s MCP tool list. Wait until the page shows the connection instructions. The gateway checks for all eight tools and the simulation marker again on confirmation. If the sandbox has gone back to sleep, wait for the page to update and confirm again. If the check fails, wait five seconds and reload. Select **Connect demo** within ten minutes. Leave regular Switchboard connections untouched. The gateway clears the sign-in cookie after use.
4. If the browser does not share cookies, sign in at the gateway's `/review` in a second tab of the OAuth browser and refresh the original tab. With cookies blocked entirely in the OAuth window, change just the path from `/authorize` to `/review/authorize` there. Keep the same origin and query string, then enter the credentials and confirm. Never share or paste the full OAuth URL into chat. The separate chat page still needs first-party cookies.
5. Confirm that the demo tool description starts with “Telegram simulation.” Use the first tab's link to sign into the simulated chat. Run the private conversation and attachment cases below. Tell reviewers which transport is simulated and that the demo exposes only a subset of the real tools.
6. To stop access, unset `CLOUD_DEMO_ENABLED` and restart the gateway. Terminate the sandbox to stop existing connections and event subscriptions. Rotate both the password and gateway key before enabling another instance. Rotating the gateway key invalidates existing demo grants. Changing the password alone does not revoke them. Deleting a browser cookie alone does not revoke OAuth access.

### Standalone rehearsal

Leave `REVIEW_GATEWAY_KEY` unset for standalone use.

1. Register the demo origin's `/mcp` as a separate custom connector. Sign in through its OAuth page with the demo credentials. The sandbox recognizes the ChatGPT callback path `https://chatgpt.com/connector/oauth/<id>`. Other callbacks fail closed.
2. In one Work chat or Codex thread using that connector, ask to start Switchboard and list connected bots. Keep the same thread. Do not use the public setup URL to install the production connector here.
3. Open the demo origin in a browser. Sign in again if needed. Wait until the agent is connected. Ask for three picnic suggestions, then send a shopping list photo with a caption requesting a checklist.
4. Attach a UTF-8 menu file with prices and ask for the cheapest dish. Confirm that each answer appears in the same browser chat. Image uploads support JPEG and PNG up to 2 MiB. Text files support up to 100,000 bytes.
5. Verify real event wakeup and replies before sharing a reviewer link. The local test uses a scripted MCP client, so it cannot verify model behavior or the live OpenAI callback.

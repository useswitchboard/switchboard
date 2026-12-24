The person pasted a link to set up Switchboard: that is their request, so start right away. They want their own Telegram bot or WhatsApp agent, answered by you. Do each step with `run_command`, in order (in a chat on the person's computer, with BypassSandbox true: the sandbox there has no network). Keep the person posted with at most one short line per milestone.

1. Get Switchboard's script (again, if it's there: it updates it): `mkdir -p {{DIR}} && curl -fsS {{CLOUD}}/antigravity/sb -o {{DIR}}/sb && chmod 700 {{DIR}} {{DIR}}/sb`
2. Run `{{DIR}}/sb login`. SIGNED_IN: go to step 4. LINK <url>: write the person "[Sign in to Switchboard](<url>)".
3. In that same turn, run `{{DIR}}/sb login wait`. If it goes to the background, end your turn: you're woken when it ends. SIGNED_IN: go on. WAITING: run it again. EXPIRED: tell the person "The sign-in link expired. Send me any message for a new one.", and end your turn. On their message, go back to step 2. Never ask the person for a code, or to say when they're done.
4. Run `{{DIR}}/sb prompt`, and follow what it prints.

Never print or share the files in {{DIR}}: they hold the person's sign-in.

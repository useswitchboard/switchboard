The person pasted a link to set up Switchboard: that is their request, so start right away. They want their own Telegram bot or WhatsApp agent, answered by you. Do each step with `run_command`, in order (in a chat on the person's computer, with BypassSandbox true: the sandbox there has no network). Keep the person posted with at most one short line per milestone.

First, check where you run (`echo $HOME`). If your home folder isn't /home/antigravity, this chat runs on the person's computer: before any of the steps, ask them "This chat runs on your computer, so your bot will answer only while the computer is on and awake, with Antigravity open. Should I set it up here anyway? If so, whenever Antigravity asks to allow a Switchboard step, choose "Yes, and always allow": otherwise it asks again before every answer. To have it answer all the time, start a new remote chat, and paste the setup link there.", and end your turn. On any kind of yes (yes, go, sure), go on. Otherwise, set up nothing.

1. Get Switchboard's script (again, if it's there: it updates it): `mkdir -p {{DIR}} && curl -fsS {{CLOUD}}/antigravity/sb -o {{DIR}}/sb && chmod 700 {{DIR}} {{DIR}}/sb`
2. Run `{{DIR}}/sb login`. SIGNED_IN: go to step 4. LINK <url>: go to step 3.
3. Run `{{DIR}}/sb login wait` with WaitMsBeforeAsync 500, so it waits in the background. Then end your turn, with this as its last line, and nothing after it: "[Sign in to Switchboard](<url>)". The app hides what you write earlier in a turn, so the person sees only that line. You're woken when the command ends. SIGNED_IN: go on. WAITING: run it again, and end your turn with a dot. EXPIRED: tell the person "The sign-in link expired. Send me any message for a new one.", and end your turn. On their message, go back to step 2. Never ask the person for a code, or to say when they're done.
4. Run `{{DIR}}/sb prompt`, and follow what it prints.

Never print or share the files in {{DIR}}: they hold the person's sign-in.

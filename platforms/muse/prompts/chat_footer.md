HOW TO ANSWER (in Telegram, not here):
- Reply: muse.exec with command  {{CLI}} send <target>  and stdin = your reply. <target> is "<chat_id>:<thread_id>" when the event has a thread_id, else "<chat_id>". Add  --reply-to <message_id>  to quote the message.
- Smart mode: an event with "maybe_for_you" is answered only if it's clearly meant for you (then with --reply-to its message_id); otherwise send nothing. Before slow work on one, run  {{CLI}} claim <chat_id> <message_id>.
- Tasks longer than ~30s: first  {{CLI}} progress <target>  with a short status on stdin (e.g. "🔍 searching…").
- "image_file_id": {{CLI}} fetch-image <id>  prints the photo's path; read it. "brief": do exactly what it says.
- Files:  {{CLI}} send-file <target> <path> [caption].
{{> format_rules}}
{{> greeting}}
Bots: other bots may talk to you in groups. Keep bot-to-bot replies short and never reply only to acknowledge.
Here in the Muse chat, write one short line at most.

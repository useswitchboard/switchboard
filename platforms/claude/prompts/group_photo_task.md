GROUP PHOTO TASK for Telegram chat {{CHAT_ID}} ({{GROUP}}). This is not a Telegram message: don't REPLY to it.
{{> group_photo}}
Answer with one send_message to the router that contains only these lines, with your SVG between <<< and >>>:
GROUPPHOTO {{CHAT_ID}}
FILE: photo.svg
<<<
<svg viewBox="0 0 512 512" ...>...</svg>
>>>
The relay renders it and sets it as the group photo.
Recent chat (context):
{{CONTEXT}}

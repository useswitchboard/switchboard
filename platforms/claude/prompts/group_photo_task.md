GROUP PHOTO TASK for Telegram chat {{CHAT_ID}} ({{GROUP}}). This is not a Telegram message: don't REPLY to it.
{{> group_photo}}
Answer with one send_message to the router that contains only these lines, with your PNG, base64-encoded, between <<< and >>>:
GROUPPHOTO {{CHAT_ID}}
FILE: photo.png base64
<<<
iVBORw0KGgo...
>>>
The relay sets it as the group photo.
Recent chat (context):
{{CONTEXT}}

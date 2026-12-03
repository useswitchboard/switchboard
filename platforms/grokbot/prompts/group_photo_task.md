GROUP PHOTO: {{> group_photo}} The recent chat is in this event's "context".
Save the SVG to a file, then call the telegram-relay tool set_group_photo with chat {{CHAT_ID}} and that path. It renders a 512×512 PNG and names it, so you can look at it and fix a broken one once. Then send the group one line: the new photo is set, or the error if the tool failed.

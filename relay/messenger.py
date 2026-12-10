"""The messenger this relay talks to, chosen by RELAY_MESSENGER: relay.telegram (default) or relay.whatsapp.
Both offer the functions the rest of the relay and the platforms call: send, send_file, progress, claim,
mark_typing, answered, clear_activity, typing_loop, fetch_by_id, late, STOPPED, ..."""
from .config import MESSENGER

if MESSENGER == "whatsapp":
    from . import whatsapp as M
else:
    from . import telegram as M

NAME = "WhatsApp" if MESSENGER == "whatsapp" else "Telegram"

"""The messenger this relay talks to, named by RELAY_MESSENGER (no default): relay.telegram or relay.whatsapp.
Both offer the functions the rest of the relay and the platforms call: send, send_file, progress, claim,
mark_typing, answered, clear_activity, typing_loop, fetch_by_id, late, STOPPED, ..."""
from .config import MESSENGER

from .config import MESSENGERS

if MESSENGER == "whatsapp":
    from . import whatsapp as M
elif MESSENGER == "telegram":
    from . import telegram as M
else:
    raise RuntimeError("RELAY_MESSENGER isn't set: set it to " + " or ".join(MESSENGERS) + ", the app this relay talks to")

NAME = MESSENGERS[MESSENGER]

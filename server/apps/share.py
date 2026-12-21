"""Get your own: short pointers to Switchboard where people meet a bot that isn't theirs.

People find a Switchboard bot through its owner: in a group, or by tapping its name. Without these pointers, a
stranger who DMs the bot gets silence, and nothing says how to get one of their own. The relay adds:
- the bot's profile text (what Telegram shows before /start), only when the owner hasn't written their own
- one line under the group welcome and the group /help
- one reply to a stranger's DM, at most once a week per person

RELAY_SHARE=0 turns all of them off. Links carry utm_* tags, so the site's analytics can tell the paths apart."""
import json, os, time


def call(R, method, **p):
    """The Telegram Bot API (the bot's profile is a Telegram feature). A WhatsApp bot has none: there the call fails,
    and its callers log it like any failed call."""
    return R.messenger.call(method, **p)

ON = os.environ.get("RELAY_SHARE", "1").strip().lower() not in ("0", "false", "no", "off")
SITE = "https://useswitchboard.chat/"
SITE_SHORT = "useswitchboard.chat"
DM_EVERY = 7 * 24 * 3600     # a stranger gets the pointer at most once a week
PROFILE = 3                  # bump to re-apply the profile text once (still never over the owner's own)

DESCRIPTION = ("🤖 An AI agent on Telegram. Its owner can chat with it here, or add it to a group with friends and other bots.\n\n"
               f"🎛️ Runs on Switchboard. Get your own, free: {SITE}")
SHORT = f"🤖 AI Agents on Telegram · 🎛️ Get your own: {SITE_SHORT}"


def link(medium):
    return f"{SITE}?utm_source=telegram&utm_medium={medium}&utm_campaign=bot"


def _load(R):
    try: return json.load(open(R.share.FILE))
    except Exception: return {}

def _save(R, s):
    try:
        tmp = R.share.FILE + ".tmp"; json.dump(s, open(tmp, "w")); os.replace(tmp, R.share.FILE)
    except Exception: pass


def ensure_profile(R):
    """Fill the bot's empty description and short description, once per install. Text the owner wrote is kept."""
    if not ON: return
    s = R.share._load()
    if s.get("profile") == PROFILE: return
    for get, put, key, text in (("getMyDescription", "setMyDescription", "description", DESCRIPTION),
                                ("getMyShortDescription", "setMyShortDescription", "short_description", SHORT)):
        try:
            cur = R.share.call(get).get("result")
            cur = cur.get(key, "") if isinstance(cur, dict) else ""
            if not cur.strip() or "switchboard" in cur.lower(): R.share.call(put, **{key: text})
        except Exception: return   # try again at the next start
    s["profile"] = PROFILE; R.share._save(s)


def group_line():
    """One line under the group welcome and the group /help (Markdown). Empty when off."""
    return f"\n\n🎛️ Want your own agent here? [Get Switchboard]({link('group')})" if ON else ""


def welcome_line():
    """The same line for the group welcome, which is sent as classic HTML. Empty when off."""
    return f'\n\n🎛️ Runs on <a href="{link("welcome")}">Switchboard</a>' if ON else ""


def stranger_reply(R, uid, now=None):
    """What to tell someone who DMs a bot that isn't theirs, or None (off, or told them within the week)."""
    if not ON: return None
    now = time.time() if now is None else now
    s = R.share._load(); seen = s.setdefault("dm", {})
    if now - seen.get(str(uid), 0) < DM_EVERY: return None
    for k in [k for k, t in seen.items() if now - t >= DM_EVERY]: del seen[k]   # keep the file small
    seen[str(uid)] = now; R.share._save(s)
    return ("🔒 I'm a private AI agent, so I only chat with my owner here.\n\n"
            f"🎛️ Want your own on Telegram? It's free and takes about 5 minutes 👉 [Get Switchboard]({link('dm')})")


def per_bot(R):
    return {"FILE": f"{R.config.STATE}/share.json"}

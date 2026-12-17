"""Encrypt WhatsApp agent keys at rest. The only credential Switchboard Cloud stores: WhatsApp has no way to fetch an
agent's key on demand (Telegram's getManagedBotToken), so we keep the one the user pasted.

    CLOUD_KEY_SECRET=<32+ random bytes, any text>   (a server secret: without it, WhatsApp onboarding is off)

Stdlib only, like the rest: a stream cipher from HMAC-SHA256 in counter mode (a PRF keystream) with a random 16-byte
nonce, then encrypt-then-MAC with a separate HMAC-SHA256 key over version, nonce and ciphertext. Both keys are derived
from the secret. A box is "v1." + urlsafe base64(nonce | ciphertext | tag). Keys are never logged or returned by a tool.

The same scheme seals the state snapshots in the database (switchboard/storage/persist.py), with keys derived for that purpose, so a
snapshot box never opens as a key box or the other way round.
"""
import base64, hashlib, hmac, os, secrets

V = b"v1"


def _keys(secret=None, purpose=b""):
    s = (secret if secret is not None else os.environ.get("CLOUD_KEY_SECRET", "")).strip()
    if len(s) < 16: return None
    root = hashlib.sha256(b"switchboard-keybox:" + s.encode()).digest()
    return (hmac.new(root, purpose + b"enc", hashlib.sha256).digest(), hmac.new(root, purpose + b"mac", hashlib.sha256).digest())


def enabled():
    return _keys() is not None


def _stream(k, nonce, n):
    blocks = [hmac.new(k, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest() for i in range((n + 31) // 32)]
    return b"".join(blocks)[:n]


def seal(plain, secret=None):
    keys = _keys(secret)
    if not keys: raise RuntimeError("CLOUD_KEY_SECRET is not set")
    ek, mk = keys
    data = plain.encode(); nonce = secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(data, _stream(ek, nonce, len(data))))
    tag = hmac.new(mk, V + nonce + ct, hashlib.sha256).digest()
    return "v1." + base64.urlsafe_b64encode(nonce + ct + tag).decode()


def open_(box, secret=None):
    """The key in a box, or None when the box is damaged or was sealed with another secret."""
    keys = _keys(secret)
    if not keys or not isinstance(box, str) or not box.startswith("v1."): return None
    ek, mk = keys
    try: raw = base64.urlsafe_b64decode(box[3:].encode())
    except ValueError: return None
    if len(raw) < 48: return None
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    if not hmac.compare_digest(tag, hmac.new(mk, V + nonce + ct, hashlib.sha256).digest()): return None
    return bytes(a ^ b for a, b in zip(ct, _stream(ek, nonce, len(ct)))).decode()


def _xor(a, b):
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big") if a else b""


def seal_bytes(data, purpose, secret=None):
    """seal() for bytes of any size, with keys of their own purpose (e.g. b"snapshot:")."""
    keys = _keys(secret, purpose)
    if not keys: raise RuntimeError("CLOUD_KEY_SECRET is not set")
    ek, mk = keys; nonce = secrets.token_bytes(16)
    ct = _xor(data, _stream(ek, nonce, len(data)))
    return "v1." + base64.urlsafe_b64encode(nonce + ct + hmac.new(mk, V + nonce + ct, hashlib.sha256).digest()).decode()


def open_bytes(box, purpose, secret=None):
    """The bytes in a seal_bytes box, or None when it's damaged, of another purpose, or sealed with another secret."""
    keys = _keys(secret, purpose)
    if not keys or not isinstance(box, str) or not box.startswith("v1."): return None
    ek, mk = keys
    try: raw = base64.urlsafe_b64decode(box[3:].encode())
    except ValueError: return None
    if len(raw) < 48: return None
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    if not hmac.compare_digest(tag, hmac.new(mk, V + nonce + ct, hashlib.sha256).digest()): return None
    return _xor(ct, _stream(ek, nonce, len(ct)))

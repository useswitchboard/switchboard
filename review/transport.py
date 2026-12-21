"""Single synthetic private chat. Bot API traffic stays on loopback."""
import base64
import json
import secrets
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

OWNER, BOT, MANAGER = 52, 3001, 1000  # synthetic identities from test_cloud_chatgpt
LIMIT = 2 * 1024 * 1024


class Chat(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Telegram)
        self.lock = threading.Lock()
        self.inbox = threading.Lock()
        self.messages = deque(maxlen=100)
        self.files = {}
        self.seq = 100
        self.tokens = {n: f"{n}:{secrets.token_urlsafe(24)}" for n in (BOT, MANAGER)}

    def next_id(self):
        self.seq += 1
        return self.seq

    def deliver(self, bot, text, content=None):
        if not bot.ready():
            return 409
        if not isinstance(text, str) or not text.strip() or len(text) > 4096:
            return 400
        message = {"date": int(time.time()), "from": {"id": OWNER, "first_name": "Reviewer"},
                   "chat": {"id": OWNER, "type": "private"}, "text": text}
        if content is not None:
            if not isinstance(content, str):
                return 400
            data = base64.b64decode(content, validate=True)
            if not 0 < len(data) <= LIMIT:
                return 413
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                ext, mime = "png", "image/png"
            elif data.startswith(b"\xff\xd8\xff"):
                ext, mime = "jpg", "image/jpeg"
            else:
                data.decode("utf-8")
                if b"\0" in data or len(data) > 100000:
                    return 400
                ext, mime = "txt", "text/plain"
            fid = secrets.token_hex(16) + "_" + ext
            message["document"] = dict(file_id=fid, file_name="attachment." + ext,
                                       file_size=len(data), mime_type=mime)
            message["caption"] = message.pop("text")
            text += f" [{ext.upper()}]"
        with self.inbox:
            with self.lock:
                if content is not None:
                    if len(self.files) >= 12:
                        del self.files[next(iter(self.files))]
                    self.files[fid] = time.monotonic(), data
                mid = message["message_id"] = self.next_id()
                self.messages.append(dict(id=mid, sender="You", text=text))
            return bot.webhook({"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret},
                               json.dumps(dict(update_id=mid, message=message)).encode())

    def api(self, bot, method, p):
        # Only simulate calls that the demo bot actually needs. Never forward requests.
        if method == "getMe":
            return dict(id=bot, username=f"bot{bot}", first_name="Switchboard", is_bot=True,
                        can_read_all_group_messages=True)
        if method == "getManagedBotToken" and bot == MANAGER and p.get("user_id") == str(BOT):
            return self.tokens[BOT]
        if method == "getMyName":
            return {"name": "ChatGPT"}
        if method == "getMyDescription":
            return {"description": ""}
        if method == "getMyShortDescription":
            return {"short_description": ""}
        if method == "getMyCommands":
            return []
        if method.startswith("set") or method == "deleteWebhook":
            return True
        if bot != BOT:
            return None
        if method == "getFile":
            fid = p.get("file_id")
            return {"file_path": fid + "." + fid.split("_")[-1]} if fid in self.files else None
        if p.get("chat_id") != str(OWNER):
            return None
        if method == "getChat":
            return {"id": OWNER, "type": "private", "first_name": "Reviewer"}
        if method in ("sendChatAction", "sendMessageDraft"):
            return True
        if method in ("sendMessage", "sendRichMessage"):
            mid = self.next_id()
            text = json.loads(p["rich_message"])["markdown"] if "rich_message" in p else p["text"]
            self.messages.append(dict(id=mid, sender="Bot", text=text))
            return {"message_id": mid}
        if method in ("editMessageText", "deleteMessage"):
            for row in self.messages:
                if row["sender"] == "Bot" and str(row["id"]) == p.get("message_id"):
                    if method == "deleteMessage":
                        self.messages.remove(row)
                    else:
                        row["text"] = p["text"]
                    return True
        return None


class Telegram(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        prefix = f"/file/bot{self.server.tokens[BOT]}/"
        if not self.path.startswith(prefix):
            return self.reply(404, b"")
        with self.server.lock:
            _, data = self.server.files.get(self.path[len(prefix):].partition(".")[0], (0, None))
        self.reply(200 if data else 404, data or b"")

    def do_POST(self):
        path, _, method = self.path.rpartition("/")
        bot = next((n for n, token in self.server.tokens.items() if path == "/bot" + token), None)
        if not bot:
            return self.reply(404, b"")
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        p = {} if "multipart" in self.headers.get("Content-Type", "") else {
            k: v[0] for k, v in parse_qs(raw.decode()).items()}
        with self.server.lock:
            result = self.server.api(bot, method, p)
        if result is None:
            return self.reply(400, b'{"ok":false,"description":"Unavailable in demo"}')
        self.reply(200, json.dumps(dict(ok=True, result=result)).encode())

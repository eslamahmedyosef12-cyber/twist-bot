"""Vercel Python function: نقطة الويب هوك بتاعة تيليجرام."""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TWIST_STORAGE", "supabase")

import twist_bot as tb  # noqa: E402

_BOT = None
_LAST_TICK = {"at": 0.0}


def _build_config():
    config = tb.load_config()
    tb.setup_storage(config)
    if tb.STORAGE["mode"] in ("upstash", "supabase"):
        remote = tb.store_load("twist_bot_config", {})
        if isinstance(remote, dict) and remote:
            for key in tb.DEFAULT_CONFIG:
                if key in remote:
                    config[key] = remote[key]
        owners = list(config.get("owner_ids") or [])
        for item in (os.environ.get("TWIST_BOT_OWNER_IDS") or "").replace(";", ",").split(","):
            item = item.strip()
            if item and item not in owners:
                owners.append(item)
        config["owner_ids"] = owners
        tb.restore_daily_log()
    token = (os.environ.get(tb.TOKEN_ENV) or "").strip()
    if token:
        config["token"] = token
    return config


def get_bot():
    global _BOT
    if _BOT is None:
        _BOT = tb.Bot(_build_config())
    return _BOT


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send(200, "twist-bot vercel alive")

    def do_POST(self):
        secret = (os.environ.get("TG_SECRET") or "").strip()
        if secret and self.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
            self._send(403, "forbidden")
            return
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        started = time.time()
        try:
            update = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._send(400, "bad json")
            return
        try:
            bot = get_bot()
            if time.time() - _LAST_TICK["at"] > 600:
                _LAST_TICK["at"] = time.time()
                try:
                    bot.tick_scheduler()
                except Exception:
                    pass
            bot.handle_update(update)
        except Exception as exc:  # مايوقعش الويب هوك مهما حصل
            tb.log("خطأ في الويب هوك: %s" % exc)
        finally:
            try:
                tb.persist_daily_log()
            except Exception:
                pass
        self._send(200, "ok %.2fs" % (time.time() - started))

    def _send(self, code, text):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

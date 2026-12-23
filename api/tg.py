"""Vercel Python function: نقطة الويب هوك بتاعة تيليجرام."""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("TWIST_STORAGE", "supabase")

import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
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
        path = self.path or ""
        if "feed=update" in path or path.endswith("/update.json"):
            payload = kv_get_key("app_update") or {"error": "not_uploaded", "version": None, "url": None}
            self._json(payload)
            return
        if "feed=apk" in path or path.endswith("/TwistGoo.apk"):
            blob = kv_get_key("app_apk")
            if not isinstance(blob, dict) or not blob.get("base64"):
                self._send(404, "apk not uploaded")
                return
            import base64 as _b64
            data = _b64.b64decode(blob["base64"])
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Disposition", 'attachment; filename="TwistGoo.apk"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if "proxies" in path:
            try:
                payload = serve()
            except Exception:
                import traceback
                tb_text = traceback.format_exc().splitlines()[-3:]
                payload = {"error": " | ".join(tb_text)[:400], "proxies": []}
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=60")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._send(200, "twist-bot vercel alive")

    def do_POST(self):
        secret = (os.environ.get("TG_SECRET") or "").strip()
        if not secret or self.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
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

    def _json(self, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "public, max-age=60")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send(self, code, text):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# ---------- بروكسيات مصرية (feed) ----------
"""feed — قايمة بروكسيات مصرية شغالة على تويست، بتتحدث لوحدها كل 20 دقيقة."""

SB_URL = os.environ.get("SB_URL", "").rstrip("/")
SB_KEY = os.environ.get("SB_KEY", "")
KV = "/rest/v1/twistbot_kv"
KEY = "eg_proxies"
MAX_AGE = 20 * 60

SOURCES = [
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/EG/data.txt",
    "https://proxylist.geonode.com/api/proxy-list?limit=100&page=1&sort_by=lastChecked&sort_type=desc&country=EG",
]
TWIST_PROBE = "https://api.twistmena.com/music/user/loyalty/balance/details"


def kv_get_key(name):
    if not (SB_URL and SB_KEY):
        return None
    req = urllib.request.Request(SB_URL + KV + "?key=eq.%s&select=value" % name,
                                 headers={"apikey": SB_KEY, "Authorization": "Bearer " + SB_KEY})
    try:
        rows = json.load(urllib.request.urlopen(req, timeout=10))
        return rows[0]["value"] if rows else None
    except Exception:
        return None


def kv_get():
    if not (SB_URL and SB_KEY):
        return None
    req = urllib.request.Request(SB_URL + KV + "?key=eq.%s&select=value" % KEY,
                                 headers={"apikey": SB_KEY, "Authorization": "Bearer " + SB_KEY})
    try:
        rows = json.load(urllib.request.urlopen(req, timeout=10))
        return rows[0]["value"] if rows else None
    except Exception:
        return None


def kv_put(value):
    if not (SB_URL and SB_KEY):
        return
    body = json.dumps([{"key": KEY, "value": value}]).encode()
    req = urllib.request.Request(SB_URL + KV + "?on_conflict=key", data=body, method="POST",
                                 headers={"apikey": SB_KEY, "Authorization": "Bearer " + SB_KEY,
                                          "Content-Type": "application/json",
                                          "Prefer": "resolution=merge-duplicates,return=minimal"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass


def fetch_candidates():
    out = set()
    for url in SOURCES:
        try:
            raw = urllib.request.urlopen(url, timeout=8).read().decode("utf-8", "ignore")
        except Exception:
            continue
        if url.endswith(".json") or raw.lstrip().startswith("{"):
            try:
                data = json.loads(raw)
                for row in data.get("data", []):
                    for proto in (row.get("protocols") or ["http"]):
                        kind = "http" if proto in ("http", "https") else proto
                        out.add((kind, row["ip"], str(row["port"])))
            except Exception:
                continue
        else:
            for line in raw.splitlines():
                m = re.match(r"(?:(socks5|socks4|http|https)://)?([\d.]+):(\d+)", line.strip())
                if m:
                    kind = "http" if (m.group(1) or "http") in ("http", "https") else m.group(1)
                    out.add((kind, m.group(2), m.group(3)))
    return sorted(out)


def probe(item):
    kind, host, port = item
    url = "http://%s:%s" % (host, port)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": url, "https": url}))
    started = time.time()
    try:
        req = urllib.request.Request(TWIST_PROBE, headers={"channel": "mobileapp", "platform": "android"})
        resp = opener.open(req, timeout=12)
        code = resp.status
        body = resp.read(120).decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            body = exc.read(120).decode("utf-8", "ignore")
        except Exception:
            body = ""
    except Exception:
        return None
    ms = int((time.time() - started) * 1000)
    reaches_twist = code == 401 or "Unauthorized" in body
    if not reaches_twist:
        return None
    return {"type": kind, "host": host, "port": int(port), "url": url,
            "twist_status": code, "latency_ms": ms, "user": None, "password": None}


def refresh():
    candidates = fetch_candidates()
    alive = []
    if candidates:
        with ThreadPoolExecutor(max_workers=24) as pool:
            for result in pool.map(probe, candidates):
                if result:
                    alive.append(result)
    alive.sort(key=lambda item: item["latency_ms"])
    payload = {
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checked": len(candidates),
        "count": len(alive),
        "note": "HTTP CONNECT proxies with an Egyptian exit that reach api.twistmena.com; no auth required.",
        "proxies": alive,
    }
    kv_put(payload)
    return payload




def serve():
    cached = kv_get()
    fresh = False
    if isinstance(cached, dict) and cached.get("updated_at"):
        try:
            age = time.time() - time.mktime(time.strptime(cached["updated_at"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
            fresh = age < MAX_AGE
        except Exception:
            fresh = False
    payload = cached if fresh else refresh()
    if not isinstance(payload, dict):
        payload = {"updated_at": None, "checked": 0, "count": 0, "proxies": [], "note": "unavailable"}
    return payload

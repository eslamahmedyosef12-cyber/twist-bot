"""يختبر بوابة السر في api/tg.py: لازم ترفض لما TG_SECRET مش متظبط أو الهيدر غلط."""
import io
import json
import os
import sys

REPO = "/workspace/twistbot/repo"
sys.path.insert(0, os.path.join(REPO, "api"))
sys.path.insert(0, REPO)
os.environ["TWIST_STORAGE"] = "file"

import importlib.util

spec = importlib.util.spec_from_file_location("tg", os.path.join(REPO, "api", "tg.py"))
tg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tg)


class FakeBot:
    def tick_scheduler(self):
        pass

    def handle_update(self, update):
        FakeBot.seen = update


def call(secret_env, header_value):
    if secret_env is None:
        os.environ.pop("TG_SECRET", None)
    else:
        os.environ["TG_SECRET"] = secret_env
    tg.get_bot = lambda: FakeBot()
    tg.tb.persist_daily_log = lambda: None
    tg._LAST_TICK["at"] = 0.0

    h = object.__new__(tg.handler)
    h.requestline = "POST /api/tg HTTP/1.1"
    h.command = "POST"
    h.request_version = "HTTP/1.1"
    h.client_address = ("127.0.0.1", 1234)
    h.server = type("S", (), {"server_name": "test", "server_port": 80})()
    h.headers = {}
    if header_value is not None:
        h.headers["X-Telegram-Bot-Api-Secret-Token"] = header_value
    body = json.dumps({"update_id": 1}).encode()
    h.rfile = io.BytesIO(body)
    h.wfile = io.BytesIO()
    h.headers["content-length"] = str(len(body))
    h.do_POST()
    status = h.wfile.getvalue().decode("utf-8", "ignore").split("\r\n")[0]
    return status, h.wfile.getvalue().decode("utf-8", "ignore")


cases = [
    ("secret غير متظبط + مفيش هيدر", None, None, "403"),
    ("secret متظبط + مفيش هيدر", "s3cret", None, "403"),
    ("secret متظبط + هيدر غلط", "s3cret", "wrong", "403"),
    ("secret متظبط + هيدر صح", "s3cret", "s3cret", "200"),
]

fail = 0
for name, sec, hdr, want in cases:
    status, raw = call(sec, hdr)
    got = status.split()[1] if len(status.split()) > 1 else "?"
    ok = got == want
    if not ok:
        fail += 1
    print(("PASS" if ok else "FAIL"), name, "->", got, "(متوقع", want + ")")

print("FAILURES:", fail)
sys.exit(1 if fail else 0)

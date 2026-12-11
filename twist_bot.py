#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
============================================================
 Twist Music Helper - بوت تيليجرام
 ----------------------------------------------------------
 تطوير وإعادة بناء      : المصري Goo - يوسف إسلام عبد الصبور
 الإصدار                 : 1.0
============================================================

البوت ده بيلف نفس سكربت Twist Music Helper ويشغّله من تيليجرام،
فمش محتاج تفتح الكمبيوتر خالص.

ملفات لازم تكون جنبه:
  twist_helper.py    -> السكربت نفسه (نسخة 2.0)
  twist_bot_config.json  -> الإعدادات والتوكن (بيتعمل لوحده أول مرة)

التشغيل:
  python twist_bot.py                 # تشغيل مستمر (long polling)
  python twist_bot.py --once          # يشوف الرسايل الجديدة ويقفل (للكرون)
  python twist_bot.py --check         # يتأكد إن التوكن شغال ويقفل

مهم: توكن البوت سر. متحطهوش في أي شات ولا رسالة. حطه في ملف
twist_bot_config.json على الجهاز/السيرفر، أو في متغير بيئة TWIST_BOT_TOKEN.
"""

import html
import json
import os
import sys
import time
import uuid
import argparse
import threading
import traceback
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    import twist_helper as H
except ImportError:
    print("لازم ملف twist_helper.py يكون جنب البوت في نفس الفولدر.")
    raise SystemExit(1)

TOKEN_ENV = "TWIST_BOT_TOKEN"
CONFIG_FILE = os.path.join(BASE_DIR, "twist_bot_config.json")
ACCOUNTS_FILE = os.path.join(BASE_DIR, "twist_bot_accounts.json")
STATE_FILE = os.path.join(BASE_DIR, "twist_bot_state.json")
LOG_FILE = os.path.join(BASE_DIR, "twist_bot.log")

DEFAULT_CONFIG = {
    "token": "",
    "storage": "file",
    "upstash_url": "",
    "upstash_token": "",
    "owner_ids": [],
    "daily_run_time": "09:00",
    "auto_enabled": True,
    "dry_run": False,
    "monthly_limit": 2000,
    "poll_timeout": 25,
    "log_lines": 30,
}

CALLBACK_TTL = 180  # ثانية صلاحية زر التأكيد
INBOX_KEY = "twist:inbox"  # طابور التحديثات اللي الويب هوك بيحطها


# ============================================================
# 1) أدوات صغيرة
# ============================================================

def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(message):
    line = "[%s] %s" % (now_text(), message)
    try:
        print(line)
    except Exception:
        pass
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return default
    if isinstance(default, dict) and not isinstance(data, dict):
        return default
    if isinstance(default, list) and not isinstance(data, list):
        return default
    return data


def write_json(path, data):
    temp = path + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temp, path)
        if path in (ACCOUNTS_FILE, CONFIG_FILE):
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        return True
    except OSError as exc:
        log("فشل كتابة %s: %s" % (path, exc))
        try:
            if os.path.exists(temp):
                os.remove(temp)
        except OSError:
            pass
        return False


def esc(text):
    return html.escape(str(text or ""), quote=False)


# ============================================================
# 1b) التخزين: ملف محلي أو Upstash Redis (لو شغال على كرون سحابي)
# ============================================================

STORAGE = {"mode": "file", "url": "", "token": ""}
DATA_DIR = BASE_DIR  # مكان ملفات الحسابات والحالة


def _sb_request(method, table, params=None, body=None, prefer=None):
    """طلب واحد على PostgREST بتاع Supabase."""
    if H.requests is None:
        raise RuntimeError("requests مش موجودة")
    headers = {
        "apikey": STORAGE["token"],
        "Authorization": "Bearer " + STORAGE["token"],
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    response = H.requests.request(
        method, STORAGE["url"] + "/rest/v1/" + table,
        params=params, json=body, headers=headers, timeout=(10, 30),
    )
    if response.status_code >= 400:
        raise RuntimeError("Supabase HTTP %d: %s" % (response.status_code, response.text[:120]))
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def setup_storage(config):
    """يختار مكان حفظ الحسابات والحالة.

    file    -> ملفات جنب البوت (تشغيل مستمر على جهاز/سيرفر)
    upstash -> قاعدة Redis مجانية عن طريق REST (لما البوت يشتغل من كرون
               والملفات مش بتفضل موجودة بين التشغيلات)
    """
    mode = str(os.environ.get("TWIST_STORAGE") or config.get("storage") or "file").strip().lower()
    sb_url = (os.environ.get("SB_URL") or config.get("sb_url") or "").strip().rstrip("/")
    sb_key = (os.environ.get("SB_KEY") or config.get("sb_key") or "").strip()
    url = (os.environ.get("UPSTASH_REDIS_REST_URL") or config.get("upstash_url") or "").strip()
    token = (os.environ.get("UPSTASH_REDIS_REST_TOKEN") or config.get("upstash_token") or "").strip()
    if mode == "supabase" and sb_url and sb_key:
        STORAGE.update({"mode": "supabase", "url": sb_url, "token": sb_key,
                        "fb_url": url, "fb_token": token})
    elif mode == "upstash" and url and token:
        STORAGE.update({"mode": "upstash", "url": url.rstrip("/"), "token": token})
    else:
        if mode == "upstash":
            log("إعدادات Upstash ناقصة، هكمل بالملفات المحلية.")
        STORAGE.update({"mode": "file", "url": "", "token": ""})
    log("التخزين: %s" % STORAGE["mode"])
    return STORAGE["mode"]


def _upstash(command, *args):
    """تنفيذ أمر Redis بسيط عن طريق REST."""
    if H.requests is None:
        raise RuntimeError("requests مش موجودة")
    payload = [command] + [str(a) for a in args]
    response = H.requests.post(
        STORAGE["url"], json=payload,
        headers={"Authorization": "Bearer " + STORAGE["token"]},
        timeout=(10, 30),
    )
    if response.status_code >= 400:
        raise RuntimeError("Upstash HTTP %d" % response.status_code)
    data = response.json()
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data.get("result") if isinstance(data, dict) else None


def store_load(name, default):
    """قراءة JSON من التخزين الحالي."""
    if STORAGE["mode"] == "supabase":
        try:
            rows = _sb_request("GET", "twistbot_kv",
                               params={"key": "eq." + name, "select": "value"})
        except Exception as exc:
            log("فشل قراءة %s من Supabase: %s" % (name, exc))
            return default
        if not rows:
            return default
        value = rows[0].get("value")
        return value if isinstance(value, type(default)) else default
    if STORAGE["mode"] == "upstash":
        try:
            raw = _upstash("GET", "twist:" + name)
        except Exception as exc:
            log("فشل قراءة %s من Upstash: %s" % (name, exc))
            return default
        if not raw:
            return default
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return default
        return data if isinstance(data, type(default)) else default
    return read_json(os.path.join(DATA_DIR, name + ".json"), default)


def store_save(name, data):
    """كتابة JSON في التخزين الحالي."""
    if STORAGE["mode"] == "supabase":
        try:
            _sb_request("POST", "twistbot_kv", params={"on_conflict": "key"},
                        body={"key": name, "value": data},
                        prefer="resolution=merge-duplicates,return=minimal")
            return True
        except Exception as exc:
            log("فشل حفظ %s في Supabase: %s" % (name, exc))
            return False
    if STORAGE["mode"] == "upstash":
        try:
            _upstash("SET", "twist:" + name, json.dumps(data, ensure_ascii=False))
            return True
        except Exception as exc:
            log("فشل حفظ %s في Upstash: %s" % (name, exc))
            return False
    return write_json(os.path.join(DATA_DIR, name + ".json"), data)


def restore_daily_log():
    """يرجّع سجل الأيام من التخزين البعيد، لأن الكرون بيبدأ من فولدر فاضي."""
    if STORAGE["mode"] not in ("upstash", "supabase"):
        return
    data = store_load("twist_daily_log", {})
    if isinstance(data, dict) and data:
        try:
            H.save_daily_log(data)
        except Exception as exc:
            log("فشل استرجاع السجل اليومي: %s" % exc)


def persist_daily_log():
    """يحفظ سجل الأيام في التخزين البعيد بعد أي تشغيل."""
    if STORAGE["mode"] not in ("upstash", "supabase"):
        return
    try:
        store_save("twist_daily_log", H.load_daily_log())
    except Exception as exc:
        log("فشل حفظ السجل اليومي: %s" % exc)


def load_config():
    config = dict(DEFAULT_CONFIG)
    stored = read_json(CONFIG_FILE, {})
    if isinstance(stored, dict):
        for key, default in DEFAULT_CONFIG.items():
            if key in stored:
                config[key] = stored[key]
    if not os.path.exists(CONFIG_FILE):
        write_json(CONFIG_FILE, config)
    if (os.environ.get("UPSTASH_REDIS_REST_URL") or "").strip() and (
            os.environ.get("UPSTASH_REDIS_REST_TOKEN") or "").strip():
        config["storage"] = "upstash"
    env_token = os.environ.get(TOKEN_ENV, "").strip()
    if env_token:
        config["token"] = env_token
    owners = config.get("owner_ids") or []
    if isinstance(owners, (str, int)):
        owners = [owners]
    config["owner_ids"] = [str(item).strip() for item in owners if str(item).strip()]
    env_owners = (os.environ.get("TWIST_BOT_OWNER_IDS") or "").replace(";", ",")
    for item in env_owners.split(","):
        item = item.strip()
        if item and item not in config["owner_ids"]:
            config["owner_ids"].append(item)
    return config


def load_accounts():
    data = store_load("twist_bot_accounts", {})
    if not isinstance(data, dict):
        data = {}
    accounts = data.get("accounts")
    if not isinstance(accounts, dict):
        accounts = {}
    return {"accounts": accounts, "default": data.get("default") or ""}


def save_accounts(data):
    return store_save("twist_bot_accounts", data)


def load_state():
    data = store_load("twist_bot_state", {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("last_auto_date", "")
    data.setdefault("last_runs", {})
    return data


def save_state(data):
    return store_save("twist_bot_state", data)


# ============================================================
# 2) تيليجرام (من غير أي مكتبة خارجية)
# ============================================================

class TelegramError(Exception):
    def __init__(self, message, status=None, retry_after=None):
        Exception.__init__(self, message)
        self.message = message
        self.status = status
        self.retry_after = retry_after


def keyboard_markup(keyboard):
    """تيليجرام بيطلب الأزرار كـ objects، والكود بيبنيها (نص، داتا)."""
    rows = []
    for row in keyboard or []:
        buttons = []
        for button in row:
            if isinstance(button, dict):
                buttons.append(button)
            elif isinstance(button, (list, tuple)) and len(button) >= 2:
                buttons.append({"text": str(button[0]), "callback_data": str(button[1])})
        if buttons:
            rows.append(buttons)
    return rows


class Telegram(object):
    """كل التعامل مع تيليجرام في مكان واحد، عن طريق requests بس."""

    def __init__(self, token):
        self.token = token
        self.base = "https://api.telegram.org/bot%s/" % token

    def call(self, method, **params):
        if H.requests is None:
            raise TelegramError("مكتبة requests مش موجودة.")
        url = self.base + method
        try:
            response = H.requests.post(url, json=params, timeout=(10, 60))
        except H.requests.exceptions.RequestException as exc:
            raise TelegramError("مشكلة اتصال بتيليجرام: %s" % H.short_error(exc))
        try:
            data = response.json()
        except ValueError:
            raise TelegramError("رد تيليجرام مش مفهوم (HTTP %s)." % response.status_code,
                                response.status_code)
        if not isinstance(data, dict):
            raise TelegramError("رد تيليجرام غير متوقع.", response.status_code)
        if not data.get("ok"):
            description = str(data.get("description") or "خطأ غير معروف")
            retry_after = None
            parameters = data.get("parameters") or {}
            if isinstance(parameters, dict) and parameters.get("retry_after"):
                retry_after = int(parameters["retry_after"])
            raise TelegramError(description, response.status_code, retry_after)
        return data.get("result")

    # ---------- الرسايل ----------

    def send(self, chat_id, text, keyboard=None, preview=False):
        params = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": not preview,
        }
        if keyboard:
            params["reply_markup"] = {"inline_keyboard": keyboard_markup(keyboard)}
        return self.call("sendMessage", **params)

    def edit(self, chat_id, message_id, text, keyboard=None):
        params = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if keyboard:
            params["reply_markup"] = {"inline_keyboard": keyboard_markup(keyboard)}
        return self.call("editMessageText", **params)

    def answer_callback(self, callback_id, text=""):
        try:
            self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)
        except TelegramError:
            pass

    def get_updates(self, offset=None, timeout=25, limit=50):
        params = {"timeout": timeout, "limit": limit, "allowed_updates": ["message", "callback_query"]}
        if offset:
            params["offset"] = offset
        return self.call("getUpdates", **params) or []

    def me(self):
        return self.call("getMe") or {}


# ============================================================
# 3) الحسابات والجلسات
# ============================================================

def account_list():
    data = load_accounts()
    return data, sorted(data["accounts"].keys())


def account_label(phone):
    data, _phones = account_list()
    entry = data["accounts"].get(str(phone)) or {}
    label = entry.get("label") or ""
    return label or H.mask_phone(phone)


def make_api(phone):
    """بينشئ كائن API جاهز بالجلسة المحفوظة للحساب ده."""
    data, _phones = account_list()
    entry = data["accounts"].get(str(phone)) or {}
    api = H.TwistMusicAPI()
    api.apply_session(entry.get("session") or {})
    if not api.phone:
        api.phone = str(phone)
    return api


def save_account_session(phone, api, label=""):
    data, _phones = account_list()
    entry = data["accounts"].get(str(phone)) or {}
    entry["session"] = api.session_payload()
    entry["added_at"] = entry.get("added_at") or now_text()
    entry["updated_at"] = now_text()
    if label:
        entry["label"] = label
    data["accounts"][str(phone)] = entry
    if not data.get("default"):
        data["default"] = str(phone)
    return save_accounts(data)


def remove_account(phone):
    data, _phones = account_list()
    if str(phone) not in data["accounts"]:
        return False
    data["accounts"].pop(str(phone), None)
    if data.get("default") == str(phone):
        remaining = sorted(data["accounts"].keys())
        data["default"] = remaining[0] if remaining else ""
    return save_accounts(data)


# ============================================================
# 4) البوت
# ============================================================

class Bot(object):
    def __init__(self, config):
        self.config = config
        self.tg = Telegram(config["token"])
        self.owners = set(config.get("owner_ids") or [])
        self.pending = {}       # chat_id -> حالة تسجيل دخول
        self.nonces = {}        # nonce -> تفاصيل تأكيد السحب
        self.lock = threading.Lock()
        self._lock_guard = threading.Lock()
        self._account_locks = {}  # phone -> قفل مستقل لكل حساب
        self.state = load_state()
        self.owners |= set(str(item) for item in (self.state.get("owners") or []))
        self.running = True

    # ---------- أدوات ----------

    @property
    def dry_run(self):
        return bool(self.config.get("dry_run"))

    def is_owner(self, user_id, chat_id=None):
        if not self.owners:
            return False
        return str(user_id) in self.owners or (chat_id is not None and str(chat_id) in self.owners)

    def bind_owner(self, user_id):
        """أول /start على بوت لسه محدش يعرفه بيحجز صاحبه."""
        uid = str(user_id or "").strip()
        if not uid or uid in self.owners:
            return
        self.owners.add(uid)
        saved = self.state.setdefault("owners", [])
        if uid not in saved:
            saved.append(uid)
        save_state(self.state)
        log("اتربط صاحب البوت: %s" % uid)

    def reply(self, chat_id, text, keyboard=None):
        try:
            self.tg.send(chat_id, text, keyboard)
        except TelegramError as exc:
            log("فشل إرسال رسالة: %s" % exc.message)

    def notify_owners(self, text, keyboard=None):
        for owner in self.owners:
            self.reply(owner, text, keyboard)

    def account_for_chat(self, chat_id):
        """الحساب المختار حاليًا للشات ده."""
        data, phones = account_list()
        if not phones:
            return None
        selected = (self.state.get("selected") or {}).get(str(chat_id))
        if selected in data["accounts"]:
            return selected
        default = data.get("default")
        if default in data["accounts"]:
            return default
        return phones[0]

    def select_account(self, phone, chat_id):
        self.state.setdefault("selected", {})[str(chat_id)] = str(phone)
        save_state(self.state)
        data, _phones = account_list()
        data["default"] = str(phone)
        save_accounts(data)
        return str(phone)

    # ---------- لوحات ----------

    def main_keyboard(self):
        rows = [
            [("📊 الحالة", "m:st"), ("💰 الرصيد", "m:bal")],
            [("⚡ جمع المهام", "m:col"), ("🎁 سحب باقة", "m:red")],
            [("📄 التقرير", "m:rep"), ("📜 اللوج", "m:log")],
            [("👤 الحسابات", "m:acc"), ("⚙️ الإعدادات", "m:set")],
            [("🚀 جمع الكل", "m:runall"), ("🔐 الجلسات", "m:check")],
        ]
        return rows

    def accounts_keyboard(self, chat_id=""):
        data, phones = account_list()
        rows = []
        current = self.account_for_chat(chat_id)
        for phone in phones:
            mark = "✅ " if phone == current else ""
            rows.append([(mark + account_label(phone), "a:" + phone)])
        rows.append([("➕ إضافة حساب", "m:login"), ("🗑 مسح حساب", "m:del")])
        rows.append([("⬅️ رجوع", "m:home")])
        return rows

    # ---------- الرسالة الافتتاحية ----------

    def welcome_text(self):
        data, phones = account_list()
        lines = [
            "<b>Twist Music Helper</b> 🤖",
            "تطوير: %s" % esc(H.DEVELOPER_NAME),
            "",
            "الحسابات: <b>%d</b>" % len(phones),
        ]
        if not phones:
            lines.append("")
            lines.append("ابدأ بإضافة حسابك: اضغط <b>إضافة حساب</b> أو اكتب /login")
        lines.append("")
        lines.append("أي حاجة بتعملها من هنا بتتنفذ على جهازي/السيرفر، مش على كمبيوترك.")
        return "\n".join(lines)

    def send_home(self, chat_id):
        self.reply(chat_id, self.welcome_text(), self.main_keyboard())

    # ---------- الحالة ----------

    def status_text(self, chat_id):
        data, phones = account_list()
        lines = ["<b>📊 الحالة</b>", ""]
        if not phones:
            lines.append("مفيش حساب مضاف.")
        else:
            current = self.account_for_chat(chat_id)
            for phone in phones:
                entry = data["accounts"].get(phone) or {}
                days = H.phone_days(phone)
                today = datetime.now().strftime("%Y-%m-%d")
                collected = "جمع النهارده ✅" if today in days else "لسه ما جمعش ⏳"
                mark = "👉 " if phone == current else "• "
                last = (self.state.get("last_runs") or {}).get(phone) or "—"
                lines.append("%s<b>%s</b>" % (mark, esc(account_label(phone))))
                lines.append("   %s | آخر تشغيل: %s" % (collected, esc(last)))
        lines.append("")
        auto = "شغال" if self.config.get("auto_enabled") else "موقوف"
        lines.append("التشغيل اليومي: <b>%s</b> الساعة <b>%s</b>"
                     % (auto, esc(self.config.get("daily_run_time"))))
        lines.append("وضع التجربة: <b>%s</b>" % ("مفعل" if self.dry_run else "مقفول"))
        lines.append("الحد الشهري: <b>%s</b> وحدة" % esc(self.config.get("monthly_limit")))
        return "\n".join(lines)

    # ---------- الرصيد ----------

    def balance_text(self, chat_id):
        phone = self.account_for_chat(chat_id)
        if not phone:
            return "مفيش حساب. اضغط ➕ إضافة حساب."
        api = make_api(phone)
        if not api.has_auth():
            return "الحساب %s محتاج تسجيل دخول من جديد (/login)." % esc(account_label(phone))
        lines = ["<b>💰 %s</b>" % esc(account_label(phone)), ""]
        try:
            balance = api.get_balance()
            lines.append("الرصيد: <b>%d</b> نقطة" % balance)
        except H.ApiError as exc:
            lines.append("الرصيد: غير متاح (%s)" % esc(exc.message))
        try:
            used, undated = api.monthly_units_used()
            limit = H.to_int(self.config.get("monthly_limit"), 2000)
            lines.append("مسحوب هذا الشهر: <b>%d</b> من %d" % (used, limit))
            lines.append("المتبقي: <b>%d</b> وحدة" % max(0, limit - used))
            if undated:
                lines.append("<i>%d عملية من غير تاريخ واضح اتحسبت على الشهر.</i>" % undated)
        except H.ApiError as exc:
            lines.append("حد الشهر: غير متاح (%s)" % esc(exc.message))
        return "\n".join(lines)

    # ---------- جمع المهام ----------

    def do_collect(self, chat_id, phone=None, auto=False):
        phone = phone or self.account_for_chat(chat_id)
        if not phone:
            self.reply(chat_id, "مفيش حساب مضاف. اضغط ➕ إضافة حساب.", self.accounts_keyboard(chat_id))
            return
        if H.already_collected_today(phone) and not auto:
            self.reply(chat_id,
                       "الحساب <b>%s</b> جمع مهامه النهارده بالفعل ✅\n"
                       "لو عايز تسحب باقة، اضغط 🎁 سحب باقة." % esc(account_label(phone)),
                       self.main_keyboard())
            return
        api = make_api(phone)
        if not api.has_auth():
            self.reply(chat_id, "الحساب محتاج تسجيل دخول من جديد. اكتب /login")
            return
        target = chat_id if not auto else None
        if target:
            self.reply(chat_id, "⏳ بجمع مهام <b>%s</b>..." % esc(account_label(phone)))

        def worker():
            with self.account_lock(phone):
                text = self._collect_now(api, phone)
            if target:
                self.reply(target, text, self.main_keyboard())
            else:
                self.notify_owners(text)

        threading.Thread(target=worker, daemon=True).start()

    def _collect_now(self, api, phone):
        """التجميع الفعلي. بيرجّع نص الملخص."""
        try:
            before = api.get_balance()
        except H.ApiError as exc:
            return "❌ مش هبدأ التجميع: %s" % esc(exc.message)
        if self.dry_run:
            was_dry = H.DRY_RUN
            H.DRY_RUN = True
            try:
                result = api.collect_tasks()
            finally:
                H.DRY_RUN = was_dry
        else:
            try:
                result = api.collect_tasks()
            except H.ApiError as exc:
                return "❌ فشل التجميع: %s" % esc(exc.message)

        after = before
        if not self.dry_run:
            for _ in range(4):
                time.sleep(2)
                try:
                    after = api.get_balance()
                except H.ApiError:
                    break
                if after != before:
                    break

        lines = ["<b>⚡ نتيجة التجميع — %s</b>" % esc(account_label(phone)), ""]
        lines.append("المهام: %d | نجحت: <b>%d</b> | فشلت: %d | مكتملة مسبقاً: %d"
                     % (result["total"], result["success"], result["failed"], result["skipped"]))
        lines.append("نقاط تقديرية: <b>%d</b>" % result["earned"])
        if not self.dry_run:
            lines.append("الرصيد: %d ← <b>%d</b> (فرق %d)" % (before, after, after - before))
        if result.get("stopped"):
            lines.append("⚠️ %s" % esc(result["stopped"]))
        for note in result["notes"][:5]:
            lines.append("• %s" % esc(note))

        if self.dry_run:
            lines.append("")
            lines.append("<i>وضع التجربة: مفيش حاجة اتنفذت ومفيش حاجة اتسجلت.</i>")
            return "\n".join(lines)

        if result["success"] > 0:
            H.record_daily(phone, {
                "collected_at": datetime.now().isoformat(timespec="seconds"),
                "earned": result["earned"],
                "success": result["success"],
                "failed": result["failed"],
                "balance_before": before,
                "balance_after": after,
                "mode": "بوت",
            })
        self.state.setdefault("last_runs", {})[str(phone)] = now_text()
        save_state(self.state)
        log("تجميع %s: نجح %d فشل %d" % (H.mask_phone(phone), result["success"], result["failed"]))
        return "\n".join(lines)

    # ---------- السحب ----------

    def do_redeem_list(self, chat_id):
        phone = self.account_for_chat(chat_id)
        if not phone:
            self.reply(chat_id, "مفيش حساب مضاف. اضغط ➕ إضافة حساب.")
            return
        api = make_api(phone)
        if not api.has_auth():
            self.reply(chat_id, "الحساب محتاج تسجيل دخول من جديد. اكتب /login")
            return
        self.reply(chat_id, "⏳ بجيب الرصيد والباقات...")

        def worker():
            with self.account_lock(phone):
                text, keyboard = self._redeem_choices(api, phone, chat_id)
            self.reply(chat_id, text, keyboard)

        threading.Thread(target=worker, daemon=True).start()

    def _redeem_choices(self, api, phone, chat_id):
        try:
            balance = api.get_balance()
        except H.ApiError as exc:
            return "❌ مش هكمل: %s" % esc(exc.message), self.main_keyboard()
        try:
            used, _undated = api.monthly_units_used()
        except H.ApiError as exc:
            return ("❌ مش قادر أتأكد من الحد الشهري (%s)، فمش هسمح بسحب على العمياني."
                    % esc(exc.message)), self.main_keyboard()
        limit = H.to_int(self.config.get("monthly_limit"), 2000)
        remaining = max(0, limit - used)
        if remaining <= 0:
            return "⚠️ وصلت للحد الشهري (%d وحدة). مفيش سحب زيادة." % limit, self.main_keyboard()
        try:
            packages = api.get_packages()
        except H.ApiError as exc:
            return "❌ %s" % esc(exc.message), self.main_keyboard()

        affordable = [p for p in packages if p["cost"] <= balance and p["units"] <= remaining]
        if not affordable:
            lines = ["⚠️ مفيش باقة مناسبة دلوقتي.",
                     "الرصيد: %d | المتبقي من الشهر: %d وحدة" % (balance, remaining)]
            cheapest = min(packages, key=lambda p: p["cost"])
            lines.append("أرخص باقة: %s | %d وحدة | %d نقطة"
                         % (esc(cheapest["name"]), cheapest["units"], cheapest["cost"]))
            return "\n".join(lines), self.main_keyboard()

        affordable.sort(key=lambda p: (p["units"], -p["cost"]), reverse=True)
        nonce = uuid.uuid4().hex[:10]
        self.nonces[nonce] = {
            "phone": phone, "packages": affordable, "balance": balance,
            "remaining": remaining, "created": time.time(), "chat": chat_id,
        }
        rows = []
        for index, package in enumerate(affordable):
            rows.append([("%d وحدة — %d نقطة" % (package["units"], package["cost"]),
                          "p:%s:%d" % (nonce, index))])
        rows.append([("❌ إلغاء", "x")])
        text = ("<b>🎁 اختار الباقة</b>\n\nالرصيد: <b>%d</b> نقطة | المتبقي من الشهر: %d وحدة\n"
                "مفيش أي خصم قبل ما تأكد في الخطوة اللي بعدها." % (balance, remaining))
        return text, rows

    def do_pick_package(self, chat_id, nonce, index):
        snapshot = self.nonces.get(nonce)
        if not snapshot or snapshot["chat"] != chat_id:
            self.reply(chat_id, "الاختيار ده انتهت صلاحيته. ابدأ من 🎁 سحب باقة من جديد.",
                       self.main_keyboard())
            return
        try:
            package = snapshot["packages"][int(index)]
        except (ValueError, IndexError):
            self.reply(chat_id, "اختيار غير صحيح.", self.main_keyboard())
            return
        self.nonces[nonce]["picked"] = int(index)
        self.nonces[nonce]["picked_at"] = time.time()
        text = ("<b>تأكيد السحب</b>\n\n"
                "الباقة: %s\n"
                "الوحدات: <b>%d</b>\n"
                "التكلفة: <b>%d</b> نقطة\n"
                "رصيدك: %d نقطة\n"
                "بعد السحب: <b>%d</b> نقطة\n\n"
                "لو مش متأكد، اضغط إلغاء. مفيش حاجة هتتنفذ غير لما تضغط تأكيد."
                % (esc(package["name"]), package["units"], package["cost"],
                   snapshot["balance"], snapshot["balance"] - package["cost"]))
        rows = [[("✅ تأكيد السحب", "c:%s" % nonce), ("❌ إلغاء", "x")]]
        self.reply(chat_id, text, rows)

    def do_confirm_redeem(self, chat_id, nonce):
        snapshot = self.nonces.get(nonce)
        if not snapshot or snapshot["chat"] != chat_id:
            self.reply(chat_id, "التأكيد انتهت صلاحيته. ابدأ من جديد.", self.main_keyboard())
            return
        if time.time() - snapshot.get("picked_at", 0) > CALLBACK_TTL:
            self.nonces.pop(nonce, None)
            self.reply(chat_id, "التأكيد قديم (أكتر من ٣ دقايق). ابدأ من جديد للأمان.",
                       self.main_keyboard())
            return
        picked = snapshot.get("picked")
        package = snapshot["packages"][picked]
        self.nonces.pop(nonce, None)
        phone = snapshot["phone"]
        api = make_api(phone)
        self.reply(chat_id, "⏳ بتأكد من الرصيد والباقة وبعدين بنفذ...")

        def worker():
            with self.account_lock(phone):
                text = self._redeem_now(api, phone, package, snapshot["balance"],
                                        snapshot["remaining"])
            self.reply(chat_id, text, self.main_keyboard())

        threading.Thread(target=worker, daemon=True).start()

    def _redeem_now(self, api, phone, package, old_balance, remaining):
        try:
            fresh_balance = api.get_balance()
            fresh_packages = api.get_packages()
        except H.ApiError as exc:
            return "❌ مش هسحب: %s" % esc(exc.message)
        match = [p for p in fresh_packages if p["id"] == package["id"]]
        if not match:
            return "❌ الباقة دي مش ظاهرة في قائمة الخادم دلوقتي. العملية اتلغت."
        fresh = match[0]
        if fresh_balance < fresh["cost"]:
            return ("❌ رصيدك (%d) بقى أقل من تكلفة الباقة (%d). العملية اتلغت."
                    % (fresh_balance, fresh["cost"]))
        if fresh["units"] > remaining:
            return "❌ الباقة تتجاوز المتبقي من الحد الشهري (%d وحدة). العملية اتلغت." % remaining
        if self.dry_run:
            return ("<i>وضع التجربة: كان هيسحب %d وحدة مقابل %d نقطة. مفيش حاجة اتنفذت.</i>"
                    % (fresh["units"], fresh["cost"]))

        result = api.redeem(fresh)
        lines = []
        if result["ok"]:
            lines.append("✅ %s" % esc(result["message"]))
        elif result.get("uncertain"):
            lines.append("⚠️ %s" % esc(result["message"]))
            lines.append("مش متأكد إن العملية وصلت للخادم. افتح تطبيق Twist واتأكد "
                         "من الرصيد والسجل قبل أي محاولة تانية.")
        else:
            lines.append("❌ %s" % esc(result["message"]))
        try:
            new_balance = api.get_balance()
            lines.append("الرصيد الحالي: <b>%d</b> نقطة" % new_balance)
            if result["ok"] and new_balance > fresh_balance:
                lines.append("⚠️ الرصيد زاد مش قل. راجع سجل العمليات في التطبيق.")
            if not result["ok"] and new_balance < fresh_balance:
                lines.append("⚠️ الرصيد قل رغم إن الرد كان فشل. راجع التطبيق قبل أي محاولة تانية.")
        except H.ApiError:
            pass
        self.state.setdefault("last_runs", {})[str(phone)] = now_text()
        save_state(self.state)
        log("سحب %s: %s" % (H.mask_phone(phone), "نجح" if result["ok"] else "فشل/غير مؤكد"))
        return "\n".join(lines)


    # ---------- تقارير ولوج وإعدادات ----------

    def do_report(self, chat_id):
        phone = self.account_for_chat(chat_id)
        if not phone:
            self.reply(chat_id, "مفيش حساب مضاف.")
            return
        api = make_api(phone)
        if not api.has_auth():
            self.reply(chat_id, "الحساب محتاج تسجيل دخول من جديد. اكتب /login")
            return
        self.reply(chat_id, "⏳ بجهز التقرير...")

        def worker():
            with self.account_lock(phone):
                lines = H.report_lines(api, {"monthly_limit": self.config.get("monthly_limit")})
            lines.insert(0, "الحساب: %s" % account_label(phone))
            self.reply(chat_id, self.trim("<pre>%s</pre>" % esc("\n".join(lines))),
                       self.main_keyboard())

        threading.Thread(target=worker, daemon=True).start()

    def do_logs(self, chat_id):
        count = H.to_int(self.config.get("log_lines"), 30)
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()[-count:]
        except OSError:
            self.reply(chat_id, "مفيش لوج لسه.", self.main_keyboard())
            return
        body = "".join(lines).strip() or "اللوج فاضي."
        self.reply(chat_id, "<b>📜 آخر %d سطر</b>\n<pre>%s</pre>" % (count, esc(body)),
                   self.main_keyboard())

    def settings_text(self):
        auto = "شغال" if self.config.get("auto_enabled") else "موقوف"
        lines = [
            "<b>⚙️ الإعدادات</b>",
            "",
            "التشغيل اليومي: <b>%s</b>" % auto,
            "ميعاد التشغيل الافتراضي: <b>%s</b>" % esc(self.config.get("daily_run_time")),
            "وضع التجربة: <b>%s</b>" % ("مفعل" if self.dry_run else "مقفول"),
            "الحد الشهري: <b>%s</b> وحدة" % esc(self.config.get("monthly_limit")),
            "عدد الأسطر في اللوج: %s" % esc(self.config.get("log_lines")),
            "",
            "<i>كل حساب ليه ميعاد ومفتاح تشغيل خاص بيه من شاشة الحسابات.</i>",
        ]
        return "\n".join(lines)

    def settings_keyboard(self):
        auto_label = "⏸ إيقاف التشغيل اليومي" if self.config.get("auto_enabled") else "▶️ تشغيل اليومي"
        dry_label = "🧪 إقفال وضع التجربة" if self.dry_run else "🧪 تفعيل وضع التجربة"
        return [
            [(auto_label, "s:auto")],
            [(dry_label, "s:dry")],
            [("🕒 تغيير ميعاد التشغيل", "s:time"), ("🔢 تغيير الحد الشهري", "s:limit")],
            [("⬅️ رجوع", "m:home")],
        ]

    def accounts_text(self, chat_id):
        data, phones = account_list()
        lines = ["<b>👤 الحسابات (%d)</b>" % len(phones), ""]
        if not phones:
            lines.append("مفيش حسابات. اضغط ➕ إضافة حساب.")
        else:
            current = self.account_for_chat(chat_id)
            for phone in phones:
                entry = data["accounts"].get(phone) or {}
                enabled = H.to_bool(entry.get("enabled", True), True)
                run_at = H.valid_time(entry.get("daily_time")) or self.config.get("daily_run_time")
                days = H.phone_days(phone)
                today = datetime.now().strftime("%Y-%m-%d")
                state = "جمع النهارده ✅" if today in days else "لسه ⏳"
                mark = "👉 " if phone == current else "• "
                lines.append("%s<b>%s</b> (%s)" % (mark, esc(account_label(phone)),
                                                   esc(H.mask_phone(phone))))
                lines.append("   %s | %s | ميعاد: %s"
                             % ("مفعل" if enabled else "موقوف", state, esc(run_at)))
        lines.append("")
        lines.append("اضغط على الحساب عشان تخليه الحالي، أو ➕ تضيف حساب جديد.")
        return "\n".join(lines)

    def account_detail_keyboard(self, phone):
        return [
            [("⚡ جمع الآن", "r:" + str(phone))],
            [("🕒 ميعاد الحساب", "t:" + str(phone)),
             ("⏸ إيقاف/تشغيل", "e:" + str(phone))],
            [("✏️ تغيير الاسم", "n:" + str(phone)),
             ("🗑 مسح الحساب", "dc:" + str(phone))],
            [("⬅️ رجوع", "m:acc")],
        ]

    def trim(self, text, limit=3900):
        if len(text) <= limit:
            return text
        return text[:limit] + "\n…(مقطوع)"

    # ---------- الجلسات ----------

    def do_check_sessions(self, chat_id):
        _data, phones = account_list()
        if not phones:
            self.reply(chat_id, "مفيش حسابات.", self.main_keyboard())
            return
        self.reply(chat_id, "⏳ بختبر جلسات %d حساب..." % len(phones))

        def worker():
            lines = ["<b>🔐 اختبار الجلسات</b>", ""]
            for phone in phones:
                api = make_api(phone)
                if not api.has_auth():
                    lines.append("❌ %s: مفيش جلسة محفوظة" % esc(account_label(phone)))
                    continue
                with self.account_lock(phone):
                    state = api.check_session()
                if state is True:
                    lines.append("✅ %s: الجلسة شغالة" % esc(account_label(phone)))
                elif state is False:
                    lines.append("❌ %s: الجلسة انتهت، محتاج /login"
                                 % esc(account_label(phone)))
                else:
                    lines.append("⚠️ %s: مش قادر أتأكد (مشكلة اتصال غالباً)"
                                 % esc(account_label(phone)))
            self.reply(chat_id, "\n".join(lines), self.main_keyboard())

        threading.Thread(target=worker, daemon=True).start()

    def account_lock(self, phone):
        with self._lock_guard:
            key = str(phone)
            if key not in self._account_locks:
                self._account_locks[key] = threading.Lock()
            return self._account_locks[key]

    # ---------- تسجيل حساب جديد ----------

    def start_login(self, chat_id):
        self.pending[str(chat_id)] = {"step": "phone", "created": time.time()}
        self.reply(chat_id,
                   "ابعت رقم الموبايل اللي على حساب Twist (مثال 01012345678).\n"
                   "اكتب /cancel عشان تلغي.")

    def start_label(self, chat_id):
        phone = self.account_for_chat(chat_id)
        if not phone:
            self.reply(chat_id, "مفيش حساب.")
            return
        self.pending[str(chat_id)] = {"step": "label", "phone": phone, "created": time.time()}
        self.reply(chat_id, "ابعت الاسم اللي تحبه للحساب (مثال: رقمي / رقم أحمد).")

    def start_time(self, chat_id, phone=None):
        phone = phone or self.account_for_chat(chat_id)
        self.pending[str(chat_id)] = {"step": "time", "phone": phone, "created": time.time()}
        self.reply(chat_id, "ابعت ميعاد التجميع اليومي بصيغة 09:00 (أو 21:30).")

    def start_limit(self, chat_id):
        self.pending[str(chat_id)] = {"step": "limit", "created": time.time()}
        self.reply(chat_id, "ابعت الحد الشهري الجديد بالوحدات (مثال 2000).")

    def handle_pending(self, chat_id, text):
        entry = self.pending.get(str(chat_id))
        if not entry:
            return False
        if time.time() - entry.get("created", 0) > 900:
            self.pending.pop(str(chat_id), None)
            self.reply(chat_id, "الخطوة دي انتهت صلاحيتها. ابدأ من جديد.", self.main_keyboard())
            return True
        if text.strip() == "/cancel":
            self.pending.pop(str(chat_id), None)
            self.reply(chat_id, "اتلغى. رجعنا للقائمة.", self.main_keyboard())
            return True

        step = entry.get("step")

        if step == "phone":
            phone, error = H.normalize_phone(text)
            if error:
                self.reply(chat_id, "الرقم مش صح: %s\nابعت الرقم تاني." % esc(error))
                return True
            api = H.TwistMusicAPI()
            try:
                api.send_otp(phone)
            except H.ApiError as exc:
                self.reply(chat_id, "❌ %s\nابعت الرقم تاني أو /cancel." % esc(exc.message))
                return True
            self.pending[str(chat_id)] = {
                "step": "code", "api": api, "phone": phone, "created": time.time(),
            }
            self.reply(chat_id,
                       "تم إرسال رمز التحقق على <b>%s</b>.\nابعت الرمز هنا.\n"
                       "<i>الرمز بيتستخدم مرة واحدة ومش بيتحفظ في أي مكان.</i>"
                       % esc(H.mask_phone(phone)))
            return True

        if step == "code":
            code = "".join(ch for ch in text if ch.isdigit())
            if not (4 <= len(code) <= 8):
                self.reply(chat_id, "الرمز لازم يكون من ٤ لـ ٨ أرقام. ابعته تاني.")
                return True
            api = entry["api"]
            phone = entry["phone"]
            try:
                api.verify_otp(code)
            except H.ApiError as exc:
                self.reply(chat_id, "❌ %s\nابعت الرمز تاني أو /cancel." % esc(exc.message))
                return True
            self.pending.pop(str(chat_id), None)
            if save_account_session(phone, api):
                self.select_account(phone, chat_id)
                data, _phones = account_list()
                log("حساب جديد: %s (الإجمالي %d)" % (H.mask_phone(phone), len(data["accounts"])))
                self.reply(chat_id,
                           "✅ اتضاف الحساب <b>%s</b>.\nعدد الحسابات دلوقتي: <b>%d</b>\n\n"
                           "تقدر تضيف أي عدد تحبه، كل حساب ليه جلسته وميعاده لوحده."
                           % (esc(H.mask_phone(phone)), len(data["accounts"])),
                           self.main_keyboard())
            else:
                self.reply(chat_id, "⚠️ تم الدخول بس مش قادر أحفظ الجلسة على السيرفر.")
            return True

        if step == "label":
            phone = entry.get("phone")
            label = text.strip()[:40]
            data, _phones = account_list()
            if phone in data["accounts"] and label:
                data["accounts"][phone]["label"] = label
                save_accounts(data)
                self.pending.pop(str(chat_id), None)
                self.reply(chat_id, "✅ اتغير الاسم لـ <b>%s</b>." % esc(label),
                           self.main_keyboard())
            else:
                self.reply(chat_id, "الاسم مش مناسب. ابعته تاني.")
            return True

        if step == "time":
            parsed = H.valid_time(text)
            if not parsed:
                self.reply(chat_id, "الميعاد مش مفهوم. اكتبه زي 09:00 أو 21:30.")
                return True
            phone = entry.get("phone")
            data, _phones = account_list()
            if phone:
                data["accounts"].setdefault(str(phone), {})["daily_time"] = parsed
                save_accounts(data)
                self.pending.pop(str(chat_id), None)
                self.reply(chat_id, "✅ ميعاد الحساب بقى <b>%s</b>." % esc(parsed),
                           self.main_keyboard())
            else:
                self.config["daily_run_time"] = parsed
                save_config(self.config)
                self.pending.pop(str(chat_id), None)
                self.reply(chat_id, "✅ الميعاد الافتراضي بقى <b>%s</b>." % esc(parsed),
                           self.main_keyboard())
            return True

        if step == "limit":
            value = H.to_int(text, 0)
            if value <= 0:
                self.reply(chat_id, "الرقم مش صح. ابعته تاني.")
                return True
            self.config["monthly_limit"] = value
            save_config(self.config)
            self.pending.pop(str(chat_id), None)
            self.reply(chat_id, "✅ الحد الشهري بقى <b>%d</b> وحدة." % value,
                       self.main_keyboard())
            return True
        return False

    # ---------- تشغيل كل الحسابات ----------

    def do_run_all(self, chat_id):
        data, phones = account_list()
        active = [p for p in phones
                  if H.to_bool((data["accounts"].get(p) or {}).get("enabled", True), True)]
        if not active:
            self.reply(chat_id, "مفيش حسابات مفعلة.", self.main_keyboard())
            return
        self.reply(chat_id, "🚀 بجمع مهام %d حساب واحد ورا التاني..." % len(active))

        def worker():
            report = self._run_accounts(active, mode="يدوي")
            self.reply(chat_id, self.trim(report), self.main_keyboard())

        threading.Thread(target=worker, daemon=True).start()

    def _run_accounts(self, phones, mode="يدوي"):
        """بيلف على الحسابات بالترتيب، وكل حساب مقفول لوحده.

        مفيش تشغيل متوازي على نفس الحساب، ومفيش حساب بيوقف اللي بعده:
        أي خطأ في حساب بيتكتب في سطره وبيكمّل.
        """
        lines = ["<b>🚀 نتيجة التشغيل (%s)</b>" % esc(mode), ""]
        ok_count = fail_count = skip_count = 0
        for phone in phones:
            label = account_label(phone)
            if H.already_collected_today(phone) and mode != "اختبار":
                skip_count += 1
                lines.append("⏳ %s: جمع مسبقاً النهارده" % esc(label))
                continue
            api = make_api(phone)
            if not api.has_auth():
                fail_count += 1
                lines.append("❌ %s: محتاج تسجيل دخول (/login)" % esc(label))
                continue
            try:
                with self.account_lock(phone):
                    summary = self._collect_now(api, phone)
            except Exception as exc:
                fail_count += 1
                lines.append("❌ %s: %s" % (esc(label), esc(H.short_error(exc))))
                log("خطأ في حساب %s: %s" % (H.mask_phone(phone), H.short_error(exc)))
                continue
            if summary.startswith("❌"):
                fail_count += 1
            else:
                ok_count += 1
            detail = []
            for row in summary.splitlines():
                row = row.strip()
                if not row:
                    continue
                if row.startswith("<b>⚡ نتيجة التجميع"):
                    continue
                detail.append(row)
            lines.append("• <b>%s</b>" % esc(label))
            for row in detail[:4]:
                lines.append("   %s" % row)
        lines.append("")
        lines.append("نجح: %d | فشل: %d | متخطى: %d" % (ok_count, fail_count, skip_count))
        return "\n".join(lines)

    # ---------- المُجدول ----------

    def due_accounts(self):
        """الحسابات اللي ميعادها جه ولسه ما جمعتش النهارده.

        الكرون ممكن يتأخر دقايق، فبنقبل أي وقت بعد الميعاد طول ما الحساب
        ما اشتغلش النهارده (auto_done محفوظ في التخزين عشان يفضل بين الدورات).
        """
        data, phones = account_list()
        if not data:
            return []
        now = datetime.now()
        now_hm = now.strftime("%H:%M")
        today = now.strftime("%Y-%m-%d")
        last_minute = self.state.setdefault("last_auto_minute", {})
        auto_done = self.state.setdefault("auto_done", {})
        due = []
        for phone in phones:
            entry = data["accounts"].get(phone) or {}
            if not H.to_bool(entry.get("enabled", True), True):
                continue
            if not H.to_bool(entry.get("auto", True), True):
                continue
            run_at = H.valid_time(entry.get("daily_time")) or H.valid_time(
                self.config.get("daily_run_time")) or "09:00"
            if now_hm < run_at:
                continue
            if last_minute.get(phone) == now_hm:
                continue
            if auto_done.get(phone) == today:
                continue
            if H.already_collected_today(phone):
                continue
            due.append(phone)
        return due

    def tick_scheduler(self):
        """دورة جدولة واحدة. بتتنادى من التشغيل المستمر ومن الكرون (--once)."""
        if not self.config.get("auto_enabled"):
            return []
        due = self.due_accounts()
        if not due:
            return []
        now = datetime.now()
        now_hm = now.strftime("%H:%M")
        today = now.strftime("%Y-%m-%d")
        auto_done = self.state.setdefault("auto_done", {})
        last_minute = self.state.setdefault("last_auto_minute", {})
        for phone in due:
            last_minute[phone] = now_hm
            auto_done[phone] = today
        save_state(self.state)
        log("تشغيل مجدول لـ %d حساب" % len(due))
        report = self._run_accounts(due, mode="مجدول")
        persist_daily_log()
        self.notify_owners(report, self.main_keyboard())
        return due

    def scheduler_loop(self):
        log("المُجدول بدأ.")
        while self.running:
            try:
                self.tick_scheduler()
            except Exception:
                log("خطأ في المُجدول: %s" % traceback.format_exc().splitlines()[-1])
            time.sleep(30)

    # ---------- استقبال التحديثات ----------

    def handle_message(self, message):
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        user_id = (message.get("from") or {}).get("id")
        text = (message.get("text") or "").strip()
        if chat_id is None:
            return
        if not self.owners:
            first = (str(text).split() or [""])[0].split("@")[0].lower()
            if first in ("/start", "/menu", "/help"):
                self.bind_owner(user_id)
        if not self.is_owner(user_id, chat_id):
            log("رفض رسالة من %s (%s)" % (user_id, chat_id))
            self.reply(chat_id,
                       "البوت ده مربوط بحساب صاحبه بس.\n"
                       "لو انت صاحبه: ضيف رقم الـ id بتاعك <code>%s</code> في "
                       "owner_ids جوه twist_bot_config.json." % esc(user_id))
            return

        if self.handle_pending(chat_id, text):
            return

        if not text:
            self.reply(chat_id, "مش قادر أقرا الرسالة دي. استخدم القائمة.",
                       self.main_keyboard())
            return

        command = text.split()[0].lower()
        if command.startswith("/"):
            command = command.split("@")[0]

        if command in ("/start", "/menu", "/help"):
            self.send_home(chat_id)
        elif command == "/login":
            self.start_login(chat_id)
        elif command == "/status":
            self.reply(chat_id, self.status_text(chat_id), self.main_keyboard())
        elif command == "/balance":
            self.reply(chat_id, self.balance_text(chat_id), self.main_keyboard())
        elif command == "/collect":
            self.do_collect(chat_id)
        elif command in ("/collectall", "/runall"):
            self.do_run_all(chat_id)
        elif command == "/redeem":
            self.do_redeem_list(chat_id)
        elif command == "/report":
            self.do_report(chat_id)
        elif command == "/logs":
            self.do_logs(chat_id)
        elif command == "/accounts":
            self.reply(chat_id, self.accounts_text(chat_id), self.accounts_keyboard(chat_id))
        elif command == "/settings":
            self.reply(chat_id, self.settings_text(), self.settings_keyboard())
        elif command == "/check":
            self.do_check_sessions(chat_id)
        elif command == "/stop":
            self.config["auto_enabled"] = False
            save_config(self.config)
            self.reply(chat_id, "⏸ اتوقف التشغيل اليومي. البوت نفسه شغال.",
                       self.main_keyboard())
        elif command == "/resume":
            self.config["auto_enabled"] = True
            save_config(self.config)
            self.reply(chat_id, "▶️ اشتغل التشغيل اليومي تاني.", self.main_keyboard())
        elif command == "/dry":
            self.config["dry_run"] = not self.dry_run
            save_config(self.config)
            self.reply(chat_id, "🧪 وضع التجربة: <b>%s</b>"
                       % ("مفعل" if self.dry_run else "مقفول"), self.main_keyboard())
        elif command == "/label":
            self.start_label(chat_id)
        elif command == "/cancel":
            self.reply(chat_id, "مفيش خطوة شغالة.", self.main_keyboard())
        else:
            self.reply(chat_id, "الأمر ده مش معروف. استخدم القائمة:", self.main_keyboard())

    def handle_callback(self, callback):
        callback_id = callback.get("id")
        chat_id = ((callback.get("message") or {}).get("chat") or {}).get("id")
        user_id = (callback.get("from") or {}).get("id")
        message_id = (callback.get("message") or {}).get("message_id")
        data = callback.get("data") or ""
        if chat_id is None:
            return
        if not self.is_owner(user_id, chat_id):
            self.tg.answer_callback(callback_id, "غير مسموح")
            return
        self.tg.answer_callback(callback_id)

        parts = data.split(":")
        action = parts[0] if parts else ""
        arg = parts[1] if len(parts) > 1 else ""
        arg2 = parts[2] if len(parts) > 2 else ""

        if action == "m":
            if arg == "home":
                self.send_home(chat_id)
            elif arg == "st":
                self.reply(chat_id, self.status_text(chat_id), self.main_keyboard())
            elif arg == "bal":
                self.reply(chat_id, self.balance_text(chat_id), self.main_keyboard())
            elif arg == "col":
                self.do_collect(chat_id)
            elif arg == "runall":
                self.do_run_all(chat_id)
            elif arg == "red":
                self.do_redeem_list(chat_id)
            elif arg == "rep":
                self.do_report(chat_id)
            elif arg == "log":
                self.do_logs(chat_id)
            elif arg == "acc":
                self.reply(chat_id, self.accounts_text(chat_id), self.accounts_keyboard(chat_id))
            elif arg == "set":
                self.reply(chat_id, self.settings_text(), self.settings_keyboard())
            elif arg == "login":
                self.start_login(chat_id)
            elif arg == "check":
                self.do_check_sessions(chat_id)
        elif action == "a":
            if arg in account_list()[0]["accounts"]:
                self.select_account(arg, chat_id)
                self.reply(chat_id, "✅ الحساب الحالي: <b>%s</b>" % esc(account_label(arg)),
                           self.account_detail_keyboard(arg))
            else:
                self.reply(chat_id, "الحساب ده مش موجود.", self.main_keyboard())
        elif action == "r":
            self.do_collect(chat_id, phone=arg)
        elif action == "t":
            self.start_time(chat_id, phone=arg)
        elif action == "n":
            self.pending[str(chat_id)] = {"step": "label", "phone": arg, "created": time.time()}
            self.reply(chat_id, "ابعت الاسم الجديد للحساب.")
        elif action == "e":
            data_acc, _phones = account_list()
            entry = data_acc["accounts"].get(arg)
            if entry is not None:
                entry["enabled"] = not H.to_bool(entry.get("enabled", True), True)
                save_accounts(data_acc)
                self.reply(chat_id, "%s الحساب <b>%s</b>"
                           % ("▶️ اتفعل" if entry["enabled"] else "⏸ اتوقف",
                              esc(account_label(arg))), self.account_detail_keyboard(arg))
        elif action == "dc":
            if remove_account(arg):
                self.reply(chat_id, "🗑 اتمسح الحساب <b>%s</b> من البوت."
                           % esc(H.mask_phone(arg)), self.main_keyboard())
            else:
                self.reply(chat_id, "الحساب مش موجود.", self.main_keyboard())
        elif action == "p":
            self.do_pick_package(chat_id, arg, arg2)
        elif action == "c":
            self.do_confirm_redeem(chat_id, arg)
        elif action == "s":
            if arg == "auto":
                self.config["auto_enabled"] = not self.config.get("auto_enabled")
                save_config(self.config)
            elif arg == "dry":
                self.config["dry_run"] = not self.dry_run
                save_config(self.config)
            elif arg == "time":
                self.start_time(chat_id, phone=None)
                return
            elif arg == "limit":
                self.start_limit(chat_id)
                return
            self.reply(chat_id, self.settings_text(), self.settings_keyboard())
        elif action == "x":
            self.reply(chat_id, "اتلغى. مفيش أي حاجة اتنفذت.", self.main_keyboard())

    def _pop_upstash_fallback(self):
        """لسه بيسحب أي رسالة عالقة في طابور Upstash القديم (وقت التحويل بس)."""
        url = STORAGE.get("fb_url") or ""
        token = STORAGE.get("fb_token") or ""
        if not url or not token or H.requests is None:
            return []
        try:
            response = H.requests.post(url, json=["LPOP", INBOX_KEY], timeout=(5, 10),
                                       headers={"Authorization": "Bearer " + token})
            raw = (response.json() or {}).get("result")
        except Exception:
            return []
        if not raw:
            return []
        try:
            return [json.loads(raw)]
        except ValueError:
            return []

    def _pop_updates(self, limit):
        """يسحب دفعة تحديثات من الطابور ويمسحها."""
        if STORAGE["mode"] == "supabase":
            rows = _sb_request("GET", "twistbot_inbox",
                               params={"select": "id,payload", "order": "id.asc",
                                       "limit": str(limit)}) or []
            if not rows:
                return self._pop_upstash_fallback()
            ids = [str(row.get("id")) for row in rows]
            _sb_request("DELETE", "twistbot_inbox",
                        params={"id": "in.(%s)" % ",".join(ids)})
            return [row.get("payload") for row in rows]
        if False:
            rows = []
            ids = [str(row.get("id")) for row in rows]
            _sb_request("DELETE", "twistbot_inbox",
                        params={"id": "in.(%s)" % ",".join(ids)})
            return [row.get("payload") for row in rows]
        raw = _upstash("LPOP", INBOX_KEY)
        if not raw:
            return []
        try:
            return [json.loads(raw)]
        except ValueError:
            return []

    def drain_queue(self, limit=20):
        """بينفذ التحديثات اللي الويب هوك حطها في الطابور (بدل polling)."""
        if STORAGE["mode"] not in ("upstash", "supabase"):
            log("الطابور محتاج تخزين بعيد (supabase أو upstash)")
            return 0
        processed = 0
        for _index in range(limit):
            try:
                batch = self._pop_updates(1)
            except Exception as exc:
                log("فشل قراءة الطابور: %s" % exc)
                break
            if not batch:
                break
            update = batch[0]
            if not isinstance(update, dict):
                continue
            try:
                self.handle_update(update)
            except Exception:
                log("خطأ في معالجة تحديث: %s" % traceback.format_exc().splitlines()[-1])
            processed += 1
        log("من الطابور: %d تحديث" % processed)
        return processed

    def tick_only(self):
        """دورة جدولة بس، من غير ما يلمس تيليجرام."""
        try:
            return self.tick_scheduler()
        finally:
            persist_daily_log()

    def handle_update(self, update):
        if "message" in update:
            self.handle_message(update["message"])
        elif "callback_query" in update:
            self.handle_callback(update["callback_query"])

    # ---------- الحلقة الرئيسية ----------

    def drain_once(self):
        """يقرا الرسايل المعلقة وينفذها ويقفل. للكرون."""
        try:
            self.tick_scheduler()
        except Exception:
            log("خطأ في دورة الجدولة: %s" % traceback.format_exc().splitlines()[-1])
        try:
            return self._drain_updates()
        finally:
            persist_daily_log()

    def _drain_updates(self):
        processed = 0
        offset = (self.state.get("update_offset") or 0) or None
        while True:
            try:
                updates = self.tg.get_updates(offset=offset, timeout=0, limit=50)
            except TelegramError as exc:
                log("فشل قراءة التحديثات: %s" % exc.message)
                break
            if not updates:
                break
            for update in updates:
                offset = int(update.get("update_id", 0)) + 1
                try:
                    self.handle_update(update)
                except Exception:
                    log("خطأ في معالجة تحديث: %s" % traceback.format_exc().splitlines()[-1])
                processed += 1
            self.state["update_offset"] = offset
            save_state(self.state)
        log("دورة واحدة: %d تحديث" % processed)
        return processed

    def run_forever(self):
        log("البوت بدأ. عدد المالكين: %d" % len(self.owners))
        threading.Thread(target=self.scheduler_loop, daemon=True).start()
        offset = (self.state.get("update_offset") or 0) or None
        backoff = 1
        while self.running:
            try:
                updates = self.tg.get_updates(offset=offset,
                                              timeout=H.to_int(self.config.get("poll_timeout"), 25))
            except TelegramError as exc:
                if exc.retry_after:
                    time.sleep(min(60, exc.retry_after))
                    continue
                log("مشكلة في القراءة: %s (هدي %d ثانية)" % (exc.message, backoff))
                time.sleep(backoff)
                backoff = min(60, backoff * 2)
                continue
            backoff = 1
            for update in updates:
                offset = int(update.get("update_id", 0)) + 1
                try:
                    self.handle_update(update)
                except Exception:
                    log("خطأ في معالجة تحديث: %s" % traceback.format_exc().splitlines()[-1])
            if updates:
                self.state["update_offset"] = offset
                save_state(self.state)


def save_config(config):
    clean = {}
    for key in DEFAULT_CONFIG:
        clean[key] = config.get(key, DEFAULT_CONFIG[key])
    if STORAGE["mode"] in ("upstash", "supabase"):
        clean["token"] = ""
        clean["upstash_token"] = ""
        clean["upstash_url"] = ""
        return store_save("twist_bot_config", clean)
    return write_json(CONFIG_FILE, clean)


# ============================================================
# 5) نقطة التشغيل
# ============================================================

def build_parser():
    parser = argparse.ArgumentParser(
        prog="twist_bot",
        description="بوت تيليجرام لـ Twist Music Helper - تطوير %s" % H.DEVELOPER_NAME
    )
    parser.add_argument("--once", action="store_true",
                        help="يقرا الرسايل المعلقة وينفذها ويقفل (مناسب للكرون)")
    parser.add_argument("--queue", action="store_true",
                        help="بينفذ تحديثات الويب هوك من الطابور ويقفل")
    parser.add_argument("--tick", action="store_true",
                        help="دورة جدولة بس (جمع الحسابات اللي ميعادها)")
    parser.add_argument("--check", action="store_true", help="يتأكد من التوكن ويقفل")
    parser.add_argument("--version", action="store_true", help="رقم الإصدار")
    return parser


def _queue_mode(bot, args):
    """التنفيذ اللي جاي من الويب هوك: جدولة سريعة + تفريغ الطابور."""
    if args.tick:
        due = bot.tick_only()
        log("دورة جدولة: %d حساب" % len(due or []))
        return 0
    try:
        bot.tick_scheduler()
    except Exception:
        log("خطأ في دورة الجدولة: %s" % traceback.format_exc().splitlines()[-1])
    try:
        bot.drain_queue()
    finally:
        persist_daily_log()
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.version:
        print("Twist Bot 1.0 | التطوير: %s" % H.DEVELOPER_NAME)
        return 0

    H.setup_console()
    config = load_config()
    setup_storage(config)
    if STORAGE["mode"] in ("upstash", "supabase"):
        remote = store_load("twist_bot_config", {})
        if isinstance(remote, dict) and remote:
            for key in DEFAULT_CONFIG:
                if key in remote:
                    config[key] = remote[key]
        env_token = (os.environ.get(TOKEN_ENV) or "").strip()
        if env_token:
            config["token"] = env_token
        owners = list(config.get("owner_ids") or [])
        for item in (os.environ.get("TWIST_BOT_OWNER_IDS") or "").replace(";", ",").split(","):
            item = item.strip()
            if item and item not in owners:
                owners.append(item)
        config["owner_ids"] = owners
        restore_daily_log()
    token = (config.get("token") or "").strip()
    if not token:
        print("مفيش توكن. حطه في %s في الخانة token، أو في متغير البيئة %s."
              % (CONFIG_FILE, TOKEN_ENV))
        return 2

    bot = Bot(config)
    me = None
    if args.queue or args.tick:
        # في الويب هوك مفيش وقت نضيعه على فحص شكلي؛ الشغل نفسه هو الاختبار
        log("وضع الطابور: من غير فحص توكن")
        return _queue_mode(bot, args)
    for attempt in range(3):
        try:
            me = bot.tg.me()
            break
        except TelegramError as exc:
            last_error = exc.message
            if attempt < 2:
                time.sleep(2)
    if me is None:
        if args.check:
            print("التوكن مش شغال: %s" % last_error)
            return 2
        # عطل مؤقت في تيليجرام مش سبب كفاية لضيع الطابور
        log("تحذير: فحص التوكن فشل (%s)، هكمل والشغل نفسه هيوضح." % last_error)
    else:
        log("تيليجرام: @%s" % (me.get("username") or "؟"))

    if not bot.owners:
        print("لازم تحدد owner_ids في %s. ابعت /start للبوت وهو هيقولك الـ id بتاعك."
              % CONFIG_FILE)
        if args.check:
            return 2

    if args.check:
        print("التوكن شغال: @%s" % (me.get("username") or "؟"))
        return 0


    if args.once:
        bot.drain_once()
        return 0

    try:
        bot.run_forever()
    except KeyboardInterrupt:
        bot.running = False
        print("\nاتوقف.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print("خطأ غير متوقع: %s" % exc)
        traceback.print_exc()
        sys.exit(1)

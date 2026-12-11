#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
============================================================
 Twist Music Helper
 ----------------------------------------------------------
 تطوير وإعادة بناء الكود : المصري Goo - يوسف إسلام عبد الصبور
 الإصدار                 : 2.0
============================================================

عن الملف:
  سكربت لإدارة نقاط Twist Music من الطرفية: الرصيد، المهام اليومية،
  والباقات، مع حماية يومية وحد شهري وتأكيد صريح قبل أي سحب.

تنبيه مهم:
  - السكربت بيتعامل مع واجهات Twist الظاهرة في نسخة التطبيق.
  - مفيش أي باقة أو سعر أو حد شهري مكتوب هنا من عندنا كرقم مؤكد:
    الباقات بتتجاب من الخادم، والحد الشهري MONTHLY_LIMIT مجرد قيمة
    افتراضية قابلة للتعديل من الإعدادات تحت.
  - الواجهات ممكن تتغيّر في أي وقت. السكربت بيقولك بصراحة لما الرد
    يبقى غير متوقع، بدل ما يخمّن ويكمّل.
  - السحب (استبدال النقاط) ما بيحصلش أبداً من غير تأكيد صريح منك
    في نفس اللحظة. مفيش سحب تلقائي في أي مسار من مسارات البرنامج.

طريقة التشغيل:
  python twist_music_helper.py
  python twist_music_helper.py --debug      # وضع التشخيص (يسجّل الردود)
  python twist_music_helper.py --no-color   # لو الألوان بتلخبط الشاشة
  python twist_music_helper.py --reset      # يمسح الجلسة المحفوظة والسجل
"""

import json
import os
import re
import sys
import time
import uuid
import argparse
import subprocess
import importlib.util
import webbrowser
from datetime import datetime, timezone, timedelta

try:
    import requests
except ImportError:  # هتتحاول التثبيت في ensure_requests()
    requests = None


# ============================================================
# 1) الإعدادات
# ============================================================

APP_NAME = "Twist Music Helper"
APP_VERSION = "2.0"
DEVELOPER_NAME = "المصري Goo"
DEVELOPER_FULL = "يوسف إسلام عبد الصبور"

BASE_URL = "https://api.twistmena.com/music"
APP_DOWNLOAD_URL = "https://play.google.com/store/apps/details?id=com.etisalat.music"

# الحد الشهري للوحدات: قيمة افتراضية قابلة للتعديل.
# مش مؤكد إن الخادم بيستخدم نفس الرقم، فالسكربت بيحسب المسحوب من السجل
# وبيقارنه بالرقم ده، وبيقولك إن كان الرقم مش متأكد.
MONTHLY_LIMIT = 2000

HISTORY_PAGE_SIZE = 50
HISTORY_MAX_PAGES = 20

CONNECT_TIMEOUT = 10      # ثواني
READ_TIMEOUT = 30         # ثواني
GET_RETRIES = 3           # إعادة المحاولة للقراءة فقط (GET)
RETRY_BACKOFF = 2.0       # ثواني بين المحاولات
MAX_RETRY_AFTER = 20      # أقصى انتظار لما الخادم يقول 429

OTP_COOLDOWN_SECONDS = 60  # أقل مدة بين طلب رمز وطلب تاني
TASK_DELAY_SECONDS = 0.4   # فاصل بين مهمة ومهمة
MAX_CONSECUTIVE_SERVER_ERRORS = 2

DEFAULT_DEVICE_ID = "AP3A.240905.015.A2"
MOBILE_USER_AGENT = "Twist-Mobile/11.2.9 (Android; 15; Mobile; music; ar-EG)"
APP_VERSION_HEADER = "11.2.9"

# مسارات الواجهة اللي السكربت بيعتمد عليها
PATH_SEND_CODE = "/Dlogin/sendCode"
PATH_VERIFY = "/Dlogin/verify"
PATH_BALANCE = "/user/loyalty/balance/details"
PATH_TASKS = "/user/loyalty/achievements/v2"
PATH_HISTORY = "/user/loyalty/history"

# تنفيذ مهمة: المسار الأصلي، والبديل بيتجرب فقط لو الأول رجّع 404
# (يعني المسار نفسه مش موجود، وبالتالي العملية ما اتنفذتش).
PATH_TASK_ACTION = "/loyalty/action/{task_id}"
PATH_TASK_ACTION_ALT = "/user/loyalty/action/{task_id}"

# سحب باقة: نفس القاعدة، البديل بيتجرب فقط على 404.
PATH_REDEEM = "/loyalty/redeem/{package_id}"
PATH_REDEEM_ALT = "/user/loyalty/redeem/{package_id}"

# الباقات: أكتر من مسار محتمل، والقراءة آمنة فبنجربهم بالترتيب.
PATH_PACKAGES = (
    "/user/loyalty/packages",
    "/loyalty/packages",
    "/user/loyalty/redeem/packages",
)

CONFIRM_WORDS = ("تأكيد", "تاكيد", "YES", "yes", "Yes", "y")

BALANCE_KEYS = ("balance", "coins", "points", "totalBalance", "availableBalance")
UNITS_KEYS = ("units", "unit", "quantity", "amountUnits", "dataAmount", "value")
COST_KEYS = ("cost", "points", "coins", "price", "requiredPoints",
             "pointsRequired", "redeemPoints", "pointCost")
NAME_KEYS = ("name", "title", "description", "packageName", "displayName")
ID_KEYS = ("id", "packageId", "productId", "offerId", "redeemId", "loyaltyPackageId")
TASK_ID_KEYS = ("id", "actionId", "achievementId")
TASK_TITLE_KEYS = ("title", "name", "description")
TASK_DONE_KEYS = ("rewarded", "completed", "isCompleted", "done", "isDone", "claimed")

OK_STATUSES = ("success", "succeeded", "completed", "approved", "done", "1", "true")
DEBIT_WORDS = ("debit", "redeem", "withdraw", "spend", "purchase")
DEBIT_ARABIC = ("خصم", "استبدال", "سحب", "استهلاك")

SECRET_KEYS = (
    "token", "access_token", "accesstoken", "tg_token", "tgtoken",
    "refresh_token", "refreshtoken", "authorization", "access-token",
    "tg-token", "tg-refresh-token", "verifycode", "code", "otp", "password", "dial",
)


# ============================================================
# 2) الطرفية: ترميز آمن وألوان اختيارية
# ============================================================

UNICODE_OK = True
COLOR_ENABLED = True
DEBUG_MODE = False


class C:
    R = "\033[0m"
    B = "\033[1m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    CYAN = "\033[96m"
    MAGENTA = "\033[95m"


def setup_console():
    """يخلي الطرفية تقدر تطبع العربي على ويندوز من غير ما تقع."""
    global UNICODE_OK
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    if sys.stdout is None:
        try:
            sys.stdout = open(os.path.join(STATE_DIR, "twist_auto.log"), "a",
                              encoding="utf-8", errors="replace")
        except OSError:
            import io
            sys.stdout = io.StringIO()
    for stream in (sys.stdout, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
    UNICODE_OK = encoding.replace("-", "") in ("utf8", "utf8mb4", "cp65001")


def color(text, shade=C.R):
    if not COLOR_ENABLED or not shade:
        return text
    return shade + text + C.R


def mark(kind):
    """علامات بسيطة بدل الإيموجي: أضمن على الشاشات القديمة."""
    return {
        "ok": "[+]",
        "bad": "[-]",
        "warn": "[!]",
        "info": "[i]",
    }.get(kind, "[i]")


def say(message="", shade=C.R):
    print(color(message, shade))


def info(message):
    say("%s %s" % (mark("info"), message))


def ok(message):
    say("%s %s" % (mark("ok"), message), C.GREEN)


def warn(message):
    say("%s %s" % (mark("warn"), message), C.YELLOW)


def bad(message):
    say("%s %s" % (mark("bad"), message), C.RED)


_EOF_HITS = 0


def ask(prompt, default=""):
    """input آمن: لو الإدخال مقفول بيرجّع الافتراضي بدل ما البرنامج يقع.

    لو الإدخال مقفول مرتين ورا بعض (شاشة مقفولة أو تشغيل بدون كونسول)
    البرنامج بيخرج بهدوء بدل ما يفضل يدور في القوائم من غير ما حد يشوفه.
    """
    global _EOF_HITS
    try:
        value = input(prompt)
    except KeyboardInterrupt:
        print()
        raise
    except (EOFError, Exception):
        _EOF_HITS += 1
        print()
        if _EOF_HITS >= 2:
            say("\nمفيش إدخال متاح. البرنامج هيقفل.", C.YELLOW)
            raise SystemExit(0)
        return default
    _EOF_HITS = 0
    return value.strip()


def pause(message="اضغط Enter للمتابعة..."):
    try:
        input("\n" + message)
    except (EOFError, KeyboardInterrupt):
        print()
    except Exception:
        pass


def clear_screen():
    if os.name == "nt":
        os.system("cls")
    else:
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


# ============================================================
# 3) التخزين المحلي (جلسة + سجل التجميع + لوج التشخيص)
# ============================================================

def script_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()


def pick_state_dir():
    for candidate in (script_dir(), os.path.expanduser("~"), os.getcwd()):
        if candidate and os.path.isdir(candidate) and os.access(candidate, os.W_OK):
            return candidate
    return os.getcwd()


STATE_DIR = pick_state_dir()
SESSION_FILE = os.path.join(STATE_DIR, ".twist_session.json")
COLLECT_LOG_FILE = os.path.join(STATE_DIR, ".twist_collect_log.json")
DEBUG_LOG_FILE = os.path.join(STATE_DIR, ".twist_debug.log")


def read_json_file(path, default):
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


def write_json_file(path, data, private=False):
    """كتابة آمنة: ملف مؤقت ثم استبدال، عشان مايتبوّش الملف لو حصل قطع."""
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass
        debug_log("فشل كتابة ملف", "%s: %s" % (path, exc))
        return False
    if private:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return True


def redact(value, depth=0):
    """يشيل أي أسرار من أي بيانات قبل ما تتكتب في اللوج."""
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            if str(key).lower() in SECRET_KEYS:
                clean[key] = "***"
            else:
                clean[key] = redact(item, depth + 1)
        return clean
    if isinstance(value, list):
        return [redact(item, depth + 1) for item in value[:50]]
    return value


def debug_log(title, payload=""):
    if not DEBUG_MODE:
        return
    try:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(payload, (dict, list)):
            try:
                body = json.dumps(redact(payload), ensure_ascii=False)
            except (TypeError, ValueError):
                body = str(payload)
        else:
            body = str(payload)
        if len(body) > 4000:
            body = body[:4000] + " …(مقطوع)"
        with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write("[%s] %s\n%s\n\n" % (stamp, title, body))
    except OSError:
        pass


def load_session():
    data = read_json_file(SESSION_FILE, {})
    return data if isinstance(data, dict) else {}


def save_session(values):
    data = dict(values)
    data["saved_at"] = datetime.now().isoformat(timespec="seconds")
    data["app_version"] = APP_VERSION
    saved = write_json_file(SESSION_FILE, data, private=True)
    if not saved:
        warn("مش قادر أحفظ الجلسة على الجهاز، فهتحتاج تسجّل دخول كل مرة.")
    return saved


def clear_session():
    removed = False
    for path in (SESSION_FILE, COLLECT_LOG_FILE):
        try:
            if os.path.exists(path):
                os.remove(path)
                removed = True
        except OSError:
            pass
    return removed




# ============================================================
# 4) أدوات قراءة البيانات
# ============================================================

def to_int(value, default=0):
    """يحوّل أي شكل رقمي لعدد صحيح، ويرجّع الافتراضي لو مش رقم."""
    if value is None or isinstance(value, (dict, list)):
        return default
    if isinstance(value, bool):
        return int(value)
    try:
        text = str(value).replace(",", "").replace("٬", "").strip()
        if not text:
            return default
        return int(float(text))
    except (TypeError, ValueError):
        return default


def to_bool(value, default=False):
    """قراءة صح/غلط من أي شكل: bool أو نص أو رقم.

    مهمة جداً: bool("false") في بايثون بتساوي True، وده كان بيخلي
    المهام المفتوحة تتحسب مكتملة. هنا بنقراها صح.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y", "done", "completed", "success"):
        return True
    if text in ("false", "0", "no", "n", "none", "null", "", "pending", "open"):
        return False
    return default


def walk_dicts(value, depth=0):
    """كل القواميس اللي جوه JSON متداخل."""
    if depth > 10:
        return
    if isinstance(value, dict):
        yield value
        for item in value.values():
            for found in walk_dicts(item, depth + 1):
                yield found
    elif isinstance(value, list):
        for item in value:
            for found in walk_dicts(item, depth + 1):
                yield found


def first_value(data, keys, default=None):
    if not isinstance(data, dict):
        return default
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    lowered = {}
    for key, value in data.items():
        if isinstance(key, str):
            lowered[key.lower()] = value
    for key in keys:
        value = lowered.get(key.lower())
        if value is not None:
            return value
    return default


def deep_value(data, keys):
    """يبحث عن أول قيمة بالمفاتيح دي في أي مستوى جوه الرد."""
    found = first_value(data, keys)
    if found is not None:
        return found
    for item in walk_dicts(data):
        found = first_value(item, keys)
        if found is not None:
            return found
    return None


def extract_units(text):
    """استخراج عدد الوحدات من وصف عربي أو إنجليزي."""
    if not text:
        return 0
    value = str(text).lower()
    patterns = (
        r"(\d+)\s*(?:وحد(?:ة|ه|ات)|unit(?:s)?)",
        r"(?:وحد(?:ة|ه|ات)|unit(?:s)?)\s*[:\-]?\s*(\d+)",
        r"(\d+)\s*(?:جيجا|جيجابايت|gb)",
    )
    for pattern in patterns:
        match = re.search(pattern, value)
        if match:
            return to_int(match.group(1))
    return 0


def parse_datetime(value):
    """قراءة التاريخ من نص أو رقم (ثواني أو ميللي ثانية)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        stamp = float(value)
        if stamp > 10 ** 12:
            stamp /= 1000.0
        try:
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.isdigit():
        return parse_datetime(int(raw))
    cleaned = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        pass
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
                    "%d/%m/%Y", "%d-%m-%Y %H:%M:%S"):
        try:
            parsed = datetime.strptime(raw, pattern)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def mask_phone(phone):
    text = str(phone or "")
    if len(text) <= 4:
        return text or "؟"
    return "•" * (len(text) - 4) + text[-4:]


def normalize_phone(phone):
    """تنضيف الرقم والتحقق منه قبل أي إرسال."""
    digits = re.sub(r"[\s+\-()]", "", str(phone or ""))
    if not digits.isdigit():
        return None, "الرقم لازم يكون أرقام بس."
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):
        digits = "20" + digits[1:]
    elif digits.startswith("1") and len(digits) == 10:
        digits = "20" + digits
    elif not digits.startswith("20"):
        digits = "20" + digits
    if not (10 <= len(digits) <= 15):
        return None, "طول الرقم غير صحيح."
    return digits, None


def short_error(exc):
    text = str(exc).strip() or exc.__class__.__name__
    return text[:180]


def retry_after_seconds(response, default=5):
    try:
        value = response.headers.get("Retry-After")
    except AttributeError:
        return default
    if not value:
        return default
    try:
        return max(1, min(MAX_RETRY_AFTER, int(float(str(value).strip()))))
    except (TypeError, ValueError):
        return default


def server_error_text(data):
    """رسالة الخطأ اللي بيرجّعها الخادم، لو موجودة."""
    if isinstance(data, str):
        text = data.strip()
        return text[:200] if text and len(text) < 200 else ""
    if isinstance(data, dict):
        for key in ("message", "errorMessage", "error_description", "error", "msg", "detail", "title"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:200]
            if isinstance(value, dict):
                inner = server_error_text(value)
                if inner:
                    return inner
    return ""


def history_items(data):
    """يطلع قائمة عمليات السجل من أي شكل صفحة محتمل."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("data", "history", "transactions", "items", "content", "records", "results"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
            if isinstance(value, dict):
                for inner_key in ("items", "content", "data", "records", "results"):
                    inner = value.get(inner_key)
                    if isinstance(inner, list):
                        return [item for item in inner if isinstance(item, dict)]
    return []


def is_debit_entry(item):
    description = str(first_value(item, ("description", "title", "name", "details"), "")).lower()
    kind = str(first_value(item, ("type", "transactionType", "operation", "action"), "")).lower()
    if any(word in kind for word in DEBIT_WORDS):
        return True
    if any(word in description for word in DEBIT_ARABIC):
        return True
    if any(word in description for word in DEBIT_WORDS):
        return True
    return False


def package_candidates(data):
    """كل الترشيحات المحتملة للباقات جوه رد الخادم."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("packages", "data", "items", "offers", "results",
                "redeemPackages", "loyaltyPackages", "content"):
        value = data.get(key)
        if isinstance(value, list) and value:
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            for inner_key in ("packages", "items", "data", "content", "results"):
                inner = value.get(inner_key)
                if isinstance(inner, list) and inner:
                    return [item for item in inner if isinstance(item, dict)]
    found = []
    for item in walk_dicts(data):
        if item is data:
            continue
        if item.get("id") is None:
            continue
        if any(key in item for key in ("units", "unit", "quantity", "amountUnits", "dataAmount")):
            found.append(item)
    return found


def parse_packages(data):
    """تحويل رد الخادم لقائمة باقات نضيفة: id / units / cost / name."""
    packages = []
    seen = set()
    for item in package_candidates(data):
        package_id = first_value(item, ID_KEYS)
        if package_id is None or str(package_id).strip() == "":
            continue
        name = str(first_value(item, NAME_KEYS, "") or "").strip()
        units = to_int(first_value(item, UNITS_KEYS), 0)
        if units <= 0:
            units = extract_units(name)
        cost = to_int(first_value(item, COST_KEYS), 0)
        if units <= 0 or cost <= 0:
            continue
        key = str(package_id)
        if key in seen:
            continue
        seen.add(key)
        packages.append({
            "id": key,
            "units": units,
            "cost": cost,
            "name": name or ("باقة %s وحدة" % units),
        })
    return packages


# ============================================================
# 5) الأخطاء
# ============================================================

class ApiError(Exception):
    """خطأ واحد بنوع معروف، عشان الرسالة تبقى واضحة للمستخدم."""

    NETWORK = "network"
    AUTH = "auth"
    RATE = "rate"
    SERVER = "server"
    FORMAT = "format"
    HTTP = "http"
    UNKNOWN = "unknown"

    def __init__(self, message, kind=UNKNOWN, status=None):
        Exception.__init__(self, message)
        self.message = message
        self.kind = kind
        self.status = status

    def __str__(self):
        return self.message


# ============================================================
# 6) واجهة Twist
# ============================================================

class TwistMusicAPI:
    """كل التعامل مع الخادم في مكان واحد.

    القواعد المهمة هنا:
      - القراءة (GET) هي الوحيدة اللي بتتعاد لوحدها لما يحصل قطع أو 5xx.
      - أي عملية بتغيّر حاجة (POST) بتتنفذ مرة واحدة بس. مفيش إعادة
        محاولة تلقائية، لأن إعادة طلب سحب ممكن تخصم النقاط مرتين.
      - البديل في المسار بيتجرب فقط لو الخادم رجّع 404، لأن 404 معناها
        إن المسار نفسه مش موجود، فالعملية ما اتنفذتش.
    """

    def __init__(self):
        if requests is None:
            raise ApiError("مكتبة requests مش متاحة.", ApiError.UNKNOWN)
        self.base_url = BASE_URL.rstrip("/")
        self.session = requests.Session()
        self.device_id = DEFAULT_DEVICE_ID
        self.tg_device_id = str(uuid.uuid4())
        self.session_id = str(uuid.uuid4())
        self.phone = None
        self.token = None
        self.access_token = None
        self.tg_token = None
        self.refresh_token = None
        self._last_otp_at = 0.0

    # ---------- الجلسة ----------

    def has_auth(self):
        return any((self.token, self.access_token, self.tg_token))

    def session_payload(self):
        return {
            "phone": self.phone,
            "device_id": self.device_id,
            "tg_device_id": self.tg_device_id,
            "session_id": self.session_id,
            "token": self.token,
            "access_token": self.access_token,
            "tg_token": self.tg_token,
            "refresh_token": self.refresh_token,
        }

    def apply_session(self, data):
        if not isinstance(data, dict):
            return False
        self.phone = data.get("phone") or self.phone
        self.device_id = data.get("device_id") or self.device_id
        self.tg_device_id = data.get("tg_device_id") or self.tg_device_id
        self.session_id = data.get("session_id") or self.session_id
        self.token = data.get("token") or None
        self.access_token = data.get("access_token") or None
        self.tg_token = data.get("tg_token") or None
        self.refresh_token = data.get("refresh_token") or None
        return self.has_auth()

    def save_current_session(self):
        if not self.has_auth():
            return False
        return save_session(self.session_payload())

    # ---------- الهيدرز ----------

    def headers(self, extra=None):
        result = {
            "user-agent": MOBILE_USER_AGENT,
            "app_version": APP_VERSION_HEADER,
            "appversion": APP_VERSION_HEADER,
            "channel": "mobileapp",
            "platform": "android",
            "accept": "application/json",
            "accept-language": "ar",
            "device_id": self.device_id,
            "tgdeviceid": self.tg_device_id,
            "sessionid": self.session_id,
        }
        if self.token:
            result["Authorization"] = "Bearer " + self.token
        if self.access_token:
            result["access-token"] = self.access_token
        if self.tg_token:
            result["tg-token"] = self.tg_token
        if self.refresh_token:
            result["tg-refresh-token"] = self.refresh_token
        if extra:
            result.update(extra)
        return result

    # ---------- الطلبات ----------

    def request(self, method, path, retry_ok=False, **kwargs):
        """طلب واحد بمعالجة أخطاء موحّدة.

        retry_ok=True مسموح للقراءة فقط.
        """
        url = path if str(path).startswith("http") else self.base_url + "/" + str(path).lstrip("/")
        headers = kwargs.pop("headers", None) or self.headers()
        attempts = GET_RETRIES if retry_ok else 1
        last_error = None

        for attempt in range(1, attempts + 1):
            debug_log("طلب %s %s (محاولة %d)" % (method, url, attempt), kwargs.get("params") or kwargs.get("json"))
            try:
                response = self.session.request(
                    method, url, headers=headers,
                    timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), **kwargs
                )
            except requests.exceptions.SSLError:
                raise ApiError("مشكلة في الاتصال الآمن (SSL). اتأكد إن ساعة الجهاز مظبوطة وجرب تاني.",
                               ApiError.NETWORK)
            except requests.exceptions.Timeout:
                last_error = ApiError("الخادم اتأخر في الرد. النت بطيء أو الخادم مشغول.", ApiError.NETWORK)
            except requests.exceptions.ConnectionError:
                last_error = ApiError("مفيش اتصال بالإنترنت، أو الخادم مش متاح دلوقتي.", ApiError.NETWORK)
            except requests.exceptions.RequestException as exc:
                raise ApiError("حصل خطأ في الاتصال: %s" % short_error(exc), ApiError.NETWORK)
            else:
                status = response.status_code
                debug_log("رد HTTP %s" % status, response.text or "")
                if status == 429:
                    wait = retry_after_seconds(response)
                    if retry_ok and attempt < attempts:
                        warn("الخادم طلب تهدئة (%d ثانية). هستنى وأجرب تاني." % wait)
                        time.sleep(wait)
                        continue
                    raise ApiError("الخادم رفض عدد الطلبات دلوقتي (429). استنى دقيقة وجرب تاني.",
                                   ApiError.RATE, status)
                if status in (401, 403):
                    reason = ""
                    try:
                        text = (response.text or "").strip()
                        if text:
                            reason = text[:200]
                    except Exception:
                        reason = ""
                    message = "الجلسة انتهت أو الطلب مرفوض (HTTP %d)." % status
                    if reason:
                        message += " رد الخادم: %s" % reason
                    raise ApiError(message, ApiError.AUTH, status)
                if status >= 500:
                    last_error = ApiError("الخادم فيه مشكلة مؤقتة (HTTP %d)." % status,
                                          ApiError.SERVER, status)
                else:
                    return response

            if attempt < attempts:
                time.sleep(RETRY_BACKOFF * attempt)

        raise last_error or ApiError("فشل الطلب لسبب غير معروف.", ApiError.UNKNOWN)

    def read_json(self, response):
        """قراءة جسم الرد بأمان. بيرجّع None لو الرد فاضي."""
        text = response.text or ""
        if not text.strip():
            return None
        try:
            return response.json()
        except ValueError:
            debug_log("رد مش JSON", text)
            raise ApiError(
                "الخادم رجّع رد مش مفهوم (مش JSON). غالباً شكل الرد اتغيّر. "
                "شغّل السكربت بـ --debug وابعت ملف .twist_debug.log.",
                ApiError.FORMAT, getattr(response, "status_code", None)
            )

    def post_action(self, paths, label):
        """POST على أول مسار شغّال. البديل بيتجرب فقط على 404."""
        last_status = None
        for path in paths:
            response = self.request("POST", path)
            if response.status_code == 404:
                last_status = 404
                debug_log("مسار مش موجود (404): %s" % path, label)
                continue
            return response
        raise ApiError(
            "المسارات المعروفة للخادم رجّعت 404 (%s). شكل الواجهة اتغيّر." % label,
            ApiError.HTTP, last_status
        )

    @staticmethod
    def outcome(response):
        """هل العملية نجحت فعلاً؟ بيرجّع (نجاح، رسالة)."""
        status = response.status_code
        data = None
        try:
            text = response.text or ""
            if text.strip():
                data = response.json()
        except ValueError:
            data = None
        message = server_error_text(data)

        if status not in (200, 201, 202):
            return False, message or ("الخادم رفض العملية (HTTP %d)." % status)

        if isinstance(data, dict):
            for key in ("success", "ok", "succeeded"):
                if key in data and to_bool(data.get(key), True) is False:
                    return False, message or "الخادم رفض العملية."
            state = str(data.get("status", "")).strip().lower()
            if state in ("error", "failed", "failure", "false", "0", "rejected"):
                return False, message or "الخادم رفض العملية."
            if message:
                lowered = message.lower()
                failure_words = ("error", "fail", "invalid", "insufficient", "expired",
                                 "not allowed", "not enough", "denied", "خطأ", "غير كاف",
                                 "مش كفاية", "مرفوض", "منتهي")
                if any(word in lowered for word in failure_words):
                    return False, message
                return True, message
        return True, message or "تمت العملية."

    # ---------- تسجيل الدخول ----------

    def send_otp(self, phone):
        formatted, error = normalize_phone(phone)
        if error:
            raise ApiError(error, ApiError.UNKNOWN)
        elapsed = time.time() - self._last_otp_at
        if self._last_otp_at and elapsed < OTP_COOLDOWN_SECONDS:
            raise ApiError(
                "استنى %d ثانية قبل ما تطلب رمز جديد، عشان الرقم مايتقفلش." % int(OTP_COOLDOWN_SECONDS - elapsed),
                ApiError.RATE
            )
        response = self.request("POST", PATH_SEND_CODE, json={"dial": formatted})
        ok_flag, message = self.outcome(response)
        if not ok_flag:
            raise ApiError("فشل إرسال رمز التحقق. %s" % message, ApiError.HTTP, response.status_code)
        self.phone = formatted
        self._last_otp_at = time.time()
        return formatted

    def verify_otp(self, code):
        if not self.phone:
            raise ApiError("لازم تطلب رمز التحقق الأول.", ApiError.UNKNOWN)
        payload = {
            "dial": self.phone,
            "verifyCode": str(code),
            "socialServiceName": "",
            "socialServiceToken": "",
        }
        response = self.request("POST", PATH_VERIFY, json=payload)
        if response.status_code != 200:
            data = None
            try:
                data = self.read_json(response)
            except ApiError:
                data = None
            reason = server_error_text(data) or ("HTTP %d" % response.status_code)
            raise ApiError("الرمز مش مقبول: %s" % reason, ApiError.HTTP, response.status_code)

        data = self.read_json(response)
        self.token = deep_value(data, ("token", "access_token"))
        self.access_token = deep_value(data, ("accessToken",))
        self.tg_token = deep_value(data, ("tgToken",))
        self.refresh_token = deep_value(data, ("refreshToken",))
        # السيرفر بيرجّع tgDeviceId في نفس رد الدخول، والتطبيق بيستخدمه بعد كده
        server_device = deep_value(data, ("tgDeviceId",))
        if isinstance(server_device, str) and server_device.strip():
            self.tg_device_id = server_device.strip()
        if not self.has_auth():
            raise ApiError(
                "الخادم قبل الرقم بس مارجّعش أي رمز جلسة معروف. شكل رد الدخول اتغيّر.",
                ApiError.FORMAT, 200
            )
        self.save_current_session()
        return True

    def check_session(self):
        """هل الجلسة المحفوظة لسه شغالة؟ True / False / None (مش متأكد)."""
        if not self.has_auth():
            return False
        try:
            self.get_balance()
            return True
        except ApiError as exc:
            if exc.kind == ApiError.AUTH:
                return False
            return None

    # ---------- الرصيد ----------

    def get_balance(self):
        response = self.request("GET", PATH_BALANCE, retry_ok=True)
        if response.status_code != 200:
            raise ApiError("تعذر قراءة الرصيد (HTTP %d)." % response.status_code,
                           ApiError.HTTP, response.status_code)
        data = self.read_json(response)
        balance = deep_value(data, BALANCE_KEYS)
        if balance is None:
            raise ApiError(
                "الخادم رجّع رد الرصيد بشكل غير متوقع، فمش عارف أقرا الرصيد. "
                "شغّل بـ --debug وابعت اللوج.",
                ApiError.FORMAT, 200
            )
        return to_int(balance, 0)

    # ---------- المهام ----------

    def get_tasks(self):
        response = self.request("GET", PATH_TASKS, retry_ok=True)
        if response.status_code != 200:
            raise ApiError("تعذر جلب المهام (HTTP %d)." % response.status_code,
                           ApiError.HTTP, response.status_code)
        data = self.read_json(response)
        if not isinstance(data, dict):
            raise ApiError("رد المهام مش بالشكل المتوقع.", ApiError.FORMAT, 200)

        categories = data.get("badges")
        if categories is None:
            for item in walk_dicts(data):
                if isinstance(item.get("badges"), list):
                    categories = item.get("badges")
                    break
        if categories is None:
            raise ApiError(
                "مفيش قائمة مهام في رد الخادم. شكل الرد اتغيّر عن اللي السكربت مبني عليه.",
                ApiError.FORMAT, 200
            )
        if not isinstance(categories, list):
            raise ApiError("قائمة المهام في الرد مش بالشكل المتوقع.", ApiError.FORMAT, 200)

        tasks = []
        for category in categories:
            if not isinstance(category, dict):
                continue
            for task in category.get("badges") or []:
                if isinstance(task, dict):
                    tasks.append(task)
        return tasks

    @staticmethod
    def task_reward(task):
        reward = task.get("reward")
        if isinstance(reward, dict):
            value = first_value(reward, ("points", "coins", "amount", "value"))
            if value is not None:
                return to_int(value, 0)
        if reward is not None and not isinstance(reward, (dict, list)):
            return to_int(reward, 0)
        return to_int(first_value(task, ("coins", "points", "rewardPoints")), 0)

    @staticmethod
    def task_done(task):
        return to_bool(first_value(task, TASK_DONE_KEYS), False)

    def collect_tasks(self, on_task=None):
        """تنفيذ المهام غير المكتملة. بيرجّع ملخص بالعربي الواضح.

        مفيش أي إعادة محاولة لأي مهمة هنا، ومفيش أي سحب نقاط في الدالة دي.
        """
        tasks = self.get_tasks()
        result = {
            "total": len(tasks), "success": 0, "failed": 0,
            "skipped": 0, "earned": 0, "notes": [], "stopped": None,
        }
        if not tasks:
            result["notes"].append("الخادم رجّع قائمة مهام فاضية.")
            return result

        consecutive_server_errors = 0
        for index, task in enumerate(tasks, 1):
            title = str(first_value(task, TASK_TITLE_KEYS, "مهمة %d" % index) or "مهمة %d" % index).strip()
            task_id = first_value(task, TASK_ID_KEYS)
            reward = self.task_reward(task)

            if self.task_done(task):
                result["skipped"] += 1
                say("%s %s: مكتملة مسبقاً (%s نقطة)" % (mark("info"), title, reward), C.YELLOW)
                if on_task:
                    on_task()
                continue
            if task_id is None or str(task_id).strip() == "":
                result["failed"] += 1
                result["notes"].append("%s: مفيش معرّف للمهمة." % title)
                bad("%s: مفيش معرّف للمهمة، فتخطيتها." % title)
                if on_task:
                    on_task()
                continue

            if DRY_RUN:
                result["skipped"] += 1
                result["notes"].append("[تجربة] كان هينفذ: %s (+%d)" % (title, reward))
                say("[تجربة] كان هينفذ: %s (+%d نقطة)" % (title, reward), C.CYAN)
                if on_task:
                    on_task()
                continue

            paths = (
                PATH_TASK_ACTION.format(task_id=task_id),
                PATH_TASK_ACTION_ALT.format(task_id=task_id),
            )
            try:
                response = self.post_action(paths, "تنفيذ مهمة")
            except ApiError as exc:
                if exc.kind == ApiError.AUTH:
                    result["stopped"] = "الجلسة انتهت في نص التجميع. اللي اتنفذ قبل كده محسوب."
                    raise
                if exc.kind == ApiError.RATE:
                    result["stopped"] = "الخادم طلب تهدئة، فوقفت التجميع بدل ما أزود الطلبات."
                    break
                if exc.kind == ApiError.SERVER:
                    consecutive_server_errors += 1
                    result["failed"] += 1
                    result["notes"].append("%s: %s" % (title, exc.message))
                    bad("%s: %s" % (title, exc.message))
                    if consecutive_server_errors >= MAX_CONSECUTIVE_SERVER_ERRORS:
                        result["stopped"] = "الخادم رجّع أخطاء متكررة، فوقفت بدل ما أفضل أحاول."
                        break
                    if on_task:
                        on_task()
                    continue
                consecutive_server_errors = 0
                result["failed"] += 1
                result["notes"].append("%s: %s" % (title, exc.message))
                bad("%s: %s" % (title, exc.message))
                if on_task:
                    on_task()
                continue

            consecutive_server_errors = 0
            done, message = self.outcome(response)
            if done:
                result["success"] += 1
                result["earned"] += reward
                ok("%s | +%d نقطة" % (title, reward))
            else:
                result["failed"] += 1
                result["notes"].append("%s: %s" % (title, message))
                bad("%s | %s" % (title, message))
            if on_task:
                on_task()
            time.sleep(TASK_DELAY_SECONDS)

        return result

    # ---------- السجل والحد الشهري ----------

    def get_history(self):
        all_items = []
        for page in range(1, HISTORY_MAX_PAGES + 1):
            response = self.request(
                "GET", PATH_HISTORY, retry_ok=True,
                params={"page": page, "limit": HISTORY_PAGE_SIZE}
            )
            if response.status_code != 200:
                if page == 1:
                    raise ApiError("تعذر قراءة سجل العمليات (HTTP %d)." % response.status_code,
                                   ApiError.HTTP, response.status_code)
                break
            items = history_items(self.read_json(response))
            if not items:
                break
            all_items.extend(items)
            if len(items) < HISTORY_PAGE_SIZE:
                break
        return all_items

    def monthly_units_used(self):
        """المسحوب من الحد الشهري، من أوصاف عمليات الخصم في السجل.

        بيرجّع (المستخدم، عدد العمليات اللي ملهاش تاريخ).
        العمليات اللي ملهاش تاريخ بتتحسب، وده تحفّظ مقصود: الأحسن
        نمنع سحب زيادة عن إننا نسمح بواحد غلط.
        """
        history = self.get_history()
        now = datetime.now().astimezone()
        used = 0
        undated = 0
        for item in history:
            if not is_debit_entry(item):
                continue
            status = str(first_value(item, ("status",), "")).strip().lower()
            if status and status not in OK_STATUSES:
                continue
            description = str(first_value(item, ("description", "title", "name", "details"), ""))
            when = parse_datetime(first_value(
                item, ("createdAt", "created_at", "date", "timestamp", "transactionDate")
            ))
            if when is None:
                undated += 1
            else:
                local = when.astimezone()
                if (local.year, local.month) != (now.year, now.month):
                    continue
            units = extract_units(description)
            if not units:
                units = to_int(first_value(item, ("units", "unitAmount", "amount")), 0)
            used += max(0, units)
        return used, undated

    # ---------- الباقات والسحب ----------

    def get_packages(self):
        errors = []
        for path in PATH_PACKAGES:
            try:
                response = self.request("GET", path, retry_ok=True)
            except ApiError as exc:
                if exc.kind == ApiError.AUTH:
                    raise
                errors.append("%s: %s" % (path, exc.message))
                continue
            if response.status_code == 404:
                errors.append("%s: 404" % path)
                continue
            if response.status_code != 200:
                errors.append("%s: HTTP %d" % (path, response.status_code))
                continue
            packages = parse_packages(self.read_json(response))
            if packages:
                return packages
            errors.append("%s: رد من غير باقات مفهومة" % path)
        raise ApiError(
            "مش قادر أقرا الباقات من الخادم. (%s)" % " | ".join(errors[:3]),
            ApiError.FORMAT
        )

    def redeem(self, package):
        """سحب باقة واحدة. بتتنفذ مرة واحدة بس، وبتتوقف عند أول شك.

        بيرجّع dict: ok / message / status / uncertain
        uncertain=True معناها إننا مش متأكدين لو العملية اتنفذت على الخادم،
        وساعتها المستخدم لازم يفتح التطبيق ويتأكد قبل أي محاولة تانية.
        """
        package_id = package.get("id")
        if not package_id:
            return {"ok": False, "message": "الباقة من غير معرّف.", "status": None, "uncertain": False}
        if DRY_RUN:
            return {"ok": False, "dry": True, "uncertain": False, "status": None,
                    "message": "وضع التجربة: مفيش سحب حقيقي اتنفذ."}
        paths = (
            PATH_REDEEM.format(package_id=package_id),
            PATH_REDEEM_ALT.format(package_id=package_id),
        )
        try:
            response = self.post_action(paths, "سحب باقة")
        except ApiError as exc:
            if exc.kind in (ApiError.NETWORK, ApiError.SERVER):
                return {"ok": False, "message": exc.message, "status": exc.status, "uncertain": True}
            return {"ok": False, "message": exc.message, "status": exc.status, "uncertain": False}
        ok_flag, message = self.outcome(response)
        return {"ok": ok_flag, "message": message, "status": response.status_code, "uncertain": False}


# ============================================================
# 7) المكتبات
# ============================================================

def ensure_requests():
    """يتأكد إن requests موجودة، ويحاول تثبيتها مرة واحدة لو ناقصة."""
    global requests
    if requests is not None:
        return True
    if importlib.util.find_spec("requests") is not None:
        import requests as requests_module
        requests = requests_module
        return True

    warn("مكتبة requests مش موجودة على الجهاز. هجرب أثبّتها دلوقتي.")
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "requests"]
        )
    except Exception as exc:
        bad("مش قادر أثبّت المكتبة تلقائياً: %s" % short_error(exc))
        say("افتح cmd في فولدر السكربت واكتب:")
        say("    pip install requests")
        return False
    try:
        import requests as requests_module
        requests = requests_module
        ok("اتثبتت المكتبة.")
        return True
    except ImportError:
        bad("المكتبة اتثبتت بس بايثون لسه مش شايفها. اقفل الشاشة وافتحها تاني.")
        return False


# ============================================================
# 8) الواجهة
# ============================================================

def boxed(lines, shade=C.CYAN):
    """صندوق بيتظبط لوحده مهما كان طول السطر."""
    if UNICODE_OK:
        tl, tr, bl, br, h, v = "╔", "╗", "╚", "╝", "═", "║"
    else:
        tl, tr, bl, br, h, v = "+", "+", "+", "+", "-", "|"
    width = max(len(line) for line in lines) + 4
    out = [tl + h * width + tr]
    for line in lines:
        out.append(v + "  " + line + " " * (width - len(line) - 2) + v)
    out.append(bl + h * width + br)
    for line in out:
        print(color(line, shade))


def banner():
    boxed([
        "TWIST MUSIC HELPER  v%s" % APP_VERSION,
        "",
        "Developed by         : Elmasry Goo",
        "                       Youssef Eslam",
    ], C.CYAN)
    say("  تطوير: %s (%s)" % (DEVELOPER_NAME, DEVELOPER_FULL), C.MAGENTA + C.B)


# ============================================================
# 9) الخطوات
# ============================================================

def login_flow(api, try_saved=True):
    if try_saved and api.has_auth():
        state = api.check_session()
        if state is True:
            ok("الجلسة المحفوظة شغالة. مسجّل دخول كـ %s" % mask_phone(api.phone))
            return True
        if state is False:
            warn("الجلسة المحفوظة انتهت. محتاج رمز جديد.")
        else:
            warn("مش قادر أتأكد من الجلسة دلوقتي (مشكلة اتصال غالباً). هكمل بيها زي ما هي.")
            return True

    say("\nتسجيل الدخول برقم الهاتف", C.CYAN + C.B)
    phone = ask("رقم الهاتف (مثال 01012345678): ")
    if not phone:
        bad("مفيش رقم.")
        return False
    try:
        formatted = api.send_otp(phone)
    except ApiError as exc:
        bad(exc.message)
        return False
    ok("تم إرسال رمز التحقق على %s" % mask_phone(formatted))

    code = ask("اكتب رمز التحقق اللي وصلك: ")
    code = re.sub(r"\s+", "", code)
    if not re.fullmatch(r"\d{4,8}", code):
        bad("رمز التحقق لازم يكون من 4 لـ 8 أرقام.")
        return False
    try:
        api.verify_otp(code)
    except ApiError as exc:
        bad(exc.message)
        return False
    ok("تم تسجيل الدخول.")
    return True


def show_balance(api):
    balance = api.get_balance()
    ok("رصيدك الحالي: %d نقطة" % balance)
    return balance


def show_monthly(api):
    used, undated = api.monthly_units_used()
    remaining = max(0, MONTHLY_LIMIT - used)
    say("")
    say("المسحوب هذا الشهر: %d وحدة" % used, C.CYAN)
    say("الحد الشهري (افتراضي، قابل للتعديل): %d وحدة" % MONTHLY_LIMIT, C.CYAN)
    say("المتبقي هذا الشهر: %d وحدة" % remaining, C.GREEN)
    if undated:
        warn("%d عملية في السجل ملهاش تاريخ واضح، فاتحسبت على الشهر الحالي تحفّظاً." % undated)
    return remaining


def flow_balance(api):
    try:
        show_balance(api)
        show_monthly(api)
    except ApiError as exc:
        bad(exc.message)


def flow_collect(api):
    if already_collected_today(api.phone):
        warn("الرقم ده جمع مهامه النهارده بالفعل.")
        say("لو عايز تسحب باقة، ده اختيار لوحده في القائمة (3) وبيحتاج تأكيد منك.")
        return

    try:
        before = show_balance(api)
    except ApiError as exc:
        bad("مش هبدأ التجميع: %s" % exc.message)
        return

    say("\nهبدأ تجميع المهام. مفيش أي سحب نقاط في الخطوة دي.", C.CYAN)
    try:
        result = api.collect_tasks()
    except ApiError as exc:
        bad(exc.message)
        if exc.kind == ApiError.AUTH:
            warn("سجّل دخول من جديد من القائمة.")
        return

    after = before
    for _ in range(4):
        time.sleep(2)
        try:
            after = api.get_balance()
        except ApiError:
            break
        if after != before:
            break

    say("\nملخص التجميع", C.CYAN + C.B)
    say("المهام كلها: %d | نجحت: %d | فشلت: %d | مكتملة مسبقاً: %d"
        % (result["total"], result["success"], result["failed"], result["skipped"]))
    say("النقاط المكتسبة حسب ردود المهام (تقديري): %d" % result["earned"])
    say("الرصيد قبل: %d | الرصيد بعد: %d | الفرق الفعلي: %d" % (before, after, after - before))
    if result["earned"] and after == before:
        warn("الخادم لسه مابيّنش النقاط. الفرق الحقيقي هو اللي فوق، والمكتسب تقديري.")
    if result.get("stopped"):
        warn(result["stopped"])
    for note in result["notes"][:8]:
        warn(note)

    try:
        show_monthly(api)
    except ApiError as exc:
        warn("مش قادر أقرا سجل الشهر: %s" % exc.message)

    if result["success"] > 0 and not DRY_RUN:
        record_daily(api.phone, {
            "collected_at": datetime.now().isoformat(timespec="seconds"),
            "earned": result["earned"],
            "success": result["success"],
            "failed": result["failed"],
            "balance_before": before,
            "balance_after": after,
            "mode": "يدوي",
        })
    elif DRY_RUN:
        warn("وضع التجربة: مفيش حاجة اتنفذت ومفيش حاجة اتسجلت في السجل اليومي.")

    if result["success"] > 0 and not DRY_RUN:
        say("")
        answer = ask("تحب تسحب باقة دلوقتي؟ (اكتب: سحب / Enter للتخطي): ")
        if answer.strip() in ("سحب", "اسحب", "نعم", "yes", "YES"):
            flow_redeem(api)


def flow_redeem(api):
    """سحب باقة. مفيش أي سحب من غير تأكيد صريح في نفس اللحظة."""
    say("\nسحب باقة (استبدال نقاط بوحدات)", C.CYAN + C.B)
    warn("الخطوة دي بتخصم نقاط من رصيدك. مش هتنفذ حاجة غير لما تكتب كلمة التأكيد.")

    try:
        balance = api.get_balance()
    except ApiError as exc:
        bad("مش هكمل: %s" % exc.message)
        return

    try:
        remaining = show_monthly(api)
    except ApiError as exc:
        bad("مش قادر أتأكد من الحد الشهري (%s)، فمش هسمح بسحب على العمياني." % exc.message)
        return
    if remaining <= 0:
        warn("وصلت للحد الشهري، فمفيش سحب زيادة.")
        return

    try:
        packages = api.get_packages()
    except ApiError as exc:
        bad(exc.message)
        return

    affordable = [p for p in packages if p["cost"] <= balance and p["units"] <= remaining]
    if not affordable:
        warn("مفيش باقة مناسبة دلوقتي.")
        over_balance = [p for p in packages if p["cost"] > balance]
        over_limit = [p for p in packages if p["units"] > remaining]
        if over_balance:
            say("  - %d باقة تكلّف أكتر من رصيدك (%d نقطة)" % (len(over_balance), balance), C.YELLOW)
        if over_limit:
            say("  - %d باقة تتجاوز المتبقي من الحد الشهري (%d وحدة)" % (len(over_limit), remaining), C.YELLOW)
        cheapest = min(packages, key=lambda p: p["cost"])
        say("  - أرخص باقة موجودة: %s | %d وحدة | %d نقطة"
            % (cheapest["name"], cheapest["units"], cheapest["cost"]), C.CYAN)
        if over_balance:
            warn("يعني رصيدك مش كفاية. اجمع مهام تاني بكرة وارجع.")
        return

    affordable.sort(key=lambda p: (p["units"], -p["cost"]), reverse=True)
    say("\nالباقات المتاحة حسب رصيدك والحد الشهري:", C.CYAN + C.B)
    for index, package in enumerate(affordable, 1):
        say("  %d) %s | %d وحدة | %d نقطة"
            % (index, package["name"], package["units"], package["cost"]))
    say("  0) إلغاء")

    choice = ask("\nاختر رقم الباقة: ")
    if choice in ("0", ""):
        say("تم الإلغاء.")
        return
    if not choice.isdigit() or not (1 <= int(choice) <= len(affordable)):
        bad("اختيار غير صحيح.")
        return
    selected = affordable[int(choice) - 1]

    # تأكيد طازج: بنعيد قراءة الرصيد والباقات قبل أي خصم
    say("\nبتأكد من الرصيد والباقة قبل أي خصم...", C.CYAN)
    try:
        fresh_balance = api.get_balance()
        fresh_packages = api.get_packages()
    except ApiError as exc:
        bad("مش هسحب: %s" % exc.message)
        return
    match = [p for p in fresh_packages if p["id"] == selected["id"]]
    if not match:
        bad("الباقة دي مش ظاهرة في قائمة الخادم دلوقتي. العمليه اتلغت.")
        return
    fresh = match[0]
    if fresh_balance < fresh["cost"]:
        bad("رصيدك (%d) بقى أقل من تكلفة الباقة (%d). العمليه اتلغت."
            % (fresh_balance, fresh["cost"]))
        return
    if fresh["units"] > remaining:
        bad("الباقة دي تتجاوز المتبقي من الحد الشهري (%d وحدة). العمليه اتلغت." % remaining)
        return

    if (fresh["cost"], fresh["units"]) != (selected["cost"], selected["units"]):
        warn("بيانات الباقة اتغيرت على الخادم:")
        say("  قبل: %d وحدة بـ %d نقطة" % (selected["units"], selected["cost"]))
        say("  دلوقتي: %d وحدة بـ %d نقطة" % (fresh["units"], fresh["cost"]))
        selected = fresh

    say("\nراجع العملية:", C.CYAN + C.B)
    say("  الباقة      : %s" % selected["name"])
    say("  الوحدات     : %d" % selected["units"])
    say("  التكلفة     : %d نقطة" % selected["cost"])
    say("  رصيدك       : %d نقطة" % fresh_balance)
    say("  بعد السحب   : %d نقطة" % (fresh_balance - selected["cost"]))
    say("")
    word = CONFIRM_WORD or "تأكيد"
    warn("لو كتبت أي حاجة غير كلمة التأكيد، العملية هتتلغي.")
    confirm = ask("اكتب كلمة (%s) عشان تنفذ السحب: " % word)
    if confirm.strip() != word and confirm not in CONFIRM_WORDS:
        say("تم إلغاء السحب. مفيش أي خصم.")
        return

    result = api.redeem(selected)
    if result.get("dry"):
        say(result["message"], C.CYAN)
        say("الرصيد: %d نقطة. لو عايز تنفذ فعلاً، شغّل السكربت من غير --dry-run." % fresh_balance)
        return
    if result["ok"]:
        ok(result["message"])
    elif result.get("uncertain"):
        warn(result["message"])
        warn("مش متأكد إن العملية وصلت للخادم. افتح تطبيق Twist واتأكد من رصيدك "
             "وسجل العمليات قبل ما تحاول تاني، عشان مايحصلش خصم مرتين.")
    else:
        bad(result["message"])

    try:
        new_balance = api.get_balance()
        say("الرصيد الحالي: %d نقطة" % new_balance)
        if result["ok"] and new_balance > fresh_balance:
            warn("الرصيد زاد مش قل. راجع سجل العمليات في التطبيق.")
        if not result["ok"] and new_balance < fresh_balance:
            warn("الرصيد قل رغم إن الرد كان فشل. افتح التطبيق واتأكد قبل أي محاولة تانية.")
    except ApiError as exc:
        warn("مش قادر أقرا الرصيد بعد العملية: %s" % exc.message)

    try:
        used, _undated = api.monthly_units_used()
        say("المسحوب هذا الشهر بعد العملية: %d وحدة" % used)
        say("المتبقي: %d وحدة" % max(0, MONTHLY_LIMIT - used))
    except ApiError as exc:
        warn("مش قادر أقرا سجل الشهر بعد العملية: %s" % exc.message)


def flow_open_app():
    say("جاري فتح صفحة تطبيق Twist Music على Google Play...")
    try:
        if not webbrowser.open(APP_DOWNLOAD_URL):
            raise RuntimeError("المتصفح مافتحش")
    except Exception:
        say("لو الصفحة مافتحتش، افتح الرابط ده:", C.YELLOW)
        say(APP_DOWNLOAD_URL)


def flow_logout(api):
    if not clear_session():
        say("مفيش ملفات محفوظة أتمسح.")
    else:
        ok("اتمسحت الجلسة المحفوظة وسجل التجميع من الجهاز.")
    api.token = api.access_token = api.tg_token = api.refresh_token = None
    api.phone = None


# ============================================================
# 10) الإعدادات (ملف قابل للتعديل من غير ما تلمس الكود)
# ============================================================

DEFAULT_SETTINGS = {
    "monthly_limit": MONTHLY_LIMIT,
    "get_retries": GET_RETRIES,
    "retry_backoff_seconds": RETRY_BACKOFF,
    "task_delay_seconds": TASK_DELAY_SECONDS,
    "daily_run_time": "09:00",
    "confirm_word": "تأكيد",
    "color": True,
    "debug": False,
}

SETTINGS_FILE = os.path.join(STATE_DIR, "twist_settings.json")
DAILY_LOG_FILE = os.path.join(STATE_DIR, "twist_daily_log.json")


def load_settings():
    """يقرا الإعدادات من الملف، ولو مش موجود بينشئه بالقيم الافتراضية."""
    if not os.path.exists(SETTINGS_FILE):
        settings = dict(DEFAULT_SETTINGS)
        save_settings(settings)
        return settings
    stored = read_json_file(SETTINGS_FILE, {})
    settings = dict(DEFAULT_SETTINGS)
    for key, default in DEFAULT_SETTINGS.items():
        if key in stored:
            value = stored[key]
            if isinstance(default, bool):
                settings[key] = to_bool(value, default)
            elif isinstance(default, int):
                parsed = to_int(value, default)
                settings[key] = parsed if parsed > 0 else default
            elif isinstance(default, float):
                try:
                    parsed = float(value)
                except (TypeError, ValueError):
                    parsed = default
                settings[key] = parsed if parsed > 0 else default
            elif isinstance(default, str):
                text = str(value).strip()
                settings[key] = text if text else default
    return settings


def save_settings(settings):
    clean = {}
    for key, default in DEFAULT_SETTINGS.items():
        clean[key] = settings.get(key, default)
    if not write_json_file(SETTINGS_FILE, clean):
        warn("مش قادر أحفظ ملف الإعدادات في %s" % SETTINGS_FILE)
        return False
    return True


def apply_settings(settings):
    """يوصّل الإعدادات بالمتغيرات اللي السكربت بيستخدمها فعلاً."""
    global MONTHLY_LIMIT, GET_RETRIES, RETRY_BACKOFF, TASK_DELAY_SECONDS
    global COLOR_ENABLED, DEBUG_MODE
    MONTHLY_LIMIT = to_int(settings.get("monthly_limit"), DEFAULT_SETTINGS["monthly_limit"])
    if MONTHLY_LIMIT <= 0:
        MONTHLY_LIMIT = DEFAULT_SETTINGS["monthly_limit"]
    GET_RETRIES = max(1, min(6, to_int(settings.get("get_retries"), DEFAULT_SETTINGS["get_retries"])))
    try:
        RETRY_BACKOFF = max(0.5, min(10.0, float(settings.get("retry_backoff_seconds"))))
    except (TypeError, ValueError):
        RETRY_BACKOFF = DEFAULT_SETTINGS["retry_backoff_seconds"]
    try:
        TASK_DELAY_SECONDS = max(0.0, min(5.0, float(settings.get("task_delay_seconds"))))
    except (TypeError, ValueError):
        TASK_DELAY_SECONDS = DEFAULT_SETTINGS["task_delay_seconds"]
    COLOR_ENABLED = to_bool(settings.get("color"), True)
    DEBUG_MODE = to_bool(settings.get("debug"), False)


def valid_time(text):
    """يقبل 9:00 أو 09:00 أو 21:30 ويرجّع HH:MM."""
    match = re.fullmatch(r"\s*(\d{1,2})\s*[:.\s]\s*(\d{2})\s*", str(text or ""))
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return "%02d:%02d" % (hour, minute)


def settings_screen(settings):
    while True:
        clear_screen()
        banner()
        say("\nالإعدادات الحالية (%s)" % SETTINGS_FILE, C.CYAN + C.B)
        say("  1) الحد الشهري للوحدات   : %d" % to_int(settings.get("monthly_limit"), MONTHLY_LIMIT))
        say("  2) محاولات القراءة       : %d" % to_int(settings.get("get_retries"), GET_RETRIES))
        say("  3) مدة الانتظار بين المحاولات: %s ثانية" % settings.get("retry_backoff_seconds"))
        say("  4) الفاصل بين المهام     : %s ثانية" % settings.get("task_delay_seconds"))
        say("  5) ميعاد التشغيل اليومي  : %s" % settings.get("daily_run_time"))
        say("  6) كلمة تأكيد السحب      : %s" % settings.get("confirm_word"))
        say("  7) الألوان               : %s" % ("مفعلة" if to_bool(settings.get("color"), True) else "مقفولة"))
        say("  8) وضع التشخيص          : %s" % ("مفعل" if to_bool(settings.get("debug"), False) else "مقفول"))
        say("  0) رجوع")

        choice = ask("\nاختر رقم الإعداد اللي عايز تغيره: ")
        if choice in ("0", ""):
            return settings
        if choice == "1":
            value = ask("الحد الشهري الجديد (وحدة): ")
            if to_int(value, 0) > 0:
                settings["monthly_limit"] = to_int(value, 0)
        elif choice == "2":
            value = ask("عدد محاولات القراءة (1-6): ")
            if 1 <= to_int(value, 0) <= 6:
                settings["get_retries"] = to_int(value, 0)
        elif choice == "3":
            value = ask("مدة الانتظار بالثواني (0.5 - 10): ")
            try:
                parsed = float(value)
                if 0.5 <= parsed <= 10:
                    settings["retry_backoff_seconds"] = parsed
            except (TypeError, ValueError):
                bad("قيمة غير صحيحة.")
        elif choice == "4":
            value = ask("الفاصل بين المهام بالثواني (0 - 5): ")
            try:
                parsed = float(value)
                if 0 <= parsed <= 5:
                    settings["task_delay_seconds"] = parsed
            except (TypeError, ValueError):
                bad("قيمة غير صحيحة.")
        elif choice == "5":
            value = ask("ميعاد التشغيل اليومي (مثال 09:00): ")
            parsed = valid_time(value)
            if parsed:
                settings["daily_run_time"] = parsed
            else:
                bad("الميعاد مش مفهوم. اكتبه زي 09:00 أو 21:30.")
        elif choice == "6":
            value = ask("كلمة تأكيد السحب: ")
            if value:
                settings["confirm_word"] = value
        elif choice == "7":
            settings["color"] = not to_bool(settings.get("color"), True)
        elif choice == "8":
            settings["debug"] = not to_bool(settings.get("debug"), False)
        else:
            bad("اختيار غير صحيح.")
            time.sleep(1)
            continue
        save_settings(settings)
        apply_settings(settings)
        ok("اتحفظت الإعدادات.")


# ============================================================
# 11) السجل اليومي والتقارير
# ============================================================

def load_daily_log():
    data = read_json_file(DAILY_LOG_FILE, {})
    return data if isinstance(data, dict) else {}


def save_daily_log(data):
    return write_json_file(DAILY_LOG_FILE, data)


def phone_days(phone, log=None):
    """سجل الأيام لرقم معيّن، مع دعم الصيغة القديمة (تاريخ واحد)."""
    log = load_daily_log() if log is None else log
    entry = log.get(str(phone))
    if isinstance(entry, str):
        return {entry: {"collected_at": entry, "earned": 0, "success": 0,
                        "failed": 0, "mode": "قديم"}}
    if isinstance(entry, dict):
        days = entry.get("days")
        if isinstance(days, dict):
            return days
        return entry
    return {}


def already_collected_today(phone):
    if not phone:
        return False
    today = datetime.now().strftime("%Y-%m-%d")
    return today in phone_days(phone)


def record_daily(phone, record):
    """تسجيل نتيجة يوم في السجل اليومي."""
    if not phone:
        return False
    log = load_daily_log()
    today = datetime.now().strftime("%Y-%m-%d")
    days = phone_days(phone, log)
    days[today] = record
    log[str(phone)] = {"days": days}
    if not save_daily_log(log):
        warn("مش قادر أكتب السجل اليومي على الجهاز. النتيجة ظاهرة على الشاشة بس.")
        return False
    return True


def mark_collected_today(phone, record=None):
    """بيسجل إن التجميع حصل النهارده (بيمنع تكرار التجميع)."""
    payload = {"collected_at": datetime.now().isoformat(timespec="seconds"),
               "earned": 0, "success": 0, "failed": 0, "mode": "يدوي"}
    if isinstance(record, dict):
        payload.update(record)
    return record_daily(phone, payload)


def report_lines(api, settings, days_limit=30):
    """تقرير نصي: الرصيد، الشهر، والأيام اللي فاتت."""
    lines = []
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines.append("=" * 56)
    lines.append("تقرير %s - %s" % (APP_NAME, stamp))
    lines.append("التطوير: %s" % DEVELOPER_NAME)
    lines.append("=" * 56)

    balance = None
    try:
        balance = api.get_balance()
        lines.append("الرصيد الحالي: %d نقطة" % balance)
    except ApiError as exc:
        lines.append("الرصيد الحالي: غير متاح (%s)" % exc.message)

    limit = to_int(settings.get("monthly_limit"), MONTHLY_LIMIT)
    try:
        used, undated = api.monthly_units_used()
        lines.append("المسحوب هذا الشهر: %d وحدة من %d" % (used, limit))
        lines.append("المتبقي هذا الشهر: %d وحدة" % max(0, limit - used))
        if undated:
            lines.append("ملاحظة: %d عملية في السجل من غير تاريخ واضح، اتحسبت على الشهر الحالي." % undated)
    except ApiError as exc:
        lines.append("حد الشهر: غير متاح (%s)" % exc.message)

    days = phone_days(api.phone)
    lines.append("")
    if days:
        ordered = sorted(days.keys(), reverse=True)[:days_limit]
        total_earned = sum(to_int((days[d] or {}).get("earned"), 0) for d in days)
        total_days = len(days)
        lines.append("سجل التجميع (%d يوم مسجّل):" % total_days)
        lines.append("  التاريخ     | مكتسب | نجح | فشل | الحالة")
        lines.append("  " + "-" * 50)
        for day in ordered:
            entry = days[day] or {}
            lines.append("  %-10s | %5d | %4d | %4d | %s" % (
                day,
                to_int(entry.get("earned"), 0),
                to_int(entry.get("success"), 0),
                to_int(entry.get("failed"), 0),
                entry.get("mode") or "-",
            ))
        lines.append("  إجمالي النقاط المسجلة: %d" % total_earned)
    else:
        lines.append("مفيش سجل تجميع لسه. أول مرة تجمع فيها هيتكتب هنا.")

    lines.append("")
    lines.append("تنبيه: الأرقام اللي فوق من ردود الخادم وسجل الجهاز،")
    lines.append("والرقم النهائي الموثوق هو اللي في تطبيق Twist نفسه.")
    lines.append("=" * 56)
    return lines


def flow_report(api, settings):
    say("\nبجهز التقرير...", C.CYAN)
    lines = report_lines(api, settings)
    print()
    for line in lines:
        print(line)
    filename = "twist_report_%s.txt" % datetime.now().strftime("%Y-%m-%d_%H%M")
    path = os.path.join(STATE_DIR, filename)
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        ok("اتحفظ التقرير: %s" % path)
        say("افتحه بأي برنامج نصوص (Notepad) وشوفه في أي وقت.", C.CYAN)
    except OSError as exc:
        bad("مش قادر أحفظ التقرير: %s" % short_error(exc))


# ============================================================
# 12) التشغيل اليومي التلقائي
# ============================================================

TASK_NAME = "TwistMusicHelper"


def auto_log(message):
    """سطر في لوج التشغيل التلقائي، وطبع على الشاشة."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = "[%s] %s" % (stamp, message)
    print(line)
    try:
        with open(os.path.join(STATE_DIR, "twist_auto.log"), "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def auto_collect_once(api, settings, mode="تلقائي"):
    """تجميع واحد في وضع غير تفاعلي. بيرجّع كود خروج.

    قواعد الوضع التلقائي:
      - بيدخل بالجلسة المحفوظة بس. مفيش رمز تحقق ومفيش إدخال.
      - بيجمع مرة واحدة في اليوم، والحماية اليومية شغالة.
      - مفيش أي سحب في الوضع التلقائي أبداً.
    """
    if not api.has_auth():
        auto_log("مفيش جلسة محفوظة. سجّل دخول مرة واحدة من القائمة الأول.")
        return 2
    state = api.check_session()
    if state is False:
        auto_log("الجلسة انتهت. سجّل دخول مرة واحدة من القائمة.")
        return 2
    if already_collected_today(api.phone):
        auto_log("الرقم %s جمع مهامه النهارده بالفعل. مفيش حاجة هتتعمل." % mask_phone(api.phone))
        return 0

    try:
        before = api.get_balance()
    except ApiError as exc:
        auto_log("مش هجمع: %s" % exc.message)
        return 1

    auto_log("بدء التجميع التلقائي. الرصيد قبل: %d" % before)
    try:
        result = api.collect_tasks()
    except ApiError as exc:
        auto_log("فشل التجميع: %s" % exc.message)
        return 1

    after = before
    for _ in range(4):
        time.sleep(2)
        try:
            after = api.get_balance()
        except ApiError:
            break
        if after != before:
            break

    auto_log("نجح %d | فشل %d | مكتمل مسبقاً %d | تقديري +%d | الرصيد بعد %d"
             % (result["success"], result["failed"], result["skipped"], result["earned"], after))
    for note in result["notes"][:5]:
        auto_log("ملاحظة: %s" % note)
    if result.get("stopped"):
        auto_log("توقف: %s" % result["stopped"])

    if result["success"] > 0:
        record_daily(api.phone, {
            "collected_at": datetime.now().isoformat(timespec="seconds"),
            "earned": result["earned"],
            "success": result["success"],
            "failed": result["failed"],
            "balance_before": before,
            "balance_after": after,
            "mode": mode,
        })
    return 0


def seconds_until(hhmm):
    """ثواني لحد الميعاد الجاي (اليوم أو بكرة)."""
    parsed = valid_time(hhmm) or DEFAULT_SETTINGS["daily_run_time"]
    hour, minute = int(parsed[:2]), int(parsed[3:])
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return max(1, int((target - now).total_seconds()))


def daemon_loop(api, settings):
    """يفضل شغال ويجمع كل يوم في الميعاد المظبوط من الإعدادات."""
    run_at = settings.get("daily_run_time") or DEFAULT_SETTINGS["daily_run_time"]
    auto_log("الوضع المستمر شغال. الميعاد اليومي: %s. اقفل الشاشة دي بس مش البرنامج." % run_at)
    while True:
        wait = seconds_until(run_at)
        auto_log("التشغيل الجاي بعد %d ساعة و %d دقيقة." % (wait // 3600, (wait % 3600) // 60))
        while wait > 0:
            step = min(wait, 300)
            time.sleep(step)
            wait -= step
        auto_collect_once(api, settings, mode="مستمر")
        time.sleep(60)


def pythonw_path():
    exe = sys.executable or ""
    candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.name == "nt" and os.path.exists(candidate):
        return candidate
    return exe


def task_command():
    script = os.path.abspath(__file__ if "__file__" in globals() else sys.argv[0])
    return '"%s" "%s" --auto' % (pythonw_path(), script)


def install_daily_task(settings):
    """يضيف مهمة يومية في Windows Task Scheduler. بيرجّع (نجاح، رسالة)."""
    if os.name != "nt":
        return False, "الإضافة التلقائية للجدول متاحة على ويندوز بس. على نظام تاني استخدم --auto مع cron."
    run_at = valid_time(settings.get("daily_run_time"))
    if not run_at:
        return False, "ميعاد التشغيل في الإعدادات غير صحيح."
    command = [
        "schtasks", "/Create", "/TN", TASK_NAME,
        "/TR", task_command(), "/SC", "DAILY", "/ST", run_at, "/F",
    ]
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as exc:
        return False, "مش قادر أشغل schtasks: %s" % short_error(exc)
    output = (completed.stdout or b"").decode("utf-8", "replace").strip()
    if completed.returncode != 0:
        return False, "فشلت الإضافة: %s" % (output or ("كود %d" % completed.returncode))
    return True, "اتضافت مهمة يومية باسم %s الساعة %s." % (TASK_NAME, run_at)


def remove_daily_task():
    if os.name != "nt":
        return False, "مفيش مهمة مجدولة تتشال على النظام ده."
    try:
        completed = subprocess.run(
            ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
    except OSError as exc:
        return False, "مش قادر أشغل schtasks: %s" % short_error(exc)
    output = (completed.stdout or b"").decode("utf-8", "replace").strip()
    if completed.returncode != 0:
        return False, "مفيش مهمة بالاسم ده، أو مش قادر أشيلها: %s" % (output or "خطأ")
    return True, "اتشالت المهمة اليومية."


def task_status():
    if os.name != "nt":
        return False, "الجدولة التلقائية متاحة على ويندوز بس."
    try:
        completed = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
    except OSError as exc:
        return False, "مش قادر أشغل schtasks: %s" % short_error(exc)
    output = (completed.stdout or b"").decode("utf-8", "replace").strip()
    if completed.returncode != 0:
        return False, "مفيش مهمة مجدولة بالاسم %s." % TASK_NAME
    return True, output


def flow_auto_setup(settings):
    while True:
        clear_screen()
        banner()
        say("\nالتشغيل اليومي التلقائي", C.CYAN + C.B)
        say("  الميعاد الحالي في الإعدادات: %s" % settings.get("daily_run_time"))
        say("  الوضع التلقائي بيجمع المهام مرة واحدة في اليوم. مفيش أي سحب تلقائي.")
        state_ok, state_text = task_status()
        if state_ok:
            ok("المهمة المجدولة موجودة:")
            for line in state_text.splitlines()[:6]:
                say("    " + line)
        else:
            warn(state_text)
        say("")
        say("  1) إضافة / تحديث المهمة اليومية")
        say("  2) تشغيل التجميع التلقائي دلوقتي (مرة واحدة)")
        say("  3) شيل المهمة اليومية")
        say("  4) تشغيل مستمر من غير جدولة (يسيب الشاشة شغالة)")
        say("  0) رجوع")
        choice = ask("\nاختيارك: ")
        if choice in ("0", ""):
            return
        if choice == "1":
            done, message = install_daily_task(settings)
            (ok if done else bad)(message)
            pause()
        elif choice == "2":
            return "auto-once"
        elif choice == "3":
            done, message = remove_daily_task()
            (ok if done else bad)(message)
            pause()
        elif choice == "4":
            return "daemon"
        else:
            bad("اختيار غير صحيح.")
            time.sleep(1)


# ============================================================
# 13) التنقل والملخصات
# ============================================================

DRY_RUN = False
CONFIRM_WORD = "تأكيد"


def can_arrow_keys():
    if os.name != "nt":
        return False
    try:
        import msvcrt  # noqa: F401
    except ImportError:
        return False
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


def pick(options, prompt="اختيارك", default_index=0, allow_cancel=True, show_list=True):
    """قائمة بالأسهم على ويندوز، وبالأرقام لو الأسهم مش متاحة.

    بيرجّع رقم العنصر (يبدأ من 0) أو None لو المستخدم لغى.
    """
    if not options:
        return None

    if not can_arrow_keys():
        if show_list:
            for index, label in enumerate(options, 1):
                say("  %d) %s" % (index, label))
            if allow_cancel:
                say("  0) رجوع / إلغاء")
        choice = ask("\n%s: " % prompt)
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return int(choice) - 1
        return None

    import msvcrt
    index = max(0, min(default_index, len(options) - 1))
    if show_list:
        for position, label in enumerate(options, 1):
            say("  %d) %s" % (position, label))
    say("")

    def status_line():
        text = "\r  %s: %d) %s   (الأسهم ↑/↓ ثم Enter)" % (prompt, index + 1, options[index])
        sys.stdout.write(text + " " * 12)
        sys.stdout.flush()

    status_line()
    while True:
        char = msvcrt.getch()
        if char in (b"\r", b"\n"):
            sys.stdout.write("\n")
            return index
        if char == b"\x03":
            sys.stdout.write("\n")
            raise KeyboardInterrupt
        if char in (b"\x00", b"\xe0"):
            code = msvcrt.getch()
            if code == b"H":
                index = (index - 1) % len(options)
                status_line()
            elif code == b"P":
                index = (index + 1) % len(options)
                status_line()
        elif char.isdigit():
            picked = int(char)
            if 1 <= picked <= len(options):
                index = picked - 1
                status_line()


def summary_screen(api, settings, title, lines=None):
    """ملخص بعد كل عملية: الرصيد، الشهر، وحالة تجميع النهارده."""
    say("")
    say("-" * 56, C.CYAN)
    say(title, C.CYAN + C.B)
    for line in lines or []:
        say("  " + line)
    try:
        balance = api.get_balance()
        say("  الرصيد الحالي: %d نقطة" % balance, C.GREEN)
    except ApiError as exc:
        say("  الرصيد الحالي: غير متاح (%s)" % exc.message, C.YELLOW)
    try:
        used, _undated = api.monthly_units_used()
        limit = to_int(settings.get("monthly_limit"), MONTHLY_LIMIT)
        say("  الشهر: مسحوب %d من %d | متبقي %d وحدة" % (used, limit, max(0, limit - used)), C.CYAN)
    except ApiError:
        pass
    if api.phone:
        if already_collected_today(api.phone):
            say("  تجميع النهارده: تم", C.GREEN)
        else:
            say("  تجميع النهارده: لسه", C.YELLOW)
    say("-" * 56, C.CYAN)


MENU_ITEMS = (
    "عرض الرصيد والحد الشهري",
    "تجميع المهام اليومية",
    "سحب باقة (بالتأكيد فقط)",
    "التقرير والسجل اليومي",
    "التشغيل اليومي التلقائي",
    "الإعدادات",
    "تحميل تطبيق Twist Music",
    "تسجيل الخروج ومسح الجلسة",
    "خروج",
)


def main_menu_screen(settings, logged_in):
    clear_screen()
    banner()
    if UNICODE_OK:
        print(color("\n╭────────────────────────────────────────────╮", C.CYAN))
        for number, label in enumerate(MENU_ITEMS[:-1], 1):
            print(color("│  %d) " % number, C.YELLOW + C.B) + color(label, C.GREEN))
        print(color("│  0) ", C.YELLOW + C.B) + color(MENU_ITEMS[-1], C.RED))
        print(color("╰────────────────────────────────────────────╯", C.CYAN))
    else:
        for number, label in enumerate(MENU_ITEMS[:-1], 1):
            say("  %d) %s" % (number, label), C.GREEN)
        say("  0) %s" % MENU_ITEMS[-1], C.RED)
    state = "مسجّل دخول" if logged_in else "مش مسجّل دخول"
    mode = " | وضع التجربة (مفيش تنفيذ حقيقي)" if DRY_RUN else ""
    say("\n  %s v%s | %s | %s%s" % (APP_NAME, APP_VERSION, DEVELOPER_NAME, state, mode), C.MAGENTA)


# ============================================================
# 14) البرنامج الرئيسي
# ============================================================

def build_parser():
    parser = argparse.ArgumentParser(
        prog="twist_music_helper",
        description="Twist Music Helper - تطوير %s" % DEVELOPER_NAME
    )
    parser.add_argument("--debug", action="store_true", help="تسجيل الردود في ملف .twist_debug.log (من غير أي أسرار)")
    parser.add_argument("--no-color", action="store_true", help="إيقاف الألوان")
    parser.add_argument("--reset", action="store_true", help="مسح الجلسة المحفوظة والسجل اليومي ثم الخروج")
    parser.add_argument("--version", action="store_true", help="رقم الإصدار")
    parser.add_argument("--dry-run", action="store_true", help="وضع التجربة: يعرض اللي هيتعمل من غير ما ينفذ")
    parser.add_argument("--auto", action="store_true", help="تجميع واحد تلقائي بالجلسة المحفوظة (من غير أي سحب)")
    parser.add_argument("--daemon", action="store_true", help="يفضل شغال ويجمع كل يوم في الميعاد من الإعدادات")
    parser.add_argument("--install-task", action="store_true", help="إضافة مهمة يومية في Windows Task Scheduler")
    parser.add_argument("--remove-task", action="store_true", help="شيل المهمة اليومية من Windows Task Scheduler")
    parser.add_argument("--report", action="store_true", help="توليد تقرير وحفظه في ملف")
    parser.add_argument("--show-settings", action="store_true", help="عرض الإعدادات ومسار ملفاتها")
    return parser


def prepare_runtime(args, settings):
    """تطبيق الإعدادات وأي خيارات من سطر الأوامر."""
    global DRY_RUN, CONFIRM_WORD
    if args.no_color:
        settings["color"] = False
    if args.debug:
        settings["debug"] = True
    apply_settings(settings)
    CONFIRM_WORD = str(settings.get("confirm_word") or "تأكيد")
    DRY_RUN = bool(args.dry_run)


def print_settings(settings):
    say("ملف الإعدادات: %s" % SETTINGS_FILE)
    for key in sorted(settings.keys()):
        say("  %-22s : %s" % (key, settings[key]))
    say("الجلسة المحفوظة: %s" % SESSION_FILE)
    say("السجل اليومي    : %s" % DAILY_LOG_FILE)
    say("لوج التشخيص     : %s" % DEBUG_LOG_FILE)


def main(argv=None):
    global COLOR_ENABLED

    args = build_parser().parse_args(argv)
    setup_console()
    settings = load_settings()
    prepare_runtime(args, settings)
    COLOR_ENABLED = to_bool(settings.get("color"), True)

    if args.version:
        say("%s v%s | التطوير: %s" % (APP_NAME, APP_VERSION, DEVELOPER_NAME))
        return 0

    if args.show_settings:
        print_settings(settings)
        return 0

    if args.reset:
        if clear_session():
            ok("اتمسحت الجلسة المحفوظة والسجل اليومي.")
        else:
            say("مفيش ملفات محفوظة.")
        return 0

    if args.remove_task:
        done, message = remove_daily_task()
        (ok if done else bad)(message)
        return 0 if done else 1

    if args.install_task:
        done, message = install_daily_task(settings)
        (ok if done else bad)(message)
        return 0 if done else 1

    if not ensure_requests():
        return 1
    try:
        api = TwistMusicAPI()
    except ApiError as exc:
        bad(exc.message)
        return 1

    saved = load_session()
    if saved:
        api.apply_session(saved)

    if args.auto:
        return auto_collect_once(api, settings)

    if args.daemon:
        try:
            daemon_loop(api, settings)
        except KeyboardInterrupt:
            say("\nاتوقف الوضع المستمر.")
        return 0

    if args.report:
        if not api.has_auth():
            bad("التقرير محتاج جلسة. سجّل دخول مرة واحدة من القائمة.")
            return 2
        flow_report(api, settings)
        return 0

    logged_in = False
    if api.has_auth():
        if login_flow(api, try_saved=True):
            logged_in = True

    while True:
        main_menu_screen(settings, logged_in)
        say("")
        choice = pick(list(MENU_ITEMS), "اختيارك", show_list=False)

        if choice is None:
            continue

        if choice not in (6, 7, 8) and not logged_in:
            clear_screen()
            banner()
            if not login_flow(api):
                bad("تعذر تسجيل الدخول. جرب تاني من القائمة.")
                pause()
                continue
            logged_in = True

        if choice == 0:
            clear_screen()
            banner()
            flow_balance(api)
            pause()
        elif choice == 1:
            clear_screen()
            banner()
            flow_collect(api)
            summary_screen(api, settings, "ملخص التجميع")
            pause()
        elif choice == 2:
            clear_screen()
            banner()
            flow_redeem(api)
            summary_screen(api, settings, "ملخص السحب")
            pause()
        elif choice == 3:
            clear_screen()
            banner()
            flow_report(api, settings)
            pause()
        elif choice == 4:
            action = flow_auto_setup(settings)
            if action == "auto-once":
                auto_collect_once(api, settings, mode="تلقائي")
                pause()
            elif action == "daemon":
                try:
                    daemon_loop(api, settings)
                except KeyboardInterrupt:
                    say("\nاتوقف الوضع المستمر.")
                    pause()
        elif choice == 5:
            settings = settings_screen(settings)
            COLOR_ENABLED = to_bool(settings.get("color"), True)
            CONFIRM_WORD = str(settings.get("confirm_word") or "تأكيد")
        elif choice == 6:
            flow_open_app()
            pause()
        elif choice == 7:
            flow_logout(api)
            logged_in = False
            pause()
        elif choice == 8:
            say("إلى اللقاء. (%s)" % DEVELOPER_NAME, C.CYAN)
            break
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nتم الإيقاف.")
        sys.exit(130)
    except ApiError as exc:
        bad(exc.message)
        sys.exit(1)
    except Exception as exc:
        bad("حدث خطأ غير متوقع: %s" % short_error(exc))
        if DEBUG_MODE:
            import traceback
            traceback.print_exc()
        else:
            say("شغّل السكربت بـ --debug عشان تشوف التفاصيل.", C.YELLOW)
        sys.exit(1)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات «پشتیبان لولو» — @PoshtibanLuluBot

پنجره فرمان و گزارش مالک (فقط ماهان) برای نگهبانی از ربات «لولو خرخره»
(@KarVaZendegiBot). سلسله‌مراتب یک‌طرفه است: ماهان ← پشتیبان ← لولو.
پشتیبان فقط سرویس و فایل‌های داده لولو را کنترل می‌کند (وضعیت، ری‌استارت،
پشتیبان‌گیری و برگرداندن نسخه سالم)؛ توکن لولو را ندارد و هرگز آن را
نمی‌خواند، جای لولو پست نمی‌گذارد و از هیچ‌کس جز مالک دستور نمی‌گیرد —
حتی از خود لولو. لولو هیچ راهی برای دستور دادن به این ربات ندارد.

فقط کتابخانه استاندارد پایتون؛ long polling.
"""
import collections
import datetime
import hashlib
import hmac
import html
import json
import os
import re
import ssl
import subprocess
import tarfile
import threading
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BASE = os.path.dirname(os.path.abspath(__file__))
# چیدمان محلی قدیمی: پوشه karvazendegi در سطح بالا بود. روی رندر، هر دو ربات
# در یک پوشه و یک سرویس اجرا می‌شن و فایل‌های لولو همان‌جا کنار این فایل‌اند؛
# پس اگه پوشه جدا پیدا نشد، خود همین پوشه به‌عنوان پوشه لولو استفاده می‌شه.
_LULU_LOCAL = os.path.normpath(os.path.join(BASE, "..", "karvazendegi"))
LULU = _LULU_LOCAL if os.path.isdir(_LULU_LOCAL) else BASE

# تنظیمات از متغیرهای محیطی خوانده می‌شن (رندر فایل .env ندارد و توکن این
# ربات در متغیر POSHTIBAN_TOKEN است؛ BOT_TOKEN مال لولوست). فقط برای اجرای
# محلی: اگه POSHTIBAN_TOKEN در محیط نبود، از فایل .env کنار همین فایل خوانده
# می‌شه — و از آن فایل فقط کلید POSHTIBAN_TOKEN گرفته می‌شه.
ENV = dict(os.environ)
if "POSHTIBAN_TOKEN" not in ENV:
    _env_path = os.path.join(BASE, ".env")
    if os.path.exists(_env_path):
        with open(_env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    if k.strip() == "POSHTIBAN_TOKEN":
                        ENV["POSHTIBAN_TOKEN"] = v.strip()

TOKEN = ENV["POSHTIBAN_TOKEN"].strip()
API = f"https://api.telegram.org/bot{TOKEN}/"
BERLIN = ZoneInfo("Europe/Berlin")

# فایل‌های داده خود پشتیبان پیشوند poshtiban_ دارن تا در پوشه مشترک با
# فایل‌های لولو (settings.json / state.json خودش) قاطی نشن.
SETTINGS_F = os.path.join(BASE, "poshtiban_settings.json")
STATE_F = os.path.join(BASE, "poshtiban_state.json")

# ——— فایل‌ها و سرویس لولو (فقط خواندن + مسیرهای کنترلی مشخص) ———
LULU_SERVICE = "karvazendegi-bot"
LULU_BOT_LOG = os.path.join(LULU, "bot.log")
LULU_HEALTH_LOG = os.path.join(LULU, "health.log")
LULU_PUBLISHED_F = os.path.join(LULU, "published.json")
LULU_PENDING_F = os.path.join(LULU, "pending.json")
LULU_SETTINGS_F = os.path.join(LULU, "settings.json")
LULU_BACKUP_SH = os.path.join(LULU, "backup.sh")
LULU_BACKUPS_DIR = os.path.join(LULU, "backups")
# فایل‌های داده‌ای که /restore مجاز است از نسخه پشتیبان برگرداند (فقط همین‌ها).
RESTORE_FILES = {"settings.json", "state.json", "pending.json",
                 "published.json", "users.json"}

# ——— موج ناگهانی انتشار (وظیفه امنیتی پشتیبان، طبق مشخصات) ———
SPIKE_WINDOW_SEC = 600      # پنجره ۱۰ دقیقه‌ای
SPIKE_LIMIT = 15            # این تعداد انتشار در پنجره = حمله اسپم احتمالی
SPIKE_CHECK_SEC = 60        # فاصله چک‌کردن موج


# ——— ابزارهای پایه فایل و API ———
def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _ssl_ctx():
    cafile = os.environ.get("SSL_CERT_FILE")
    if cafile and os.path.exists(cafile):
        return ssl.create_default_context(cafile=cafile)
    return None


def api(method, **params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(API + method, data=data)
    with urllib.request.urlopen(req, timeout=60, context=_ssl_ctx()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send(chat_id, text, markup=None):
    params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if markup:
        params["reply_markup"] = json.dumps(markup)
    try:
        return api("sendMessage", **params)
    except Exception as e:
        print("send error:", e, flush=True)
        return None


def esc(x):
    return html.escape(str(x if x is not None else ""))


def run_cmd(args, timeout=60):
    """تنها مسیر اجرای فرمان‌های سیستمی؛ در تست‌ها mock می‌شود."""
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


# ——— تنظیمات و مالک ———
def load_settings():
    s = load(SETTINGS_F, {})
    if not isinstance(s, dict):
        s = {}
    s.setdefault("owner_id", None)
    return s


def save_settings(s):
    save(SETTINGS_F, s)


def is_owner(user_id):
    oid = load_settings().get("owner_id")
    if oid is None or user_id is None:
        return False
    try:
        return int(oid) == int(user_id)
    except Exception:
        return False


def owner_chat_id():
    return load_settings().get("owner_id")


# ——— دیوار ۱: قفل هویت در برابر ربات‌ها و فرستنده‌های ناشناس ———
# همه مسیرهای این ربات فقط وقتی باز می‌شن که فرستنده انسان واقعیِ مالک
# باشه. اگه فرستنده ربات باشه (is_bot) یا پیام از طرف یک چت/کانال اومده
# باشه (sender_chat)، درخواست کاملاً بی‌جواب رد می‌شه؛ حتی اگه آیدی عددی
# همون آیدی مالک به نظر برسه — چون آیدی به‌تنهایی کافی نیست.
def sender_is_human(sender):
    return bool(sender) and not sender.get("is_bot") and sender.get("id") is not None


def is_owner_sender(sender, msg=None):
    """چک سخت‌گیرانه مالک: انسان واقعی + آیدی مالک."""
    if not sender_is_human(sender):
        return False
    if msg is not None and msg.get("sender_chat"):
        return False
    return is_owner(sender["id"])


# ——— دیوار ۲: ضدسیل و اسپم (محدودیت نرخ هر کاربر عادی) ———
# هر کاربر عادی (مالک مستثناست) در هر دقیقه حداکثر ۱۵ رویداد می‌تونه
# بفرسته؛ بیشتر از اون → ۱۰ دقیقه کاملاً نادیده گرفته می‌شه و رویداد در
# bot.log ثبت می‌شه. شمارنده‌ها فقط در حافظه‌ان (پنجره لغزان).
FLOOD_LIMIT = 15         # حداکثر رویداد در پنجره برای هر کاربر عادی
FLOOD_WINDOW = 60        # طول پنجره لغزان (ثانیه)
FLOOD_IGNORE_SEC = 600   # مدت نادیده‌گرفتن بعد از سیل (۱۰ دقیقه)
_flood_events = {}       # user_id -> deque[timestamp]
_flood_ignored = {}      # user_id -> ignore-until timestamp


def flood_blocked(user_id):
    """True یعنی این کاربر همین حالا باید کاملاً نادیده گرفته شود.
    هر فراخوانی خودش یک رویداد حساب می‌شود (به‌جز وقتی کاربر در دوره
    نادیده‌گرفتن است یا مالک است)."""
    if user_id is None:
        return False
    try:
        uid = int(user_id)
    except Exception:
        return False
    if is_owner(uid):
        return False
    now = time.time()
    until = _flood_ignored.get(uid, 0)
    if until > now:
        return True
    if until:
        _flood_ignored.pop(uid, None)
        _flood_events.pop(uid, None)
    dq = _flood_events.setdefault(uid, collections.deque())
    while dq and now - dq[0] > FLOOD_WINDOW:
        dq.popleft()
    dq.append(now)
    if len(dq) > FLOOD_LIMIT:
        _flood_ignored[uid] = now + FLOOD_IGNORE_SEC
        _flood_events.pop(uid, None)
        print(f"FLOOD: user {uid} ignored for {FLOOD_IGNORE_SEC // 60} minutes "
              f"(>{FLOOD_LIMIT} events in {FLOOD_WINDOW}s)", flush=True)
        return True
    return False


# ——— دیوار ۳ (در این ربات): رمز دومرحله‌ای (PIN) مالک ———
# فقط هش نمک‌دار (PBKDF2) در settings.json ذخیره می‌شه؛ متن خام PIN هیچ‌جا
# نمی‌مونه و Muse آن را نمی‌بینه. کارهای حساس (/restart، /backup،
# /restore) بدون PIN درست یا نشست باز انجام نمی‌شن.
PIN_SESSION_SECONDS = 30 * 60   # نشست امن بعد از وارد کردن PIN درست
PIN_LOCK_SECONDS = 15 * 60      # قفل بعد از ۳ تلاش غلط پی‌درپی
PIN_MAX_FAILS = 3
PIN_ITERATIONS = 120_000


def _pin_norm(pin):
    if pin is None:
        return ""
    t = str(pin).strip()
    # ارقام فارسی و عربی هم پذیرفته می‌شن.
    t = t.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    return t


def pin_valid_format(pin):
    return bool(re.fullmatch(r"\d{4,6}", _pin_norm(pin)))


def pin_is_set(s=None):
    if s is None:
        s = load_settings()
    rec = s.get("pin")
    return isinstance(rec, dict) and bool(rec.get("hash")) and bool(rec.get("salt"))


def _pin_digest(pin, salt_hex, iterations):
    return hashlib.pbkdf2_hmac("sha256", _pin_norm(pin).encode("utf-8"),
                               bytes.fromhex(salt_hex), int(iterations)).hex()


def pin_store(pin):
    """ذخیره PIN تازه: فقط salt + هش؛ تلاش‌ها و قفل و نشست هم صفر می‌شن."""
    import secrets
    s = load_settings()
    salt = secrets.token_hex(16)
    s["pin"] = {"salt": salt, "iter": PIN_ITERATIONS,
                "hash": _pin_digest(pin, salt, PIN_ITERATIONS)}
    s["pin_fails"] = 0
    s["pin_lock_until"] = 0
    s["pin_session_until"] = 0
    save_settings(s)


def pin_verify(pin):
    """بررسی PIN؛ خروجی: ok / wrong / locked / noset.
    تلاش غلط شمرده می‌شه و بعد از ۳ غلط پی‌درپی، ۱۵ دقیقه قفل اعمال
    می‌شه و در مدت قفل حتی PIN درست هم قبول نیست."""
    s = load_settings()
    if not pin_is_set(s):
        return "noset"
    now = int(time.time())
    if now < int(s.get("pin_lock_until") or 0):
        return "locked"
    rec = s["pin"]
    digest = _pin_digest(pin, rec["salt"], rec.get("iter") or PIN_ITERATIONS)
    if hmac.compare_digest(digest, rec["hash"]):
        if s.get("pin_fails"):
            s["pin_fails"] = 0
            save_settings(s)
        return "ok"
    fails = int(s.get("pin_fails") or 0) + 1
    s["pin_fails"] = fails
    print(f"PIN: wrong attempt ({fails}/{PIN_MAX_FAILS})", flush=True)
    if fails >= PIN_MAX_FAILS:
        s["pin_fails"] = 0
        s["pin_lock_until"] = now + PIN_LOCK_SECONDS
        s["pin_session_until"] = 0
        print("PIN: locked for 15 minutes after repeated wrong attempts", flush=True)
        save_settings(s)
        return "locked"
    save_settings(s)
    return "wrong"


def pin_session_open(s=None):
    if s is None:
        s = load_settings()
    return int(time.time()) < int(s.get("pin_session_until") or 0)


def pin_open_session():
    s = load_settings()
    s["pin_fails"] = 0
    s["pin_session_until"] = int(time.time()) + PIN_SESSION_SECONDS
    save_settings(s)
    print("PIN: correct; 30-minute session opened", flush=True)


def pin_lock_remaining():
    return max(0, int(load_settings().get("pin_lock_until") or 0) - int(time.time()))


# ——— نجات دوطرفه رمز: ساخت رمز تازه برای لولو از داخل پشتیبان ———
# اگه ماهان رمز لولو رو فراموش کنه، از همین‌جا — بعد از وارد کردن رمز
# خود پشتیبان — می‌تونه برای لولو رمز تازه بسازه. رمز تازه دقیقاً با
# طرح خود لولو (PBKDF2-HMAC-SHA256، نمک ۱۶ بایتی، ۱۲۰٬۰۰۰ دور؛ همان
# _pin_digest و PIN_ITERATIONS مشترک هر دو ربات) هش و در settings.json
# لولو نوشته می‌شه و قفل/تلاش/نشست لولو صفر می‌شن. PIN خام هیچ‌جا
# ذخیره یا لاگ نمی‌شه؛ فقط رویداد نجات (بدون PIN) در لاگ هر دو ربات
# ثبت می‌شه. آیینه همین کار در لولو با /resetposhtiban هست.
def _append_log_line(path, line):
    """افزودن یک خط رویداد به لاگ ربات دیگر (بدون هیچ داده حساسی)."""
    try:
        ts = datetime.datetime.now(BERLIN).strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{ts} {line}\n")
    except Exception:
        pass


def lulu_pin_store(pin):
    """نوشتن PIN تازه لولو در settings.json لولو، با طرح خود لولو."""
    import secrets
    s = load(LULU_SETTINGS_F, {})
    if not isinstance(s, dict):
        s = {}
    salt = secrets.token_hex(16)
    s["pin"] = {"salt": salt, "iter": PIN_ITERATIONS,
                "hash": _pin_digest(pin, salt, PIN_ITERATIONS)}
    s["pin_fails"] = 0
    s["pin_lock_until"] = 0
    s["pin_session_until"] = 0
    save(LULU_SETTINGS_F, s)


def start_rescue_flow(state, chat_id):
    """شروع جریان نجات: گرفتن PIN تازه لولو از مالک."""
    state["rescue_flow"] = {"chat_id": chat_id}
    send(chat_id, "🆘 حالا یه رمز (PIN) تازه برای <b>لولو خرخره</b> انتخاب کن و بفرست (چهار تا شش رقم):\n"
                  "این رمز جای رمز قبلی لولو رو می‌گیره و قفل لولو هم باز می‌شه.")


def handle_rescue_flow(state, msg, text):
    """متن مالک در جریان نجات: اعتبارسنجی قالب و نوشتن رمز تازه لولو."""
    chat_id = msg["chat"]["id"]
    if not text or text.lstrip().startswith("/"):
        send(chat_id, "🔐 رمز تازه لولو رو به‌صورت متن بفرست:")
        return
    if not pin_valid_format(text):
        send(chat_id, "❌ رمز باید چهار تا شش رقم باشه. دوباره بفرست:")
        return
    lulu_pin_store(text)
    state.pop("rescue_flow", None)
    print("RESCUE: lulu PIN reset by owner via poshtiban", flush=True)
    _append_log_line(LULU_BOT_LOG, "RESCUE: PIN reset by owner via Poshtiban (cross-rescue)")
    send(chat_id, "✅ رمز تازه <b>لولو خرخره</b> ساخته شد. 🐸\n"
                  "از این به بعد کارهای حساس لولو فقط با همین رمز تازه انجام می‌شن و قفل قبلی لولو هم پاک شد.")


def pin_gate_rescue(state, chat_id):
    """دروازه PIN پشتیبان برای /resetlulu؛ مثل pin_gate_action با این فرق
    که بعد از باز شدن نشست، به‌جای اجرای فوری، جریان نجات شروع می‌شه.
    اگه PIN پشتیبان تنظیم نشده باشد، جریان با یک یادآوری یک‌باره شروع
    می‌شه (مثل بقیه کارهای این ربات)."""
    s = load_settings()
    if not pin_is_set(s):
        if not s.get("pin_reminded"):
            s["pin_reminded"] = True
            save_settings(s)
            send(chat_id, "🔐 <b>یادآوری امنیتی:</b> برای محافظت از فرمان‌های حساس پشتیبان، با دستور /setpin یه رمز دومرحله‌ای (PIN) بذار؛ از اون به بعد /restart و /backup و /restore و /resetlulu بدون رمز انجام نمی‌شن.")
        start_rescue_flow(state, chat_id)
        return
    if pin_session_open(s):
        start_rescue_flow(state, chat_id)
        return
    left = pin_lock_remaining()
    if left > 0:
        send(chat_id, f"🔒 به‌خاطر چند بار وارد کردن رمز اشتباه، بخش حساس {left // 60 + 1} دقیقه قفله. بعداً دوباره امتحان کن.")
        return
    state["pin_pending"] = {"action": "resetlulu", "chat_id": chat_id}
    send(chat_id, "🔐 برای «ساخت رمز تازه برای لولو»، رمز دومرحله‌ای (PIN) پشتیبان رو بفرست:")


# ——— خواندن وضعیت لولو (فقط خواندن) ———
def lulu_service_active():
    try:
        out = run_cmd(["systemctl", "is-active", LULU_SERVICE], timeout=15)
        return (out.stdout or "").strip() == "active"
    except Exception:
        return False


def lulu_counts():
    """عددهای واقعی از فایل‌های لولو: منتشرشده امروز، کل منتشرشده، صف."""
    published = load(LULU_PUBLISHED_F, [])
    pending = load(LULU_PENDING_F, [])
    if not isinstance(published, list):
        published = []
    if not isinstance(pending, list):
        pending = []
    today = datetime.datetime.now(BERLIN).date().isoformat()
    n_today = 0
    for p in published:
        try:
            d = datetime.datetime.fromtimestamp(int(p.get("ts") or 0), BERLIN).date().isoformat()
        except Exception:
            continue
        if d == today:
            n_today += 1
    return n_today, len(published), len(pending)


def lulu_log_tail(n=5):
    """آخرین خطوط لاگ لولو برای نمایش در /status (کوتاه و پاک‌سازی‌شده)."""
    try:
        with open(LULU_BOT_LOG, encoding="utf-8", errors="replace") as f:
            lines = [ln.rstrip() for ln in f if ln.strip()]
    except OSError:
        return []
    return [ln[-300:] for ln in lines[-n:]]


def lulu_interventions_24h():
    """تعداد مداخله (ری‌استارت) نگهبان در ۲۴ ساعت گذشته، از health.log لولو."""
    try:
        cutoff = datetime.datetime.now(BERLIN) - datetime.timedelta(hours=24)
        n = 0
        with open(LULU_HEALTH_LOG, encoding="utf-8") as f:
            for line in f:
                if " RESTART" not in line:
                    continue
                try:
                    ts = datetime.datetime.fromisoformat(line.split(" ", 1)[0])
                except ValueError:
                    continue
                if ts >= cutoff:
                    n += 1
        return n
    except OSError:
        return 0


def build_status():
    active = lulu_service_active()
    n_today, n_total, n_pending = lulu_counts()
    lines = ["🐸 <b>وضعیت لولو خرخره</b>\n"]
    lines.append("🟢 سرویس لولو: <b>زنده و در حال اجرا</b>" if active
                 else "🔴 سرویس لولو: <b>خوابیده است!</b>")
    lines.append(f"📅 آگهی منتشرشده امروز: <b>{n_today}</b>")
    lines.append(f"📰 کل آگهی‌های منتشرشده: <b>{n_total}</b>")
    lines.append(f"🕐 آگهی در صف انتظار: <b>{n_pending}</b>")
    tail = lulu_log_tail(5)
    if tail:
        lines.append("\n📜 <b>آخرین خطوط لاگ لولو:</b>")
        lines.append("<pre>" + esc("\n".join(tail)) + "</pre>")
    if not active:
        lines.append("\n⚠️ اگه لولو هنگ کرده، با /restart درستش کن (رمز می‌خواد).")
    return "\n".join(lines)


def build_report():
    """همان گزارش سلامت روزانه لولو که نگهبان هر روز ۰۹:۰۰ می‌فرستد."""
    n_today, n_total, n_pending = lulu_counts()
    alive = lulu_service_active()
    interventions = lulu_interventions_24h()
    status = "✅ لولو زنده و سالمه." if alive else "⚠️ لولو الان در دسترس نیست!"
    return (
        "🌞 گزارش روزانه لولو خرخره\n\n"
        f"{status}\n"
        f"📅 آگهی‌های منتشرشده امروز: {n_today}\n"
        f"📰 کل آگهی‌های منتشرشده: {n_total}\n"
        f"🕐 در صف انتظار: {n_pending}\n"
        f"🔧 مداخله نگهبان در ۲۴ ساعت گذشته: {interventions} بار"
    )


# ——— کارهای کنترلی روی لولو (فقط با PIN؛ از دروازه PIN صدا زده می‌شن) ———
def do_restart():
    """ری‌استارت سرویس لولو و بررسی زنده‌شدن دوباره‌اش."""
    try:
        out = run_cmd(["systemctl", "restart", LULU_SERVICE], timeout=90)
        ok = out.returncode == 0
    except Exception as e:
        print("restart error:", e, flush=True)
        return "❌ ری‌استارت لولو انجام نشد؛ خطای سیستمی پیش اومد و توی لاگ ثبت شد."
    time.sleep(3)
    if ok and lulu_service_active():
        print("CONTROL: lulu service restarted by owner via poshtiban", flush=True)
        return "✅ لولو ری‌استارت شد و الان زنده و در حال اجراست. 🐸"
    return "⚠️ فرمان ری‌استارت فرستاده شد ولی سرویس لولو هنوز بالا نیومده؛ نگهبان سرور هم داره پیگیری می‌کنه."


def _latest_backup():
    try:
        files = [f for f in os.listdir(LULU_BACKUPS_DIR)
                 if f.startswith("backup-") and f.endswith(".tar.gz")]
    except OSError:
        return None
    if not files:
        return None
    files.sort()
    return os.path.join(LULU_BACKUPS_DIR, files[-1])


def do_backup():
    """اجرای backup.sh لولو: ساخت یک نسخه پشتیبان تاریخ‌دار تازه."""
    try:
        out = run_cmd(["bash", LULU_BACKUP_SH], timeout=120)
        ok = out.returncode == 0
        out_txt = ((out.stdout or "") + (out.stderr or "")).strip()
    except Exception as e:
        print("backup error:", e, flush=True)
        return "❌ پشتیبان‌گیری انجام نشد؛ خطای سیستمی پیش اومد و توی لاگ ثبت شد."
    if ok:
        print("CONTROL: lulu backup taken by owner via poshtiban", flush=True)
        name = ""
        m = re.search(r"backup-\S+\.tar\.gz", out_txt)
        if m:
            name = m.group(0)
        msg = "✅ پشتیبان تازه از داده‌های لولو گرفته شد. 🐸"
        if name:
            msg += f"\n📦 فایل: <code>{esc(name)}</code>"
        return msg
    print("backup failed:", out_txt[:300], flush=True)
    return "❌ پشتیبان‌گیری ناموفق بود؛ نگهبان روزانه همچنان سر جاشه و خطا توی لاگ ثبت شد."


def do_restore():
    """برگرداندن آخرین نسخه سالم: اول از وضعیت فعلی یک پشتیبان احتیاطی
    گرفته می‌شه، بعد فقط فایل‌های داده مجاز از آخرین نسخه برگردونده و
    سرویس لولو ری‌استارت می‌شه."""
    src = _latest_backup()
    if not src:
        return "⚠️ هیچ نسخه پشتیبانی برای برگردوندن پیدا نشد."
    # پشتیبان احتیاطی از وضعیت فعلی، تا برگشت همیشه ممکن باشد.
    try:
        run_cmd(["bash", LULU_BACKUP_SH], timeout=120)
    except Exception:
        pass
    try:
        with tarfile.open(src, "r:gz") as tf:
            members = [m for m in tf.getmembers()
                       if os.path.basename(m.name) in RESTORE_FILES and m.isfile()]
            if not members:
                return "⚠️ داخل آخرین نسخه پشتیبان، فایل داده‌ای برای برگردوندن نبود."
            for m in members:
                m.name = os.path.basename(m.name)
                tf.extract(m, LULU)
    except Exception as e:
        print("restore error:", e, flush=True)
        return "❌ برگردوندن نسخه سالم ناموفق بود؛ خطا توی لاگ ثبت شد."
    print(f"CONTROL: lulu restored from {os.path.basename(src)} by owner via poshtiban", flush=True)
    try:
        run_cmd(["systemctl", "restart", LULU_SERVICE], timeout=90)
    except Exception:
        pass
    time.sleep(3)
    alive = lulu_service_active()
    msg = (f"✅ داده‌های لولو از نسخه <code>{esc(os.path.basename(src))}</code> برگردونده شد. 🐸\n"
           "قبلش هم از وضعیت قبلی یک پشتیبان احتیاطی گرفته شد.")
    msg += "\n🟢 سرویس لولو الان زنده است." if alive else "\n⚠️ ولی سرویس لولو هنوز بالا نیومده؛ نگهبان داره پیگیری می‌کنه."
    return msg


ACTIONS = {
    "restart": ("ری‌استارت لولو", do_restart),
    "backup": ("پشتیبان‌گیری از لولو", do_backup),
    "restore": ("برگردوندن آخرین نسخه سالم لولو", do_restore),
}


# ——— دروازه PIN برای کارهای حساس ———
def pin_gate_action(state, chat_id, action):
    """True یعنی کار همین حالا انجام شود.
    اگه PIN تنظیم شده ولی نشست باز نیست، کار نگه داشته می‌شه (pin_pending
    در state) و از مالک خواسته می‌شه PIN رو بفرسته. اگه PIN هنوز تنظیم
    نشده، کار انجام می‌شه و فقط یک بار یادآوری /setpin می‌ره."""
    s = load_settings()
    label = ACTIONS[action][0]
    if not pin_is_set(s):
        if not s.get("pin_reminded"):
            s["pin_reminded"] = True
            save_settings(s)
            send(chat_id, "🔐 <b>یادآوری امنیتی:</b> برای محافظت از فرمان‌های حساس پشتیبان، با دستور /setpin یه رمز دومرحله‌ای (PIN) بذار؛ از اون به بعد /restart و /backup و /restore بدون رمز انجام نمی‌شن.")
        return True
    if pin_session_open(s):
        return True
    left = pin_lock_remaining()
    if left > 0:
        send(chat_id, f"🔒 به‌خاطر چند بار وارد کردن رمز اشتباه، بخش حساس {left // 60 + 1} دقیقه قفله. بعداً دوباره امتحان کن.")
        return False
    state["pin_pending"] = {"action": action, "chat_id": chat_id}
    send(chat_id, f"🔐 برای «{esc(label)}»، رمز دومرحله‌ای (PIN) رو بفرست:")
    return False


def run_action(chat_id, action):
    send(chat_id, ACTIONS[action][1]())


def handle_pin_pending(state, msg, text):
    """متن مالک وقتی یه کار حساس منتظر PINه: بررسی رمز و انجام همون کار."""
    chat_id = msg["chat"]["id"]
    pend = state.get("pin_pending") or {}
    action = pend.get("action")
    if not text or text.lstrip().startswith("/"):
        send(chat_id, "🔐 رمز (PIN) رو به‌صورت متن بفرست:")
        return
    status = pin_verify(text)
    if status == "locked":
        state.pop("pin_pending", None)
        left = pin_lock_remaining()
        send(chat_id, f"🔒 رمزها اشتباه بودن و بخش حساس {left // 60 + 1} دقیقه قفل شد. بعد از تموم‌شدن قفل، دوباره دستور رو بفرست.")
        return
    if status == "wrong":
        left_tries = PIN_MAX_FAILS - int(load_settings().get("pin_fails") or 0)
        send(chat_id, f"❌ رمز اشتباه بود؛ {left_tries} فرصت دیگه مونده. دوباره PIN رو بفرست:")
        return
    if status == "noset":
        state.pop("pin_pending", None)
        send(chat_id, "🔐 هنوز رمزی تنظیم نشده؛ با /setpin اول رمزت رو بساز.")
        return
    pin_open_session()
    state.pop("pin_pending", None)
    send(chat_id, "✅ رمز درسته؛ نشست امن ۳۰ دقیقه‌ای باز شد.")
    if action == "resetlulu":
        start_rescue_flow(state, chat_id)
        return
    if action in ACTIONS:
        run_action(chat_id, action)


def start_setpin(state, chat_id):
    """شروع /setpin: بار اول مستقیم رمز تازه؛ برای تغییر، اول رمز فعلی."""
    s = load_settings()
    if pin_is_set(s):
        left = pin_lock_remaining()
        if left > 0:
            send(chat_id, f"🔒 بخش رمز {left // 60 + 1} دقیقه قفله؛ بعداً دوباره /setpin بزن.")
            return
        state["pin_flow"] = {"stage": "current", "chat_id": chat_id}
        send(chat_id, "🔐 برای عوض‌کردن رمز، اول PIN فعلی رو بفرست:")
    else:
        state["pin_flow"] = {"stage": "new", "chat_id": chat_id}
        send(chat_id, "🔐 یه رمز (PIN) چهار تا شش رقمی انتخاب کن و بفرست:\n(این رمز برای فرمان‌های حساس پشتیبانه؛ یه جای امن یادداشتش کن.)")


def handle_pin_flow(state, msg, text):
    """متن مالک در جریان /setpin (تنظیم یا تغییر رمز)."""
    chat_id = msg["chat"]["id"]
    flow = state.get("pin_flow") or {}
    if not text or text.lstrip().startswith("/"):
        send(chat_id, "🔐 رمز (PIN) رو به‌صورت متن بفرست:")
        return
    if flow.get("stage") == "current":
        status = pin_verify(text)
        if status == "ok":
            state["pin_flow"] = {"stage": "new", "chat_id": chat_id}
            send(chat_id, "✅ درسته. حالا PIN تازه (چهار تا شش رقم) رو بفرست:")
            return
        state.pop("pin_flow", None)
        if status == "locked":
            left = pin_lock_remaining()
            send(chat_id, f"🔒 رمز اشتباه بود و بخش رمز {left // 60 + 1} دقیقه قفل شد.")
        else:
            send(chat_id, "❌ رمز فعلی اشتباه بود؛ تغییر رمز لغو شد. با /setpin دوباره شروع کن.")
        return
    if not pin_valid_format(text):
        send(chat_id, "❌ رمز باید چهار تا شش رقم باشه. دوباره بفرست:")
        return
    pin_store(text)
    state.pop("pin_flow", None)
    print("PIN: set/changed by owner", flush=True)
    send(chat_id, "✅ رمز دومرحله‌ای (PIN) پشتیبان تنظیم شد. از این به بعد /restart و /backup و /restore فقط با همین رمز انجام می‌شن. 🔐")


# ——— پایش موج ناگهانی انتشار (حمله اسپم احتمالی) ———
def check_spike(state):
    """اگه در ۱۰ دقیقه گذشته موج غیرعادی انتشار دیده بشه (نشانه حمله
    اسپم)، انتشار خودکار لولو موقتاً خاموش می‌شه و همان لحظه به مالک
    خبر می‌رسه. برای هر موج فقط یک بار عمل می‌کنه."""
    published = load(LULU_PUBLISHED_F, [])
    if not isinstance(published, list):
        return
    now = time.time()
    recent = 0
    for p in published:
        try:
            ts = int(p.get("ts") or 0)
        except Exception:
            continue
        if now - ts <= SPIKE_WINDOW_SEC:
            recent += 1
    if recent >= SPIKE_LIMIT:
        if not state.get("spike_active"):
            state["spike_active"] = True
            try:
                s = load(LULU_SETTINGS_F, {})
                if isinstance(s, dict) and s.get("auto_publish"):
                    s["auto_publish"] = False
                    save(LULU_SETTINGS_F, s)
            except Exception as e:
                print("spike: cannot disable auto_publish:", e, flush=True)
            print(f"SPIKE: {recent} ads in {SPIKE_WINDOW_SEC}s; auto_publish disabled", flush=True)
            oid = owner_chat_id()
            if oid:
                send(oid, f"🚨 <b>هشدار امنیتی:</b> در ۱۰ دقیقه گذشته {recent} آگهی پشت سر هم منتشر شده؛ شبیه موج اسپمه.\n"
                          "انتشار خودکار لولو رو موقتاً خاموش کردم. لاگ لولو رو ببین؛ اگه همه‌چیز عادی بود، از پنل لولو (/panel) دوباره روشنش کن.")
    else:
        state["spike_active"] = False


# ——— گفت‌وگوی ساده فارسی با مالک (مثل لولو) ———
def chat_norm(t):
    """نرمال‌سازی متن برای تطبیق قصد: یکدست‌کردن حروف عربی، نیم‌فاصله و نشانه‌ها."""
    t = (t or "").lower()
    t = t.replace("ي", "ی").replace("ك", "ک")
    t = t.replace("أ", "ا").replace("إ", "ا").replace("ؤ", "و")
    t = re.sub(r"[ً-ٰٓ]", "", t)  # اعراب و تنوین
    t = t.replace("‌", " ").replace("ـ", "")
    t = re.sub(r"[؟?!.,،؛:«»\"'()…/\\]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def owner_chat_reply(raw_text):
    """جواب گفت‌وگویی پشتیبان به متن آزاد مالک؛ کوتاه، گرم و بر پایه داده واقعی."""
    t = chat_norm(raw_text)
    padded = f" {t} "

    def has(*words):
        return any(w in t for w in words)

    if has("خداحافظ", "خدانگهدار", "بای بای", "فعلا") or " بای " in padded:
        return "خداحافظ ماهان جان 👋🐸 من اینجام و حواسم به لولو هست."
    if has("چی کار می تونی", "چیکار می تونی", "چه کار می تونی", "چی کار میتونی",
           "چه کاری می تونی", "چی بلدی", "راهنما", "کمک"):
        return ("من پشتیبان لولوام 🐸 این کارها رو بلدم:\n"
                "📊 /status — وضعیت زنده لولو، لاگ و آمار آگهی‌ها\n"
                "🔄 /restart — ری‌استارت لولو (با رمز PIN)\n"
                "💾 /backup — پشتیبان‌گیری فوری از داده‌های لولو (با رمز PIN)\n"
                "⏪ /restore — برگردوندن آخرین نسخه سالم لولو (با رمز PIN)\n"
                "🌞 /report — گزارش سلامت روزانه لولو\n"
                "🔐 /setpin — تنظیم رمز دومرحله‌ای\n"
                "🆘 /resetlulu — اگه رمز لولو رو فراموش کردی، از اینجا براش رمز تازه بساز (با رمز پشتیبان)\n"
                "و خودم هم همیشه حواسم به لولو هست؛ هنگ کنه یا موج اسپم بیاد، همون لحظه خبرت می‌کنم.")
    if has("لولو چطوره", "لولو چطور", "وضعیت لولو"):
        return build_status()
    if has("وضعیت", "چه خبر", "چطوره", "اوضاع"):
        return build_status()
    if has("چند آگهی", "چندتا آگهی", "چند تا آگهی", "تعداد آگهی"):
        n_today, n_total, n_pending = lulu_counts()
        return (f"📅 امروز لولو <b>{n_today}</b> آگهی منتشر کرده و در کل تا حالا <b>{n_total}</b> آگهی منتشر شده.\n"
                f"🕐 الان <b>{n_pending}</b> آگهی هم توی صف انتظارن.")
    if has("مرسی", "ممنون", "تشکر", "دستت درد نکنه", "لطف داری", "قربانت", "سپاس"):
        return "خواهش می‌کنم ماهان جان 🐸 وظیفه‌مه؛ حواسم کامل به لولو هست 😊"
    if has("چطوری", "خوبی", "احوالت", "خوب هستی"):
        return "خوبم، مرسی که پرسیدی 😊 سر حالم و دارم از لولو نگهبانی می‌کنم. تو چطوری ماهان جان؟ 🐸"
    if has("سلام", "درود", "صبح بخیر", "ظهر بخیر", "عصر بخیر", "شب بخیر"):
        return "سلام ماهان جان 👋😊 من پشتیبان لولوام؛ چه کمکی از دستم برمیاد؟ 🐸"
    return ("راستش اینو دقیق نفهمیدم ماهان جان 😅 ولی این‌ها رو خوب بلدم:\n"
            "• بپرس «لولو چطوره» تا وضعیت و آمار واقعی رو بگم\n"
            "• بپرس «چی کار می‌تونی بکنی»\n"
            "• یا از دستورها استفاده کن: /status ،/report ،/restart ،/backup ،/restore")


WELCOME = (
    "سلام ماهان جان 👋🐸 من <b>پشتیبان لولو</b>ام؛ نگهبان ربات آگهی لولو خرخره.\n\n"
    "فقط از تو دستور می‌گیرم و کارم این‌هاست:\n"
    "📊 /status — وضعیت زنده لولو\n"
    "🔄 /restart — ری‌استارت لولو (با رمز)\n"
    "💾 /backup — پشتیبان‌گیری فوری (با رمز)\n"
    "⏪ /restore — برگردوندن آخرین نسخه سالم (با رمز)\n"
    "🌞 /report — گزارش سلامت روزانه\n"
    "🔐 /setpin — تنظیم رمز دومرحله‌ای\n"
    "🆘 /resetlulu — ساخت رمز تازه برای لولو، اگه رمزش رو فراموش کردی (با رمز پشتیبان)\n\n"
    "خودم هم همیشه حواسم به لولو هست؛ مشکلی پیش بیاد همون لحظه خبرت می‌کنم."
)


# ——— مسیریابی پیام‌ها ———
def handle_message(state, msg):
    if flood_blocked((msg.get("from") or {}).get("id")):
        return  # دیوار ۲: کاربر در دوره نادیده‌گرفتن سیل است؛ کاملاً بی‌جواب.
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return  # پشتیبان فقط چت خصوصی؛ وارد گروه نمی‌شود و آنجا کاملاً ساکت است.
    # دیوار ۱ + قفل مالک: فقط انسانِ واقعیِ مالک؛ هر کس دیگر — از جمله
    # ربات‌ها، فرستنده‌های ناشناس/کانالی و بقیه آدم‌ها — کاملاً بی‌جواب.
    if not is_owner_sender(msg.get("from"), msg):
        return
    chat_id = chat["id"]
    text = msg.get("text", "")
    cmd = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""

    if cmd.startswith("/"):
        # هر دستور تازه مالک، جریان نیمه‌کاره PIN رو لغو می‌کنه
        # (خود /setpin از نو شروع می‌شه).
        if cmd != "/setpin":
            state.pop("pin_flow", None)
        state.pop("pin_pending", None)
        state.pop("rescue_flow", None)

    if cmd == "/setpin":
        start_setpin(state, chat_id)
        return
    _flow = state.get("pin_flow") or {}
    if _flow and int(_flow.get("chat_id") or 0) == int(chat_id):
        handle_pin_flow(state, msg, text)
        return
    _pend = state.get("pin_pending") or {}
    if _pend and int(_pend.get("chat_id") or 0) == int(chat_id):
        handle_pin_pending(state, msg, text)
        return
    _res = state.get("rescue_flow") or {}
    if _res and int(_res.get("chat_id") or 0) == int(chat_id):
        handle_rescue_flow(state, msg, text)
        return

    if cmd == "/start":
        send(chat_id, WELCOME)
        return
    if cmd == "/status":
        send(chat_id, build_status())
        return
    if cmd == "/report":
        send(chat_id, build_report())
        return
    if cmd in ("/restart", "/backup", "/restore"):
        action = cmd[1:]
        if pin_gate_action(state, chat_id, action):
            run_action(chat_id, action)
        return
    if cmd == "/resetlulu":
        pin_gate_rescue(state, chat_id)
        return
    if cmd.startswith("/"):
        send(chat_id, "این دستور رو نمی‌شناسم ماهان جان 😅 دستورهای من: /status ،/restart ،/backup ،/restore ،/report ،/setpin ،/resetlulu")
        return
    if text:
        send(chat_id, owner_chat_reply(text))
        return


def main():
    def _keep_awake():
        # بیدار نگه‌داشتن سرویس (و لولو خرخره) روی رندر: هر ۱۰ دقیقه آدرس عمومی سرویس را صدا می‌زند
        url = os.environ.get("RENDER_EXTERNAL_URL", "https://lolokhorkhore.onrender.com") + "/"
        while True:
            time.sleep(720)
            try:
                urllib.request.urlopen(url, timeout=30)
            except Exception:
                pass
    threading.Thread(target=_keep_awake, daemon=True).start()
    state = load(STATE_F, {"offset": 0})
    if not isinstance(state, dict):
        state = {"offset": 0}
    state.setdefault("offset", 0)
    me = api("getMe")
    uname = (me.get("result") or {}).get("username", "?")
    print(f"bot started @{uname}", flush=True)
    last_spike_check = 0.0
    while True:
        try:
            res = api("getUpdates", offset=state["offset"], timeout=50,
                      allowed_updates=["message"])
            for upd in res.get("result", []):
                state["offset"] = upd["update_id"] + 1
                if "message" in upd:
                    handle_message(state, upd["message"])
                save(STATE_F, state)
            now = time.time()
            if now - last_spike_check >= SPIKE_CHECK_SEC:
                last_spike_check = now
                check_spike(state)
                save(STATE_F, state)
        except Exception as e:
            print("error:", e, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
نگهبان سلامت و گزارش روزانه ربات «لولو خرخره» (@KarVaZendegiBot)

- حالت عادی (بدون آرگومان): نگهبان — هر ۵ دقیقه با تایمر systemd اجرا می‌شود.
  اگر سرویس ربات پایین باشد، یا ربات هنگ کرده باشد (در bot.log در ۱۰ دقیقه
  گذشته هیچ فعالیتی نیست و getMe هم جواب نمی‌دهد)، سرویس را ری‌استارت
  می‌کند، رویداد را در health.log می‌نویسد و به مالک خبر می‌دهد.
  شرط‌ها محافظه‌کارانه‌اند: تا وقتی نشانهٔ روشنی از خرابی نیست، ری‌استارت
  نمی‌کند (ربات سالمِ بیکار هم در لاگ چیزی نمی‌نویسد، پس صرفِ سکوت لاگ
  کافی نیست؛ حتماً باید getMe همزمان شکست بخورد).
- حالت report: گزارش روزانه سلامت برای مالک (تایمر جدا، حدود ۰۹:۰۰ برلین).
  در گزارش، مجوز فایل‌های .env و settings.json هم چک می‌شود (باید 600
  باشند؛ وگرنه هشدار داخل گزارش می‌آید).
- دیوار ۳ (نگهبانی سلامت کد): هش SHA-256 فایل‌های bot.py و health.py با
  baseline در integrity.json مقایسه می‌شود؛ تغییر بی‌هماهنگی همان لحظه
  به مالک هشدار داده می‌شود. بعد از هر آپدیت هماهنگ‌شده، baseline را
  دستی تازه کنید:  python3 health.py rebaseline
- حالت rebaseline: ثبت بی‌صدای هش فعلی فایل‌های کد به‌عنوان baseline.

این فایل مستقل از bot.py است و هیچ‌وقت آن را تغییر نمی‌دهد.
"""
import datetime
import fcntl
import hashlib
import json
import os
import ssl
import stat
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BASE = os.path.dirname(os.path.abspath(__file__))
ENV_F = os.path.join(BASE, ".env")
SETTINGS_F = os.path.join(BASE, "settings.json")
BOT_LOG = os.path.join(BASE, "bot.log")
HEALTH_LOG = os.path.join(BASE, "health.log")
HSTATE_F = os.path.join(BASE, "health-state.json")
PUBLISHED_F = os.path.join(BASE, "published.json")
PENDING_F = os.path.join(BASE, "pending.json")
LOCK_F = os.path.join(BASE, ".health.lock")
INTEGRITY_F = os.path.join(BASE, "integrity.json")
WATCHED_FILES = {
    "bot.py": os.path.join(BASE, "bot.py"),
    "health.py": os.path.join(BASE, "health.py"),
}
SERVICE = "karvazendegi-bot"
BERLIN = ZoneInfo("Europe/Berlin")
LOG_STALE_SEC = 600          # ۱۰ دقیقه بدون هیچ فعالیتی در bot.log
NOTIFY_COOLDOWN_SEC = 3600   # برای یک خرابی، حداکثر یک پیام در ساعت
RESTART_SETTLE_SEC = 20      # مکث بعد از ری‌استارت پیش از بررسی دوباره


def now_berlin():
    return datetime.datetime.now(BERLIN)


def log_health(event, detail=""):
    line = f"{now_berlin().isoformat(timespec='seconds')} {event}"
    if detail:
        line += f" {detail}"
    try:
        with open(HEALTH_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def bot_token():
    try:
        with open(ENV_F, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("BOT_TOKEN="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def owner_id():
    s = load_json(SETTINGS_F, {})
    return s.get("owner_id")


def api(token, method, **params):
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    ctx = None
    cafile = os.environ.get("SSL_CERT_FILE")
    if cafile and os.path.exists(cafile):
        ctx = ssl.create_default_context(cafile=cafile)
    req = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8"))


def getme_ok(token):
    if not token:
        return False
    try:
        res = api(token, "getMe")
        return bool(res.get("ok"))
    except Exception:
        return False


def send_owner(token, text):
    oid = owner_id()
    if not token or not oid:
        return False
    try:
        res = api(token, "sendMessage", chat_id=oid, text=text)
        return bool(res.get("ok"))
    except Exception:
        return False


def service_active():
    try:
        out = subprocess.run(
            ["systemctl", "is-active", SERVICE],
            capture_output=True, text=True, timeout=15)
        return out.stdout.strip() == "active"
    except Exception:
        return False


def restart_service():
    try:
        out = subprocess.run(
            ["systemctl", "restart", SERVICE],
            capture_output=True, text=True, timeout=60)
        return out.returncode == 0
    except Exception:
        return False


def bot_log_age_sec():
    try:
        return time.time() - os.path.getmtime(BOT_LOG)
    except OSError:
        return float("inf")


def notify_allowed(state, key):
    last = state.get(key) or 0
    return (time.time() - last) >= NOTIFY_COOLDOWN_SEC


# ——— دیوار ۳: نگهبانی سلامت کد ———
# هش SHA-256 فایل‌های bot.py و health.py در integrity.json (baseline)
# نگه داشته می‌شود و در هر اجرای نگهبان (هر ۵ دقیقه) و در گزارش روزانه
# مقایسه می‌شود. اگر هش با baseline فرق داشته باشد، همان لحظه به مالک
# هشدار می‌رود و فقط بعد از ارسال موفق هشدار، baseline به‌روز می‌شود
# (پس هشدار گم نمی‌شود و تکراری هم نمی‌شود). اولین اجرا baseline را
# بی‌صدا ثبت می‌کند. بعد از هر آپدیتِ هماهنگ‌شدهٔ Muse، سازنده باید
# baseline را دستی تازه کند:  python3 health.py rebaseline

def file_sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def current_hashes():
    return {name: file_sha256(path) for name, path in WATCHED_FILES.items()}


def write_baseline():
    save_json(INTEGRITY_F, {
        "hashes": current_hashes(),
        "updated": now_berlin().isoformat(timespec="seconds"),
    })


def check_integrity(token):
    if not os.path.exists(INTEGRITY_F):
        write_baseline()
        log_health("INTEGRITY", "baseline-created")
        return
    base = (load_json(INTEGRITY_F, {}) or {}).get("hashes") or {}
    cur = current_hashes()
    changed = [name for name in WATCHED_FILES if base.get(name) != cur.get(name)]
    if not changed:
        return
    log_health("INTEGRITY", "changed=" + ",".join(changed))
    if send_owner(token, "⚠️ کد لولو بدون هماهنگی عوض شده؛ اگر آپدیتی نخواستی، به Muse بگو."):
        write_baseline()
        log_health("INTEGRITY", "alert-sent baseline-updated")
    else:
        # baseline عمداً به‌روز نمی‌شود تا اجرای بعدی دوباره هشدار بدهد.
        log_health("INTEGRITY", "alert-send-failed")


def perm_warnings():
    """هشدار مجوز فایل‌های حساس برای گزارش روزانه: باید 600 باشند."""
    warns = []
    for path, name in ((ENV_F, ".env"), (SETTINGS_F, "settings.json")):
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError:
            continue
        if mode != 0o600:
            warns.append(f"⚠️ مجوز فایل {name} امن نیست ({oct(mode)})؛ باید 600 باشد.")
    return warns


def watchdog():
    token = bot_token()
    state = load_json(HSTATE_F, {})

    check_integrity(token)  # دیوار ۳: هر ۵ دقیقه، تغییر بی‌هماهنگی کد = هشدار فوری

    active = service_active()
    reason = None
    if not active:
        reason = "service-not-active"
    else:
        # رباتِ سالمِ بیکار در لاگ چیزی نمی‌نویسد؛ هنگ واقعی یعنی هم لاگ
        # بیش از ۱۰ دقیقه ساکت است و هم تلگرام از این میزبان جواب نمی‌دهد.
        if bot_log_age_sec() > LOG_STALE_SEC and not getme_ok(token):
            reason = "stale-log-and-getme-failed"

    if reason is None:
        return 0  # همه‌چیز سالم است؛ ری‌استارت الکی ممنوع.

    log_health("RESTART", f"reason={reason}")
    restarted = restart_service()
    time.sleep(RESTART_SETTLE_SEC)
    healthy = restarted and service_active() and getme_ok(token)

    if healthy:
        log_health("RECOVERED", f"reason={reason}")
        # به دستور ماهان (2026-12-23): ری‌استارت موفق دیگر به مالک پیام نمی‌دهد؛ فقط لاگ می‌شود.
        state["last_restart_notify"] = time.time()
        save_json(HSTATE_F, state)
    else:
        log_health("SERIOUS", f"reason={reason} restarted={restarted}")
        if notify_allowed(state, "last_serious_notify"):
            if send_owner(token, "⚠️ لولو مشکل جدی دارد و خودم نتوانستم درستش کنم."):
                state["last_serious_notify"] = time.time()
                save_json(HSTATE_F, state)
    return 0


def count_restarts_last_24h():
    try:
        cutoff = now_berlin() - datetime.timedelta(hours=24)
        n = 0
        with open(HEALTH_LOG, encoding="utf-8") as f:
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


def daily_report():
    token = bot_token()
    published = load_json(PUBLISHED_F, [])
    pending = load_json(PENDING_F, [])
    today = now_berlin().date().isoformat()
    n_today = 0
    for p in published:
        try:
            d = datetime.datetime.fromtimestamp(
                int(p.get("ts") or 0), BERLIN).date().isoformat()
        except Exception:
            continue
        if d == today:
            n_today += 1
    check_integrity(token)  # دیوار ۳: گزارش روزانه هم سلامت کد را چک می‌کند.
    alive = service_active() and getme_ok(token)
    interventions = count_restarts_last_24h()
    status = "✅ لولو زنده و سالمه." if alive else "⚠️ لولو الان در دسترس نیست!"
    text = (
        "🌞 گزارش روزانه لولو خرخره\n\n"
        f"{status}\n"
        f"📅 آگهی‌های منتشرشده امروز: {n_today}\n"
        f"📰 کل آگهی‌های منتشرشده: {len(published)}\n"
        f"🕐 در صف انتظار: {len(pending)}\n"
        f"🔧 مداخله نگهبان در ۲۴ ساعت گذشته: {interventions} بار"
    )
    warns = perm_warnings()
    if warns:
        text += "\n" + "\n".join(warns)
    if send_owner(token, text):
        log_health("REPORT", "sent")
    else:
        log_health("REPORT", "send-failed")
    return 0


def main():
    # جلوگیری از اجرای هم‌زمان دو نگهبان
    lock_fd = open(LOCK_F, "w")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "report":
        return daily_report()
    if len(sys.argv) > 1 and sys.argv[1] == "rebaseline":
        # تازه‌کردن دستی baseline بعد از آپدیت هماهنگ‌شده (بدون هشدار).
        write_baseline()
        log_health("INTEGRITY", "baseline-manual-rebaseline")
        return 0
    return watchdog()


if __name__ == "__main__":
    sys.exit(main())

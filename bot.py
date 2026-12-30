#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ربات آگهی «کار و زندگی در آلمان» — @KarVaZendegiBot
جریان: شهر ← دسته ← فرم آگهی ← بررسی خودکار ← انتشار در گروه با کد.
سرویس مستقل و همیشه‌روشن؛ مالک و تنظیمات در settings.json ذخیره می‌شن و
همه کنترل‌های مدیریتی فقط با آیدی عددی مالک کار می‌کنن.
فقط کتابخانه استاندارد پایتون؛ long polling.
"""
import json, os, time, re, html, datetime, hashlib, hmac, urllib.request, urllib.parse, itertools, collections
from flask import Flask
import threading

app = Flask(__name__)

@app.route('/')
def home():
    return 'OK'

def run_server():

    port = int(os.environ.get('PORT', 10000))
    app.run(host='0.0.0.0', port=port)

threading.Thread(target=run_server, daemon=True).start()

def keep_awake():
    # بیدار نگه‌داشتن سرویس رایگان رندر: هر ۱۰ دقیقه آدرس عمومی خودش را صدا می‌زند
    url = os.environ.get("RENDER_EXTERNAL_URL", "https://lolokhorkhore.onrender.com") + "/"
    while True:
        time.sleep(600)
        try:
            urllib.request.urlopen(url, timeout=30)
        except Exception:
            pass

threading.Thread(target=keep_awake, daemon=True).start()

# ——— اجرای پشتیبان لولو در همان سرویس (فقط وقتی توکنش در محیط هست) ———
# اگه POSHTIBAN_TOKEN تنظیم نشده باشه، پشتیبان اصلاً وارد نمی‌شه. هر خطایی
# در بالا اومدن پشتیبان فقط یک خط لاگ می‌شه و هرگز لولو رو نمی‌خوابونه.
if os.environ.get("POSHTIBAN_TOKEN"):
    try:
        import poshtiban as _poshtiban
        threading.Thread(target=_poshtiban.main, daemon=True).start()
        print("poshtiban started alongside lulu", flush=True)
    except Exception as e:
        print("poshtiban failed to start:", e, flush=True)
BASE = os.path.dirname(os.path.abspath(__file__))
ENV = os.environ


TOKEN = ENV["BOT_TOKEN"].strip()
GROUP = "@" + ENV.get("GROUP_USERNAME", "KarVaZendegiAlman")
API = f"https://api.telegram.org/bot{TOKEN}/"
try:
    BOT_ID = int(TOKEN.split(":")[0])
except Exception:
    BOT_ID = 0
STATE_F = os.path.join(BASE, "state.json")
PENDING_F = os.path.join(BASE, "pending.json")
PUBLISHED_F = os.path.join(BASE, "published.json")

# ——— نگهداری روزانه آگهی‌ها: یادآوری ۷ روزه، هشدار تمدید ۲۷ روزه، بستن خودکار ۳۰ روزه ———
MAINT_F = os.path.join(BASE, "maintenance.json")

def apply_close_to_group(ad):
    """بستن آگهی روی پیام گروه: تماس برداشته و «از دسترس خارج شد» نوشته می‌شه
    و راه تماس فقط خصوصی برای مالک می‌ره. خود رکورد باید قبلش ذخیره شده باشه."""
    code = ad.get("code")
    base = ad.get("text") or ""
    base = re.sub(r"📞 تماس: .+", "📞 تماس:\n🔴 <b>از دسترس خارج شد</b>", base)
    base = re.sub(r"🆔 شناسه آگهی‌دهنده:.*\n?", "", base)
    new_text = base
    gtarget = ad.get("group_chat_id") or GROUP_CHAT_ID
    photos = ad.get("photos") or ([ad["photo"]] if ad.get("photo") else [])
    done = False
    if photos:
        try:
            raw = download_file(photos[0])
            if raw:
                gif = stamp_gif_bytes(raw)
                res = api_upload("editMessageMedia",
                                 {"chat_id": gtarget, "message_id": ad.get("group_msg_id"),
                                  "media": {"type": "animation", "media": "attach://stamp",
                                            "caption": new_text, "parse_mode": "HTML"}},
                                 "stamp", "stamped.gif", gif)
                done = bool(res.get("ok"))
            if raw and not done:
                stamped = stamp_photo_bytes(raw)
                res = api_upload("editMessageMedia",
                                 {"chat_id": gtarget, "message_id": ad.get("group_msg_id"),
                                  "media": {"type": "photo", "media": "attach://stamp",
                                            "caption": new_text, "parse_mode": "HTML"}},
                                 "stamp", "stamped.jpg", stamped)
                done = bool(res.get("ok"))
        except Exception:
            done = False
    if not done:
        try:
            if ad.get("has_photo") or ad.get("video"):
                api("editMessageCaption", chat_id=gtarget,
                    message_id=ad.get("group_msg_id"), caption=new_text,
                    parse_mode="HTML")
            else:
                api("editMessageText", chat_id=gtarget,
                    message_id=ad.get("group_msg_id"), text=new_text,
                    parse_mode="HTML", disable_web_page_preview=True)
        except Exception:
            pass
    oid = load_settings().get("owner_id")
    uid = ad.get("user_id")
    if oid and (not uid or int(oid) != int(uid)):
        contact = ad.get("contact") or "—"
        send(oid, f"🔒 آگهی <b>{esc(code or '')}</b> بسته شد (از دسترس خارج شد).\n"
                  f"راه تماس آگهی‌دهنده (فقط برای تو): {esc(contact)}\n"
                  f"شناسه آگهی‌دهنده: {esc(ad.get('member_id') or '—')}")

def run_daily_maintenance():
    now = int(time.time())
    published = load(PUBLISHED_F, [])
    changed = False
    for ad in published:
        if ad.get("status") != "published":
            continue
        uid = ad.get("user_id")
        code = ad.get("code")
        base_ts = int(ad.get("expire_base") or ad.get("ts") or now)
        age = now - base_ts
        if age >= 30 * 86400:
            ad["status"] = "sold"
            changed = True
            save(PUBLISHED_F, published)
            apply_close_to_group(ad)
            if uid:
                send(uid, f"⏰ آگهی‌ت با کد <b>{esc(code or '')}</b> سی روزش تموم شد و خودکار بسته شد تا گروه تازه بمونه.\n"
                          "اگه هنوز بهش نیاز داری، می‌تونی دوباره ثبتش کنی. 🌿")
        elif age >= 27 * 86400 and not ad.get("warned27"):
            ad["warned27"] = True
            changed = True
            if uid:
                send(uid, f"⏰ آگهی‌ت با کد <b>{esc(code or '')}</b> سه روز دیگه خودکار بسته می‌شه.\n"
                          "اگه هنوز فروش یا اجاره نرفته، دکمه تمدید رو بزن تا ۳۰ روز دیگه بمونه؛ اگه تموم شده، دکمه بستن رو بزن.",
                     kb([[("♻️ تمدید ۳۰ روز دیگه", f"renew:{code}")],
                         [("🔒 بستن آگهی", f"sold:{code}")]]))
        elif now - int(ad.get("ts") or now) >= 7 * 86400 and not ad.get("reminded7"):
            ad["reminded7"] = True
            changed = True
            if uid:
                send(uid, f"🌿 آگهی‌ت با کد <b>{esc(code or '')}</b> یه هفته‌ست توی گروهه.\n"
                          "اگه فروخته یا اجاره رفته، دکمه زیر رو بزن تا بسته بشه و شماره و آیدیت از روش برداشته بشه.",
                     kb([[("✅ فروخته شد / اجاره رفت — بستن آگهی", f"sold:{code}")]]))
    if changed:
        save(PUBLISHED_F, published)
    # آمار هفتگی برای مالک: دوشنبه‌ها، هفته گذشته رو خلاصه می‌فرسته.
    try:
        if datetime.date.today().weekday() == 0:
            mst = load(MAINT_F, {})
            wk = datetime.date.today().strftime("%G-W%V")
            if mst.get("stats_week") != wk:
                mst["stats_week"] = wk
                save(MAINT_F, mst)
                oid = load_settings().get("owner_id")
                if oid:
                    week_ago = now - 7 * 86400
                    fresh = [a for a in published if int(a.get("ts") or 0) >= week_ago]
                    active = sum(1 for a in published if a.get("status") == "published")
                    closed = sum(1 for a in published if a.get("status") == "sold")
                    top = "—"
                    if fresh:
                        from collections import Counter
                        top = Counter(a.get("city") or "؟" for a in fresh).most_common(1)[0][0]
                    send(int(oid),
                         "📊 <b>آمار هفتگی لولو خرخره</b>\n\n"
                         f"🆕 آگهی‌های هفته گذشته: <b>{len(fresh)}</b>\n"
                         f"✅ آگهی‌های فعال الان: <b>{active}</b>\n"
                         f"🔒 آگهی‌های بسته‌شده (کل): <b>{closed}</b>\n"
                         f"🏙 پرآگهی‌ترین شهر هفته: <b>{esc(top)}</b>")
    except Exception:
        pass

def maintenance_job():
    time.sleep(180)
    while True:
        try:
            st = load(MAINT_F, {})
            today = datetime.date.today().isoformat()
            if st.get("last_day") != today:
                st["last_day"] = today
                save(MAINT_F, st)
                run_daily_maintenance()
        except Exception:
            pass
        time.sleep(3600)

threading.Thread(target=maintenance_job, daemon=True).start()

USERS_F = os.path.join(BASE, "users.json")

CITIES = ["🇩🇪 کل آلمان", "🇮🇷 کل ایران",
          "برلین", "هامبورگ", "مونیخ", "فرانکفورت", "کلن", "دوسلدورف",
          "هانوفر", "اشتوتگارت", "نوردرشتت", "اسن", "دورتموند", "لایپزیگ"]
CATEGORIES = ["🏠 اجاره خانه", "🏡 خرید خانه", "🏘 خرید ویلا",
              "🏪 مغازه", "🌳 باغ و زمین", "📦 انباری",
              "🚗 خرید و فروش ماشین", "🛵 موتور و اسکوتر",
              "🛋 فروش اجناس و دست دوم",
              "💼 کار", "🔧 خدمات", "🗂 سایر"]
QUESTIONS = [
    ("price", "💶 قیمت رو بنویس (عدد به یورو؛ اگه توافقیه بنویس «توافقی»):"),
    ("area", "📍 محله و آدرس حدودی رو بنویس:"),
    ("contact", "📞 راه تماس رو بنویس (شماره تلفن یا آیدی تلگرام):"),
    ("desc", "📝 آخر کار: اگه عنوان یا توضیح اضافه‌ای برای آگهی داری، هرچقدر دوست داری بنویس (اختیاریه؛ اگه نداری دکمه «⏭ توضیح ندارم» رو بزن):"),
]
VEHICLE_QUESTIONS = [
    ("model", "🚗 مدل و تیپ رو بنویس (مثلاً: BMW 320d یا وسپا اسپرینت):"),
    ("year", "📅 سال ساخت رو بنویس (مثلاً: 2019):"),
    ("mileage", "🛣 چقدر کار کرده؟ کارکرد رو به کیلومتر بنویس:"),
    ("accident", "⚠️ تصادف یا رنگ‌شدگی داره؟ اگه داره کجا و چقدر؛ اگه نداره بنویس «بدون تصادف»:"),
    ("price", "💶 قیمت رو بنویس (عدد به یورو؛ اگه توافقیه بنویس «توافقی»):"),
    ("contact", "📞 راه تماس رو بنویس (شماره تلفن یا آیدی تلگرام):"),
    ("desc", "📝 آخر کار: اگه عنوان یا توضیح اضافه‌ای برای آگهی داری، هرچقدر دوست داری بنویس (اختیاریه؛ اگه نداری دکمه «⏭ توضیح ندارم» رو بزن):"),
]
VEHICLE_CATS = {"🚗 خرید و فروش ماشین", "🛵 موتور و اسکوتر"}
HOUSING_QUESTIONS = [
    ("size", "📐 متراژ چقدره؟ (به متر مربع بنویس):"),
    ("rooms", "🚪 چند اتاقه؟ (مثلاً: ۲ اتاق؛ برای مغازه و انباری بنویس «—»):"),
    ("price", "💶 قیمت یا اجاره ماهانه رو بنویس (عدد به یورو؛ برای اجاره، ودیعه رو هم بنویس؛ اگه توافقیه بنویس «توافقی»):"),
    ("area", "📍 محله و آدرس حدودی رو بنویس:"),
    ("contact", "📞 راه تماس رو بنویس (شماره تلفن یا آیدی تلگرام):"),
    ("desc", "📝 آخر کار: اگه عنوان یا توضیح اضافه‌ای برای آگهی داری، هرچقدر دوست داری بنویس (اختیاریه؛ اگه نداری دکمه «⏭ توضیح ندارم» رو بزن):"),
]
HOUSING_APT_QUESTIONS = [
    ("floor", "🏢 طبقه چندمه؟ (مثلاً: ۲؛ اگه همکفه بنویس «همکف»):"),
    ("size", "📐 متراژ چقدره؟ (به متر مربع بنویس):"),
    ("rooms", "🚪 چند اتاقه؟ (مثلاً: ۲ اتاق):"),
    ("price", "💶 قیمت یا اجاره ماهانه رو بنویس (عدد به یورو؛ برای اجاره، ودیعه رو هم بنویس؛ اگه توافقیه بنویس «توافقی»):"),
    ("area", "📍 محله و آدرس حدودی رو بنویس:"),
    ("contact", "📞 راه تماس رو بنویس (شماره تلفن یا آیدی تلگرام):"),
    ("desc", "📝 آخر کار: اگه عنوان یا توضیح اضافه‌ای برای آگهی داری، هرچقدر دوست داری بنویس (اختیاریه؛ اگه نداری دکمه «⏭ توضیح ندارم» رو بزن):"),
]
PTYPE_CATS = {"🏠 اجاره خانه", "🏡 خرید خانه", "🏘 خرید ویلا"}
HOUSING_CATS = {"🏠 اجاره خانه", "🏡 خرید خانه", "🏘 خرید ویلا",
                "🏪 مغازه", "🌳 باغ و زمین", "📦 انباری"}
DEAL_OPTIONS = {
    "🏠 اجاره خانه": [("🏠 می‌خواهم اجاره بدهم", "out"), ("🔑 می‌خواهم اجاره کنم", "in")],
    "🏡 خرید خانه": [("🏡 می‌خواهم خانه بخرم", "buy"), ("💰 می‌خواهم خانه بفروشم", "sell")],
    "🏘 خرید ویلا": [("🏘 می‌خواهم ویلا بخرم", "buy"), ("💰 می‌خواهم ویلا بفروشم", "sell")],
    "🏪 مغازه": [("🏪 می‌خواهم مغازه بخرم", "buy"), ("💰 می‌خواهم مغازه بفروشم", "sell")],
    "🌳 باغ و زمین": [("🌳 می‌خواهم باغ و زمین بخرم", "buy"), ("💰 می‌خواهم باغ و زمین بفروشم", "sell")],
    "📦 انباری": [("📦 می‌خواهم انباری بخرم", "buy"), ("💰 می‌خواهم انباری بفروشم", "sell")],
    "🚗 خرید و فروش ماشین": [("🚗 می‌خواهم ماشین بفروشم", "sell"), ("🔑 می‌خواهم ماشین بخرم", "buy")],
    "🛵 موتور و اسکوتر": [("🛵 می‌خواهم موتور بفروشم", "sell"), ("🔑 می‌خواهم موتور بخرم", "buy")],
}
LABELS = {"title": "📌 عنوان", "desc": "📝 توضیح", "price": "💶 قیمت",
          "area": "📍 محله", "contact": "📞 تماس", "model": "🚗 مدل",
          "year": "📅 سال ساخت", "mileage": "🛣 کارکرد", "accident": "⚠️ تصادف",
          "size": "📐 متراژ", "rooms": "🚪 اتاق", "floor": "🏢 طبقه", "ptype": "🏠 نوع ملک"}
CARDS_F = os.path.join(BASE, "assets", "file_ids.json")
SETTINGS_F = os.path.join(BASE, "settings.json")
OWNER_USERNAME = "Vahid868757"

# ——— ربات «پشتیبان لولو» (برای نجات دوطرفه رمز؛ فقط فایل‌های داده‌اش) ———
if os.path.exists(os.path.join(BASE, "poshtiban_settings.json")):
    # چیدمان ترکیبی (رندر): فایل‌های پشتیبان کنار خود لولو، با پیشوند poshtiban_
    POSHTIBAN_DIR = BASE
    POSHTIBAN_SETTINGS_F = os.path.join(BASE, "poshtiban_settings.json")
    POSHTIBAN_BOT_LOG = os.path.join(BASE, "poshtiban_bot.log")
else:
    POSHTIBAN_DIR = os.path.normpath(os.path.join(BASE, "..", "poshtiban"))
    POSHTIBAN_SETTINGS_F = os.path.join(POSHTIBAN_DIR, "settings.json")
    POSHTIBAN_BOT_LOG = os.path.join(POSHTIBAN_DIR, "bot.log")

# ——— کلمات ممنوع (قابل ویرایش) ———
BANNED_WORDS = [
    # فحش‌های رایج فارسی
    "کیر", "کس", "کون", "جنده", "مادرجنده", "حرومزاده", "حرامزاده", "پدرسگ",
    "بی‌ناموس", "بیناموس", "کونی", "کسکش", "مادرقحبه", "قحبه", "لاشی",
    # فحش‌های رایج انگلیسی
    "fuck", "shit", "bitch", "bastard", "whore", "dick", "pussy", "asshole",
    # کلاهبرداری مالی و طرح‌های مشکوک
    "سرمایه‌گذاری تضمینی", "سرمایه گذاری تضمینی", "سود تضمینی", "سود روزانه",
    "درآمد تضمینی", "درآمد روزانه دلاری", "درآمد دلاری", "بیت‌کوین", "بیت کوین",
    "بیتکوین", "فارکس", "سیگنال خرید", "سیگنال فروش", "سیگنال vip", "کریپتو",
    "ارز دیجیتال", "پانزی", "طرح هرمی", "دوبرابر کردن پول", "ترید تضمینی",
]

# ——— هشدار ضدکلاهبرداری (فقط در متن نمایشی آگهی؛ قابل ویرایش) ———
# برای این دسته‌ها یک خط هشدار ثابت به انتهای متن آگهی منتشرشده اضافه می‌شه.
SCAM_WARNING_CATS = {"💼 کار", "🔧 خدمات"}
SCAM_WARNING = "⚠️ هشدار: برای استخدام یا شروع کار، هیچ‌وقت پیش‌پرداخت یا هزینه‌ای واریز نکنید."

def load_settings():
    s = load(SETTINGS_F, {})
    if not isinstance(s, dict):
        s = {}
    s.setdefault("owner_id", None)
    s.setdefault("auto_publish", True)
    s.setdefault("blacklist", [])
    if "groups" not in s or not isinstance(s.get("groups"), list):
        # مهاجرت: گروه اصلی به‌صورت پیش‌فرض فعال است.
        s["groups"] = [{"chat_id": GROUP_CHAT_ID,
                        "username": ENV.get("GROUP_USERNAME", "KarVaZendegiAlman"),
                        "title": "کار و زندگی در آلمان", "active": True}]
    return s

def save_settings(s):
    save(SETTINGS_F, s)

def is_owner(user_id):
    oid = load_settings().get("owner_id")
    return oid is not None and int(oid) == int(user_id)

def is_blacklisted(user_id):
    return int(user_id) in [int(x) for x in load_settings().get("blacklist", [])]

# ——— دیوار ۱: قفل هویت در برابر ربات‌ها و فرستنده‌های ناشناس ———
# مسیرهای مدیریتی/مالکی (دستورها و دکمه‌های پنل، /activate، /setpin،
# /owner_setup، انتظار PIN و گفت‌وگوی مالک) فقط وقتی باز می‌شن که فرستنده
# انسان واقعیِ مالک باشه. اگه فرستنده ربات باشه (is_bot) یا پیام از طرف یک
# چت/کانال اومده باشه (sender_chat)، درخواست کاملاً بی‌جواب رد می‌شه؛ حتی
# اگه آیدی عددی همون آیدی مالک به نظر برسه — چون آیدی به‌تنهایی کافی نیست.
def sender_is_human(sender):
    return bool(sender) and not sender.get("is_bot") and sender.get("id") is not None

def is_owner_sender(sender, msg=None):
    """چک سخت‌گیرانه مالک برای همه مسیرهای مدیریتی: انسان واقعی + آیدی مالک."""
    if not sender_is_human(sender):
        return False
    if msg is not None and msg.get("sender_chat"):
        return False
    return is_owner(sender["id"])

# ——— دیوار ۲: ضدسیل و اسپم (محدودیت نرخ هر کاربر عادی) ———
# هر کاربر عادی (مالک مستثناست) در هر دقیقه حداکثر ۱۵ رویداد (پیام یا
# کال‌بک) می‌تونه بفرسته؛ بیشتر از اون → ۱۰ دقیقه کاملاً نادیده گرفته
# می‌شه و رویداد در bot.log ثبت می‌شه. شمارنده‌ها فقط در حافظه‌ان (پنجره
# لغزان) و فایل تازه‌ای ساخته نمی‌شه. آستانه طوری است که جریان عادی ثبت
# آگهی (چند پیام و دکمه پشت سر هم، در مجموع حدود ۱۱ رویداد) هیچ‌وقت گیر
# نمی‌کنه.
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

def active_groups():
    """فهرست گروه‌هایی که ربات در آن‌ها فعال است."""
    return [g for g in load_settings().get("groups", []) if g.get("active")]

def find_group(chat_id):
    if chat_id is None:
        return None
    for g in load_settings().get("groups", []):
        try:
            if int(g.get("chat_id", 0)) == int(chat_id):
                return g
        except Exception:
            continue
    return None

def group_name(g):
    if not g:
        return "کار و زندگی در آلمان"
    return g.get("title") or (("@" + g["username"]) if g.get("username") else str(g.get("chat_id")))

# ——— رمز دومرحله‌ای (PIN) مالک ———
# فقط هش نمک‌دار (PBKDF2) در settings.json ذخیره می‌شه؛ متن خام PIN هیچ‌جا
# ذخیره یا لاگ نمی‌شه. کارهای حساس پنل (تاگل انتشار خودکار، افزودن/حذف لیست
# سیاه، فعال/غیرفعال‌کردن گروه‌ها) بدون PIN درست یا نشست باز انجام نمی‌شن.
PIN_SESSION_SECONDS = 30 * 60   # نشست امن بعد از وارد کردن PIN درست
PIN_LOCK_SECONDS = 15 * 60      # قفل بعد از ۳ تلاش غلط پی‌درپی
PIN_MAX_FAILS = 3
PIN_ITERATIONS = 120_000

def _pin_norm(pin):
    """یکدست‌کردن ارقام فارسی/عربی به لاتین تا مالک با هر صفحه‌کلیدی بتواند وارد کند."""
    if pin is None:
        return ""
    t = str(pin).strip()
    for i, d in enumerate("۰۱۲۳۴۵۶۷۸۹"):
        t = t.replace(d, str(i))
    for i, d in enumerate("٠١٢٣٤٥٦٧٨٩"):
        t = t.replace(d, str(i))
    return t

def pin_valid_format(pin):
    return bool(re.fullmatch(r"\d{4,6}", _pin_norm(pin)))

def pin_is_set(s=None):
    s = s if s is not None else load_settings()
    rec = s.get("pin")
    return isinstance(rec, dict) and bool(rec.get("hash")) and bool(rec.get("salt"))

def _pin_digest(pin, salt_hex, iterations):
    return hashlib.pbkdf2_hmac("sha256", _pin_norm(pin).encode("utf-8"),
                               bytes.fromhex(salt_hex), int(iterations)).hex()

def pin_store(pin):
    """ذخیره PIN تازه: فقط salt + هش؛ تلاش‌ها و قفل و نشست هم صفر می‌شن."""
    s = load_settings()
    salt = os.urandom(16).hex()
    s["pin"] = {"salt": salt, "iter": PIN_ITERATIONS,
                "hash": _pin_digest(pin, salt, PIN_ITERATIONS)}
    s["pin_fails"] = 0
    s["pin_lock_until"] = 0
    s["pin_session_until"] = 0
    save_settings(s)

def pin_verify(pin):
    """بررسی PIN؛ خروجی: ok / wrong / locked / noset.
    تلاش غلط شمرده و در bot.log ثبت می‌شه؛ بعد از ۳ غلط پی‌درپی، ۱۵ دقیقه قفل
    می‌شه و در مدت قفل حتی PIN درست هم قبول نیست."""
    s = load_settings()
    if not pin_is_set(s):
        return "noset"
    now = int(time.time())
    if now < int(s.get("pin_lock_until") or 0):
        return "locked"
    rec = s["pin"]
    digest = _pin_digest(pin, rec["salt"], rec.get("iter") or PIN_ITERATIONS)
    if hmac.compare_digest(digest, str(rec.get("hash"))):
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
        save_settings(s)
        print("PIN: locked for 15 minutes after repeated wrong attempts", flush=True)
        return "locked"
    save_settings(s)
    return "wrong"

def pin_session_open(s=None):
    s = s if s is not None else load_settings()
    return int(time.time()) < int(s.get("pin_session_until") or 0)

def pin_open_session():
    s = load_settings()
    s["pin_fails"] = 0
    s["pin_session_until"] = int(time.time()) + PIN_SESSION_SECONDS
    save_settings(s)
    print("PIN: correct; 30-minute session opened", flush=True)

def pin_lock_remaining():
    return max(0, int(load_settings().get("pin_lock_until") or 0) - int(time.time()))

# ——— نجات دوطرفه رمز: ساخت رمز تازه برای پشتیبان از داخل لولو ———
# اگه ماهان رمز پشتیبان لولو رو فراموش کنه، از همین‌جا — بعد از وارد
# کردن رمز خود لولو — می‌تونه برای پشتیبان رمز تازه بسازه. رمز تازه
# دقیقاً با طرح خود پشتیبان (PBKDF2-HMAC-SHA256، نمک ۱۶ بایتی، ۱۲۰٬۰۰۰
# دور؛ همان _pin_digest و PIN_ITERATIONS مشترک هر دو ربات) هش و در
# settings.json پشتیبان نوشته می‌شه و قفل/تلاش/نشست پشتیبان صفر می‌شن.
# PIN خام هیچ‌جا ذخیره یا لاگ نمی‌شه؛ فقط رویداد نجات (بدون PIN) در
# لاگ هر دو ربات ثبت می‌شه. آیینه همین کار در پشتیبان با /resetlulu هست.
def _append_log_line(path, line):
    """افزودن یک خط رویداد به لاگ ربات دیگر (بدون هیچ داده حساسی)."""
    try:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{ts} {line}\n")
    except Exception:
        pass

def poshtiban_pin_store(pin):
    """نوشتن PIN تازه پشتیبان در settings.json پشتیبان، با طرح خود پشتیبان."""
    s = load(POSHTIBAN_SETTINGS_F, {})
    if not isinstance(s, dict):
        s = {}
    salt = os.urandom(16).hex()
    s["pin"] = {"salt": salt, "iter": PIN_ITERATIONS,
                "hash": _pin_digest(pin, salt, PIN_ITERATIONS)}
    s["pin_fails"] = 0
    s["pin_lock_until"] = 0
    s["pin_session_until"] = 0
    save(POSHTIBAN_SETTINGS_F, s)

def start_rescue_flow(state, chat_id):
    """شروع جریان نجات: گرفتن PIN تازه پشتیبان از مالک."""
    state["rescue_flow"] = {"chat_id": chat_id}
    send(chat_id, "🆘 حالا یه رمز (PIN) تازه برای <b>پشتیبان لولو</b> انتخاب کن و بفرست (چهار تا شش رقم):\n"
                  "این رمز جای رمز قبلی پشتیبان رو می‌گیره و قفل پشتیبان هم باز می‌شه.")

def handle_rescue_flow(state, msg, text):
    """متن مالک در جریان نجات: اعتبارسنجی قالب و نوشتن رمز تازه پشتیبان."""
    chat_id = msg["chat"]["id"]
    if not (text or "").strip():
        send(chat_id, "🔐 رمز تازه پشتیبان رو به‌صورت متن بفرست:")
        return
    if not pin_valid_format(text):
        send(chat_id, "❌ رمز باید چهار تا شش رقم باشه. دوباره بفرست:")
        return
    poshtiban_pin_store(text)
    state.pop("rescue_flow", None)
    print("RESCUE: poshtiban PIN reset by owner via lulu", flush=True)
    _append_log_line(POSHTIBAN_BOT_LOG, "RESCUE: PIN reset by owner via Lulu (cross-rescue)")
    send(chat_id, "✅ رمز تازه <b>پشتیبان لولو</b> ساخته شد. 🐸\n"
                  "از این به بعد کارهای حساس پشتیبان فقط با همین رمز تازه انجام می‌شن و قفل قبلی پشتیبان هم پاک شد.")

def pin_gate_rescue(state, chat_id):
    """دروازه PIN لولو برای /resetposhtiban؛ مثل pin_gate با این فرق که
    کار نگه‌داشته‌شده یک داده کال‌بک نیست: بعد از وارد شدن رمز درست،
    handle_pin_pending جریان نجات رو شروع می‌کنه.
    اگه PIN لولو تنظیم نشده باشد، جریان با یک یادآوری یک‌باره شروع می‌شه."""
    s = load_settings()
    if not pin_is_set(s):
        if not s.get("pin_reminded"):
            s["pin_reminded"] = True
            save_settings(s)
            try:
                send(chat_id, "🔐 <b>یادآوری امنیتی:</b> برای محافظت از پنل مدیریت، با دستور /setpin یه رمز دومرحله‌ای (PIN) بذار؛ از اون به بعد کارهای حساس پنل بدون رمز انجام نمی‌شن.")
            except Exception:
                pass
        start_rescue_flow(state, chat_id)
        return
    if pin_session_open(s):
        start_rescue_flow(state, chat_id)
        return
    left = pin_lock_remaining()
    if left > 0:
        try:
            send(chat_id, f"🔒 بخش مدیریت به‌خاطر چند رمز اشتباه قفله؛ {max(1, left // 60)} دقیقه دیگه دوباره تلاش کن.")
        except Exception:
            pass
        return
    state["pin_pending"] = {"data": "rescue:poshtiban", "chat_id": chat_id, "msg_id": None}
    try:
        send(chat_id, "🔐 برای «ساخت رمز تازه برای پشتیبان لولو»، رمز دومرحله‌ای (PIN) لولو رو بفرست:")
    except Exception:
        pass

def is_sensitive_action(data):
    """کارهای حساس پنل که PIN می‌خوان. تأیید/رد ساده آگهی (pub:/rej:) جزوشان نیست."""
    return data == "own:toggle" or data.startswith(
        ("unblk:", "gact:", "gdeact:", "blk:",
         # روتین‌های خودکار: تاگل، اجرای فوری، توقف اضطراری، تنظیم محتوا و افزودن به صف.
         "rt:tgl:", "rt:run:", "rt:stopall", "rt:resumeall", "rt:setup", "rt:add:"))

def pin_gate(state, chat_id, msg_id, data):
    """دروازه PIN برای کارهای حساس؛ True یعنی کار انجام شود.
    اگه PIN تنظیم شده ولی نشست باز نیست، کار نگه داشته می‌شه (pin_pending در
    state) و از مالک خواسته می‌شه PIN رو بفرسته. اگه PIN هنوز تنظیم نشده، کار
    مثل قبل انجام می‌شه و فقط یک بار یادآوری /setpin می‌ره."""
    s = load_settings()
    if not pin_is_set(s):
        if not s.get("pin_reminded"):
            s["pin_reminded"] = True
            save_settings(s)
            try:
                send(chat_id, "🔐 <b>یادآوری امنیتی:</b> برای محافظت از پنل مدیریت، با دستور /setpin یه رمز دومرحله‌ای (PIN) بذار؛ از اون به بعد کارهای حساس پنل بدون رمز انجام نمی‌شن.")
            except Exception:
                pass
        return True
    if pin_session_open(s):
        return True
    left = pin_lock_remaining()
    if left > 0:
        try:
            send(chat_id, f"🔒 بخش مدیریت به‌خاطر چند رمز اشتباه قفله؛ {max(1, left // 60)} دقیقه دیگه دوباره تلاش کن.")
        except Exception:
            pass
        return False
    state["pin_pending"] = {"data": data, "chat_id": chat_id, "msg_id": msg_id}
    try:
        send(chat_id, "🔐 برای این کار، رمز دومرحله‌ای (PIN) رو بفرست:")
    except Exception:
        pass
    return False

def handle_pin_pending(state, msg, text):
    """متن مالک وقتی یه کار حساس منتظر PINه: بررسی رمز و انجام همون کار نگه‌داشته‌شده."""
    chat_id = msg["chat"]["id"]
    pend = state.get("pin_pending") or {}
    if not (text or "").strip():
        send(chat_id, "🔐 رمز (PIN) رو به‌صورت متن بفرست:")
        return
    status = pin_verify(text)
    if status == "locked":
        state.pop("pin_pending", None)
        left = pin_lock_remaining()
        send(chat_id, f"🔒 رمز اشتباه بود؛ بخش مدیریت ۱۵ دقیقه قفل شد ({max(1, left // 60)} دقیقه مونده). بعد از باز شدن قفل، دوباره اون کار رو بزن و رمز رو بفرست.")
        return
    if status == "wrong":
        left_tries = PIN_MAX_FAILS - int(load_settings().get("pin_fails") or 0)
        send(chat_id, f"❌ رمز اشتباهه. {left_tries} فرصت دیگه داری؛ دوباره بفرست:")
        return
    if status == "noset":
        state.pop("pin_pending", None)
        return
    pin_open_session()
    state.pop("pin_pending", None)
    send(chat_id, "✅ رمز درسته؛ نشست امن برای ۳۰ دقیقه باز شد.")
    data = pend.get("data")
    if data == "rescue:poshtiban":
        start_rescue_flow(state, chat_id)
    elif data:
        handle_owner_callback(None, pend.get("chat_id", chat_id), pend.get("msg_id"), data)

def start_setpin(state, chat_id):
    """شروع /setpin: بار اول مستقیم رمز تازه؛ برای تغییر، اول رمز فعلی."""
    s = load_settings()
    if pin_is_set(s):
        left = pin_lock_remaining()
        if left > 0:
            send(chat_id, f"🔒 بخش مدیریت قفله؛ {max(1, left // 60)} دقیقه دیگه برای عوض‌کردن رمز تلاش کن.")
            return
        state["pin_flow"] = {"stage": "current", "chat_id": chat_id}
        send(chat_id, "🔐 برای عوض‌کردن رمز، اول PIN فعلی رو بفرست:")
    else:
        state["pin_flow"] = {"stage": "new", "chat_id": chat_id}
        send(chat_id, "🔐 یه رمز (PIN) چهار تا شش رقمی انتخاب کن و بفرست:\n(این رمز برای کارهای حساس پنله؛ یه جای امن یادداشتش کن.)")

def handle_pin_flow(state, msg, text):
    """متن مالک در جریان /setpin (تنظیم یا تغییر رمز)."""
    chat_id = msg["chat"]["id"]
    flow = state.get("pin_flow") or {}
    if not (text or "").strip():
        send(chat_id, "🔐 رمز (PIN) رو به‌صورت متن بفرست:")
        return
    if flow.get("stage") == "current":
        status = pin_verify(text)
        if status == "ok":
            state["pin_flow"] = {"stage": "new", "chat_id": chat_id}
            send(chat_id, "✅ درسته. حالا PIN تازه (چهار تا شش رقم) رو بفرست:")
        elif status == "locked":
            state.pop("pin_flow", None)
            left = pin_lock_remaining()
            send(chat_id, f"🔒 رمز اشتباه بود و بخش مدیریت قفل شد؛ {max(1, left // 60)} دقیقه دیگه تلاش کن.")
        else:
            state.pop("pin_flow", None)
            send(chat_id, "❌ رمز فعلی اشتباه بود؛ تغییر رمز لغو شد. با /setpin دوباره شروع کن.")
        return
    if not pin_valid_format(text):
        send(chat_id, "⚠️ رمز باید فقط عدد و بین ۴ تا ۶ رقم باشه؛ دوباره بفرست:")
        return
    pin_store(text)
    state.pop("pin_flow", None)
    print("PIN: set/changed by owner", flush=True)
    send(chat_id, "✅ <b>رمز دومرحله‌ای تنظیم شد.</b>\nاز این به بعد کارهای حساس پنل (روشن/خاموش‌کردن انتشار خودکار، لیست سیاه، فعال/غیرفعال‌کردن گروه‌ها) فقط با این رمز انجام می‌شن و بعد از هر بار وارد کردنش، نشست امن ۳۰ دقیقه باز می‌مونه.")

def esc(x):
    return html.escape(str(x or ""))

def norm_title(t):
    t = (t or "").lower()
    t = t.replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
    return re.sub(r"\s+", " ", t).strip()

def ad_text(ad):
    if ad.get("model"):
        body = (f"🚗 مدل: {ad.get('model','')}\n"
                f"📅 سال ساخت: {ad.get('year','')}\n"
                f"🛣 کارکرد: {ad.get('mileage','')} کیلومتر\n"
                f"⚠️ تصادف: {ad.get('accident','')}\n"
                + (f"{ad.get('desc','')}\n" if ad.get('desc') else ""))
        place = f"🏙 شهر: {ad.get('city','')}\n"
    else:
        body = f"{ad.get('desc','')}\n" if ad.get('desc') else ""
        place = f"🏙 شهر: {ad.get('city','')} — 📍 {ad.get('area','')}\n"
    title = ad.get("title") or ad.get("model") or ""
    extra = ""
    if ad.get("ptype"):
        extra += f"🏠 نوع ملک: {ad['ptype']}\n"
    if ad.get("size"):
        extra += f"📐 متراژ: {ad['size']} متر\n"
    if ad.get("rooms") and ad.get("rooms") != "—":
        extra += f"🚪 اتاق: {ad['rooms']}\n"
    if ad.get("floor") and ad.get("floor") != "—":
        extra += f"🏢 طبقه: {ad['floor']}\n"
    cat_clean = ad.get("category", "")
    for ch in "🏠🏡🏘🏪🌳📦🚗🛵🛋💼🔧🗂️ ":
        cat_clean = cat_clean.replace(ch, "_") if ch == " " else cat_clean.replace(ch, "")
    cat_clean = cat_clean.strip("_")
    tags = f"#{ad.get('city','')} #{cat_clean} #کار_و_زندگی_در_آلمان"
    # خط هشدار فقط در متن نمایشی است؛ در فیلدهای خام آگهی و چک‌های خودکار دخالت نمی‌کند.
    warn = f"{SCAM_WARNING}\n" if ad.get("category") in SCAM_WARNING_CATS else ""
    rent_line = f"🔁 {ad['deal_type']}\n" if ad.get("deal_type") else ""
    title_line = f"<b>{title}</b>\n" if title else ""
    return (f"{ad.get('category','')}\n"
            f"{rent_line}"
            f"{title_line}"
            f"{body}"
            f"{extra}"
            f"💶 قیمت: {ad.get('price','')}\n"
            f"{place}"
            f"📞 تماس: {ad.get('contact','')}\n"
            f"🔖 کد آگهی: {ad['code']}\n"
            + (f"🆔 شناسه آگهی‌دهنده: {ad['member_id']}\n" if ad.get("member_id") else "")
            + f"{warn}"
            + f"{tags}\n"
            f"➖➖➖➖➖➖\n"
            f"🌿 کار و زندگی در آلمان: {'@' + ad['group_username'] if ad.get('group_username') else GROUP}\n"
            f"🤖 ثبت آگهی: @KarVaZendegiBot")

STAMP_FONT = "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf"

def _stamp_layer(W, H):
    from PIL import Image, ImageDraw, ImageFont
    fs = max(30, int(W * 0.105))
    font = ImageFont.truetype(STAMP_FONT, fs)
    label = "از دسترس خارج شد"
    meas = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = meas.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = int(fs * 0.55), int(fs * 0.40)
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    layer = Image.new("RGBA", (bw + 24, bh + 24), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    red = (198, 0, 0, 228)
    ld.rounded_rectangle([5, 5, bw + 19, bh + 19], radius=20, outline=red, width=max(2, fs // 22))
    ld.text((12 + pad_x - bbox[0], 12 + pad_y - bbox[1]), label, font=font, fill=red)
    layer = layer.rotate(16, expand=True, resample=Image.BICUBIC)
    x = (W - layer.width) // 2
    y = max(8, (H - layer.height) // 3)
    return layer, x, y


def stamp_photo_bytes(img_bytes):
    """مهر قرمز «از دسترس خارج شد» رو مثل مهر روی کاغذ، کج و درشت روی عکس می‌کوبه."""
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    W, H = img.size
    layer, x, y = _stamp_layer(W, H)
    base = img.convert("RGBA")
    base.alpha_composite(layer, (x, y))
    buf = io.BytesIO()
    base.convert("RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue()


def stamp_gif_bytes(img_bytes):
    """مهر قرمز ضربان‌دار: رنگش کم و زیاد می‌شود، انگار در حال حرکته."""
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    W, H = img.size
    layer, x, y = _stamp_layer(W, H)
    base = img.convert("RGBA")
    frames = []
    for a in (110, 160, 210, 255, 210, 160):
        la = layer.copy()
        la.putalpha(la.split()[3].point(lambda v: v * a // 255))
        fr = base.copy()
        fr.alpha_composite(la, (x, y))
        frames.append(fr.convert("RGB"))
    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=140, loop=0)
    return buf.getvalue()

def download_file(file_id):
    r = api("getFile", file_id=file_id)
    path = (r.get("result") or {}).get("file_path")
    if not path:
        return None
    with urllib.request.urlopen("https://api.telegram.org/file/bot" + TOKEN + "/" + path, timeout=60) as resp:
        return resp.read()

def api_upload(method, params, file_field, filename, data_bytes):
    import requests
    data = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
            for k, v in params.items() if v is not None}
    r = requests.post(API + method, data=data,
                      files={file_field: (filename, data_bytes)}, timeout=90)
    return r.json()

def publish_ad(ad):
    """انتشار آگهی در گروه خودش با همان قالب همیشگی؛ ذخیره در published و حذف از pending."""
    code = ad["code"]
    target = ad.get("group_chat_id") or GROUP_CHAT_ID
    photos = ad.get("photos") or ([ad["photo"]] if ad.get("photo") else [])
    video = ad.get("video")
    photo = photos[0] if photos else None
    text = ad_text(ad)
    res = {}
    try:
        if video and not photos:
            res = api("sendVideo", chat_id=target, video=video,
                      caption=text, parse_mode="HTML")
        elif len(photos) >= 2:
            media = [{"type": "photo", "media": p} for p in photos[:10]]
            media[0].update({"caption": text, "parse_mode": "HTML"})
            if video:
                media.append({"type": "video", "media": video})
            res = api("sendMediaGroup", chat_id=target, media=media)
            if res.get("ok"):
                res = {"ok": True, "result": res["result"][0]}
        elif photo:
            res = api("sendPhoto", chat_id=target, photo=photo,
                      caption=text, parse_mode="HTML")
        else:
            cards = load(CARDS_F, {})
            card = cards.get(ad.get("category", ""))
            if card:
                res = api("sendPhoto", chat_id=target, photo=card,
                          caption=text, parse_mode="HTML")
                photo = card
            else:
                res = api("sendMessage", chat_id=target, text=text,
                          parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        print("publish error:", e, flush=True)
        return False, ""
    if not res.get("ok"):
        return False, ""
    mid = res["result"]["message_id"]
    uname = ad.get("group_username")
    if not uname:
        g = find_group(target)
        if g:
            uname = g.get("username")
    if uname:
        link = f"https://t.me/{uname}/{mid}"
    elif str(target).startswith("-100"):
        link = f"https://t.me/c/{str(target)[4:]}/{mid}"
    else:
        link = ""
    published = load(PUBLISHED_F, [])
    rec = dict(ad)
    rec["status"] = "published"
    rec["link"] = link
    rec["group_msg_id"] = mid
    rec["text"] = text
    rec["has_photo"] = bool(photo)
    published.append(rec)
    save(PUBLISHED_F, published)
    pending = load(PENDING_F, [])
    save(PENDING_F, [a for a in pending if a.get("code") != code])
    try:
        send(ad["user_id"],
             f"🎉 آگهی‌ات با کد <b>{code}</b> در گروه منتشر شد!\n{link}\n\n"
             "🔒 <b>یه نکته مهم:</b> هر وقت آگهی‌ت <b>فروخته شد، اجاره رفت یا به نتیجه رسید</b>، "
             "حتماً دکمه زیر رو بزن. آگهی‌ت بسته می‌شه و <b>شماره تلفن و آیدی تلگرامت از روی آگهی "
             "برداشته می‌شه</b> تا دیگه کسی برای اون آگهی مزاحمت نشه.",
             kb([[("✅ فروخته شد / اجاره رفت — بستن آگهی", f"sold:{code}")]]))
    except Exception:
        pass
    return True, link

def auto_check(ad):
    """بررسی خودکار آگهی؛ لیست دلیل‌های نگه‌داشتن برمی‌گردونه (خالی = قبول)."""
    reasons = []
    title = (ad.get("title") or ad.get("model") or "").strip()
    desc = (ad.get("desc") or "").strip()
    if ad.get("city") == "🇮🇷 کل ایران" and not desc:
        reasons.append("برای «کل ایران» نوشتن توضیحات با اسم شهر لازمه.")
    if not (ad.get("price") or "").strip():
        reasons.append("قیمت وارد نشده است.")
    if not ad.get("model") and not (ad.get("area") or "").strip():
        reasons.append("محله/آدرس حدودی وارد نشده است.")
    contact = (ad.get("contact") or "").strip()
    digits = re.sub(r"\D", "", contact)
    if not (len(digits) >= 7 or re.search(r"@[A-Za-z0-9_]{5,}", contact)):
        reasons.append("راه تماس معتبر نیست (شماره تلفن یا آیدی تلگرام لازم است).")
    full = "\n".join(str(ad.get(k) or "") for k in
                     ("title", "desc", "price", "area", "contact", "model", "accident"))
    low = full.lower()
    for m in re.findall(r"(https?://[^\s]+|www\.[^\s]+)", low):
        if "t.me" not in m and "telegram.me" not in m:
            reasons.append("در متن آگهی لینک خارجی هست (فقط لینک تلگرام مجاز است).")
            break
    for w in BANNED_WORDS:
        if w.lower() in low:
            reasons.append("در متن آگهی کلمه یا عبارت ممنوع هست.")
            break
    return reasons

def ad_fingerprint(ad):
    """اثر انگشت آگهی از مشخصات اصلیش؛ برای گرفتن آگهی تکراری، حتی با عنوان عوض‌شده."""
    parts = []
    # عنوان و توضیح عمداً توی اثر انگشت نیستن؛ متن آزادن و با عوض‌کردنشون
    # نباید بشه همون آگهی رو دوباره گذاشت. مشخصات سخت ملاکن.
    for k in ("category", "deal_type", "ptype", "city", "price", "area",
              "size", "rooms", "model", "year", "mileage", "contact"):
        parts.append(norm_title(str(ad.get(k) or "")))
    return "|".join(parts)

def find_duplicate(ad):
    """اگه همین آگهی از همین کاربر همین حالا فعال یا توی صف بررسی باشه، برش می‌گردونه.

    قانون ماهان: آگهی‌های مختلف نامحدودن، ولی یه آگهی فقط یه بار. تا وقتی
    آگهی قبلی بازه (بسته/فروخته نشده) دوباره نمی‌شه گذاشتش."""
    fp = ad_fingerprint(ad)
    if not fp.replace("|", ""):
        return None, None
    for p in load(PUBLISHED_F, []):
        if p.get("user_id") == ad.get("user_id") and p.get("status") == "published" \
           and ad_fingerprint(p) == fp:
            return p, "published"
    for p in load(PENDING_F, []):
        if p.get("user_id") == ad.get("user_id") and ad_fingerprint(p) == fp:
            return p, "pending"
    return None, None

def ad_plain_text(ad):
    lines = [f"🏙 شهر: {ad.get('city')}", f"🗂 دسته: {ad.get('category')}"]
    if ad.get("deal_type"):
        lines.append(f"🔁 نوع آگهی: {ad['deal_type']}")
    for key, _q in questions_for(ad.get("category"), ad.get("ptype")):
        if ad.get(key):
            lines.append(f"{LABELS.get(key, key)}: {ad.get(key)}")
    n = len(ad.get("photos") or [])
    lines.append(f"🖼 عکس: {n} تا" if n else "🖼 عکس: ندارد")
    if ad.get("video"):
        lines.append("🎬 فیلم: دارد")
    return "\n".join(lines)

def notify_owner_pending(ad, reasons):
    oid = load_settings().get("owner_id")
    if not oid:
        return
    why = "\n".join(f"• {esc(r)}" for r in reasons) or "• انتشار خودکار خاموش است."
    grp_line = f"\n👥 گروه: {esc(ad['group_title'])}" if ad.get("group_title") else ""
    text = (f"🕐 <b>آگهی در صف انتظار — {esc(ad['code'])}</b>\n"
            f"👤 ثبت‌کننده: {esc(ad.get('member_id'))}"
            + (f" (@{esc(ad.get('username'))})" if ad.get("username") else "")
            + grp_line
            + f"\n\n{esc(ad_plain_text(ad))}\n\n⚠️ <b>دلیل نگه‌داشتن:</b>\n{why}")
    rows = [[("✅ انتشار", f"pub:{ad['code']}"), ("❌ رد", f"rej:{ad['code']}")],
            [("🚫 رد و بلاک", f"blk:{ad['code']}")]]
    try:
        send(oid, text, kb(rows))
    except Exception as e:
        print("owner notify error:", e, flush=True)

def stats_text():
    s = load_settings()
    published = load(PUBLISHED_F, [])
    pending = load(PENDING_F, [])
    users = load(USERS_F, {})
    today = datetime.date.today().isoformat()
    n_today = sum(1 for p in published
                  if datetime.datetime.fromtimestamp(int(p.get("ts") or 0)).date().isoformat() == today)
    return ("📊 <b>آمار ربات آگهی</b>\n\n"
            f"📅 منتشرشده امروز: <b>{n_today}</b>\n"
            f"📰 کل منتشرشده: <b>{len(published)}</b>\n"
            f"🕐 در صف انتظار: <b>{len(pending)}</b>\n"
            f"👥 کاربران ثبت‌شده: <b>{len(users)}</b>\n"
            f"🚫 لیست سیاه: <b>{len(s.get('blacklist', []))}</b> نفر\n"
            f"⚙️ انتشار خودکار: <b>{'روشن ✅' if s.get('auto_publish', True) else 'خاموش ⏸'}</b>")

# ——— گفت‌وگوی متنی با مالک (فقط چت خصوصی مالک، خارج از جریان ثبت آگهی) ———
def chat_norm(t):
    """نرمال‌سازی متن برای تطبیق قصد: یکدست‌کردن حروف عربی، نیم‌فاصله و نشانه‌ها."""
    t = (t or "").lower()
    t = t.replace("ي", "ی").replace("ك", "ک")
    t = t.replace("أ", "ا").replace("إ", "ا").replace("ؤ", "و")
    t = re.sub(r"[ً-ٰٓ]", "", t)  # اعراب و تنوین
    t = t.replace("‌", " ").replace("ـ", "")
    t = re.sub(r"[؟?!.,،؛:«»\"'()…/\\]", " ", t)
    return re.sub(r"\s+", " ", t).strip()

def chat_counts():
    """عددهای واقعی از فایل‌ها: منتشرشده امروز، کل منتشرشده، تعداد صف انتظار."""
    published = load(PUBLISHED_F, [])
    pending = load(PENDING_F, [])
    today = datetime.date.today().isoformat()
    n_today = sum(1 for p in published
                  if datetime.datetime.fromtimestamp(int(p.get("ts") or 0)).date().isoformat() == today)
    return n_today, len(published), len(pending)

def owner_chat_reply(raw_text):
    """جواب گفت‌وگویی لولو به متن آزاد مالک؛ کوتاه، گرم و بر پایه داده واقعی."""
    t = chat_norm(raw_text)
    padded = f" {t} "

    def has(*words):
        return any(w in t for w in words)

    n_today, n_total, n_pending = chat_counts()
    if has("خداحافظ", "خدانگهدار", "بای بای", "فعلا") or " بای " in padded:
        return "خداحافظ ماهان جان 👋🌿 هر وقت کاری داشتی من همینجام، فقط صدام کن."
    if has("چی کار می تونی", "چیکار می تونی", "چه کار می تونی", "چی کار میتونی",
           "چه کاری می تونی", "چی بلدی", "راهنما", "کمک"):
        return ("من لولوام 🤖 این کارها رو بلدم:\n"
                "📝 ثبت آگهی از اعضا، بررسی خودکار و انتشارش توی گروه\n"
                "🕐 نگه‌داشتن آگهی‌های مشکوک توی صف تا خودت با دکمه تصمیم بگیری\n"
                "📊 گفتن وضعیت و آمار آگهی‌ها؛ کافیه بپرسی «وضعیت چیه؟»\n"
                "🎛 برای مدیریت کامل هم /panel رو داری.\n"
                "🆘 و اگه رمز پشتیبان لولو رو فراموش کردی، با /resetposhtiban از همین‌جا براش رمز تازه بساز (با رمز لولو).\n"
                "هر وقت خواستی صدام کن 🌿")
    if has("وضعیت", "چه خبر", "چطوره", "اوضاع"):
        return (f"من زنده و سر حالم، دارم کار می‌کنم 😊🌿\n"
                f"📅 آگهی منتشرشده امروز: <b>{n_today}</b>\n"
                f"📰 کل آگهی‌های منتشرشده: <b>{n_total}</b>\n"
                f"🕐 آگهی در صف انتظار: <b>{n_pending}</b>\n"
                "اگه آگهی‌ای نیاز به تصمیمت داشته باشه، همون موقع با دکمه‌هاش برات می‌فرستم.")
    if has("چند آگهی", "چندتا آگهی", "چند تا آگهی", "تعداد آگهی"):
        return (f"📅 امروز <b>{n_today}</b> آگهی منتشر شده و در کل تا حالا <b>{n_total}</b> آگهی منتشر کردم.\n"
                f"🕐 الان <b>{n_pending}</b> آگهی هم توی صف انتظارن.")
    if has("مرسی", "ممنون", "تشکر", "دستت درد نکنه", "لطف داری", "قربانت", "سپاس"):
        return "خواهش می‌کنم ماهان جان 🌿 وظیفه‌مه؛ همیشه در خدمتم 😊"
    if has("چطوری", "خوبی", "احوالت", "خوب هستی"):
        return "خوبم، مرسی که پرسیدی 😊 سر حالم و دارم آگهی‌ها رو مدیریت می‌کنم. تو چطوری ماهان جان؟ 🌿"
    if has("سلام", "درود", "صبح بخیر", "ظهر بخیر", "عصر بخیر", "شب بخیر"):
        return "سلام ماهان جان 👋😊 خوشحالم صدات رو می‌شنوم. چه کمکی از دستم برمیاد؟ 🌿"
    return ("راستش اینو دقیق نفهمیدم ماهان جان 😅 ولی این‌ها رو خوب بلدم:\n"
            "• بپرس «وضعیت چیه» تا آمار واقعی آگهی‌ها رو بگم\n"
            "• بپرس «چند آگهی منتشر شده»\n"
            "• بپرس «چی کار می‌تونی بکنی»\n"
            "🎛 برای مدیریت کامل هم دستور /panel هست.")

def panel_markup():
    s = load_settings()
    toggle = "⏸ توقف انتشار خودکار" if s.get("auto_publish", True) else "▶️ روشن‌کردن انتشار خودکار"
    return kb([[(toggle, "own:toggle")],
               [("📊 آمار", "own:stats")],
               [("📋 صف انتظار", "own:queue")],
               [("👥 گروه‌ها", "own:groups")],
               [("🗓 روتین‌های خودکار", "rt:panel")],
               [("🚫 لیست سیاه", "own:blacklist")]])

def show_groups(chat_id, msg_id=None):
    groups = load_settings().get("groups", [])
    lines = ["👥 <b>گروه‌های ربات</b>\n"]
    rows = []
    if not groups:
        lines.append("هنوز هیچ گروهی ثبت نشده.")
    for g in groups:
        name = esc(group_name(g))
        if g.get("active"):
            lines.append(f"✅ {name} — فعال")
            rows.append([(f"🚫 غیرفعال‌کردن {group_name(g)}", f"gdeact:{g['chat_id']}")])
        else:
            lines.append(f"⏸ {name} — غیرفعال")
            rows.append([(f"✅ فعال‌کردن {group_name(g)}", f"gact:{g['chat_id']}")])
    lines.append("\n➕ <b>افزودن گروه تازه:</b> کافیه ربات رو به گروهت اضافه کنی و داخل همون گروه دستور /activate رو بفرستی؛ فقط خودت (مالک) می‌تونی فعالش کنی.")
    rows.append([("🔙 برگشت به پنل", "own:panel")])
    text = "\n".join(lines)
    if msg_id:
        edit(chat_id, msg_id, text, kb(rows))
    else:
        send(chat_id, text, kb(rows))

def show_panel(chat_id, msg_id=None):
    if pin_is_set():
        pin_line = "\n🔐 رمز دومرحله‌ای: <b>فعال ✅</b> (تغییر با /setpin)"
    else:
        pin_line = "\n🔐 رمز دومرحله‌ای: <b>تنظیم نشده</b> — با /setpin فعالش کن."
    text = ("🎛 <b>پنل مدیریت ربات آگهی</b>\nاینجا فقط شما به‌عنوان مالک دسترسی دارید."
            + pin_line)
    if msg_id:
        edit(chat_id, msg_id, text, panel_markup())
    else:
        send(chat_id, text, panel_markup())

def try_owner_claim(msg):
    """ثبت مالک: فقط یوزرنیم دقیق مالک و فقط وقتی هنوز مالکی ثبت نشده."""
    if not sender_is_human(msg.get("from")) or msg.get("sender_chat"):
        return  # دیوار ۱: ربات یا فرستنده کانال/ناشناس نمی‌تونه مالکیت ثبت کنه.
    s = load_settings()
    if s.get("owner_id"):
        return
    if (msg["from"].get("username") or "").lower() != OWNER_USERNAME.lower():
        return
    s["owner_id"] = int(msg["from"]["id"])
    save_settings(s)
    send(msg["chat"]["id"],
         "👑 <b>مالکیت ربات ثبت شد.</b>\n\n"
         "از این به بعد همه کنترل‌های مدیریتی ربات فقط و فقط با آیدی شما کار می‌کنه.\n"
         "برای باز کردن پنل مدیریت روی /panel بزن.")

def handle_owner_callback(cq, chat_id, msg_id, data):
    """همه دکمه‌های مدیریتی؛ قبل از رسیدن به اینجا آیدی مالک چک شده."""
    if data.startswith("rt:"):
        # دکمه‌های روتین‌های خودکار (routines.py) — خطاش هرگز پنل رو نمی‌خوابونه.
        try:
            import routines
            routines.handle_callback(chat_id, msg_id, data)
        except Exception as e:
            print("routines callback failed:", e, flush=True)
        return
    s = load_settings()
    if data == "own:toggle":
        s["auto_publish"] = not s.get("auto_publish", True)
        save_settings(s)
        show_panel(chat_id, msg_id)
        return
    if data == "own:panel":
        show_panel(chat_id, msg_id)
        return
    if data == "own:groups":
        show_groups(chat_id, msg_id)
        return
    if data.startswith(("gdeact:", "gact:")):
        cid = int(data.split(":", 1)[1])
        for g in s.get("groups", []):
            if int(g.get("chat_id", 0)) == cid:
                g["active"] = data.startswith("gact:")
        save_settings(s)
        show_groups(chat_id, msg_id)
        return
    if data == "own:stats":
        edit(chat_id, msg_id, stats_text(), kb([[("🔙 برگشت به پنل", "own:panel")]]))
        return
    if data == "own:queue":
        pending = load(PENDING_F, [])
        if not pending:
            edit(chat_id, msg_id, "📋 صف انتظار خالیه. 🌿",
                 kb([[("🔙 برگشت به پنل", "own:panel")]]))
            return
        lines = ["📋 <b>صف انتظار:</b>\n"]
        rows = []
        for a in pending:
            lines.append(f"🔖 {esc(a['code'])} — {esc(a.get('title') or a.get('model') or '')} ({esc(a.get('member_id'))})")
            rows.append([(f"✅ {a['code']}", f"pub:{a['code']}"), (f"❌ {a['code']}", f"rej:{a['code']}")])
        rows.append([("🔙 برگشت به پنل", "own:panel")])
        edit(chat_id, msg_id, "\n".join(lines), kb(rows))
        return
    if data == "own:blacklist":
        bl = s.get("blacklist", [])
        if not bl:
            edit(chat_id, msg_id, "🚫 لیست سیاه خالیه.",
                 kb([[("🔙 برگشت به پنل", "own:panel")]]))
            return
        users = load(USERS_F, {})
        inv = {v: k for k, v in users.items()}
        lines = ["🚫 <b>لیست سیاه:</b>\n"]
        rows = []
        for uid in bl:
            mid_lbl = inv.get(str(uid), "")
            lines.append(f"• {esc(mid_lbl)} — آیدی عددی: {uid}")
            rows.append([(f"♻️ رفع بلاک {mid_lbl or uid}", f"unblk:{uid}")])
        rows.append([("🔙 برگشت به پنل", "own:panel")])
        edit(chat_id, msg_id, "\n".join(lines), kb(rows))
        return
    if data.startswith("unblk:"):
        uid = int(data.split(":", 1)[1])
        s["blacklist"] = [x for x in s.get("blacklist", []) if int(x) != uid]
        save_settings(s)
        edit(chat_id, msg_id, "♻️ کاربر از لیست سیاه خارج شد.",
             kb([[("🚫 لیست سیاه", "own:blacklist")], [("🔙 پنل", "own:panel")]]))
        return
    if data.startswith(("pub:", "rej:", "blk:")):
        action, code = data.split(":", 1)
        pending = load(PENDING_F, [])
        ad = next((a for a in pending if a.get("code") == code), None)
        if not ad:
            edit(chat_id, msg_id, "این آگهی دیگه توی صف نیست (قبلاً تصمیم گرفته شده).")
            return
        if action == "pub":
            ok, link = publish_ad(ad)
            if ok:
                edit(chat_id, msg_id, f"✅ آگهی <b>{esc(code)}</b> منتشر شد.\n{link}")
            else:
                edit(chat_id, msg_id,
                     f"⚠️ انتشار آگهی <b>{esc(code)}</b> ناموفق بود؛ توی صف موند تا دوباره تلاش کنی.")
            return
        reasons = ad.get("hold_reasons") or []
        reason_txt = "؛ ".join(reasons) if reasons else "توسط مدیریت تأیید نشد."
        save(PENDING_F, [a for a in pending if a.get("code") != code])
        tail = ""
        if action == "blk":
            if int(ad["user_id"]) not in [int(x) for x in s.get("blacklist", [])]:
                s.setdefault("blacklist", []).append(int(ad["user_id"]))
                save_settings(s)
            tail = " و کاربر به لیست سیاه اضافه شد 🚫"
        try:
            send(ad["user_id"],
                 f"سلام 🌿 آگهی‌ات با کد <b>{esc(code)}</b> منتشر نشد.\n\nدلیل: {esc(reason_txt)}\n\n"
                 "اگه خواستی اصلاحش کنی، با /start دوباره بفرست. ممنون 🙏")
        except Exception:
            pass
        edit(chat_id, msg_id, f"❌ آگهی <b>{esc(code)}</b> رد شد{tail}.")
        return

def questions_for(category, ptype=None):
    if category in VEHICLE_CATS:
        return VEHICLE_QUESTIONS
    if category in HOUSING_CATS:
        if ptype == "آپارتمان":
            return HOUSING_APT_QUESTIONS
        return HOUSING_QUESTIONS
    return QUESTIONS

def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default

def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)

def api(method, **params):
    data = urllib.parse.urlencode(
        {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
         for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(API + method, data=data)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def kb(rows):
    def btn(t, d):
        if isinstance(d, str) and d.startswith("url:"):
            return {"text": t, "url": d[4:], "style": "primary"}
        b = {"text": t, "callback_data": d}
        # قانون رنگ ماهان: همه دکمه‌های انتخاب آبی تلگرامی؛ فقط برگشت و رد/مسدود قرمز می‌مونن تا چشم بگیرتشون.
        if d == "back" or (isinstance(d, str) and d.startswith(("rej:", "blk:"))):
            b["style"] = "danger"
        else:
            b["style"] = "primary"
        return b
    return {"inline_keyboard": [[btn(t, d) for t, d in row] for row in rows]}

BACK_TEXT = "↩️ برگشت به عقب"
NEWAD_TEXT = "➕ ثبت آگهی تازه"

def back_keyboard():
    return {"keyboard": [[{"text": NEWAD_TEXT, "style": "primary"}],
                         [{"text": BACK_TEXT, "style": "danger"}]],
            "resize_keyboard": True, "is_persistent": True}

GROUP_CHAT_ID = -1005705129030
GROUP_LINK = "https://t.me/KarVaZendegiAlman"

# ——— دروازه خانواده: گروه مادر «کار و زندگی در آلمان» ———
# تصمیم ماهان (اصلاحیه 2026-12-29 ساعت 23:15): همه گروه‌ها و کانال‌های او
# یه خانواده‌ان و گروه «کار و زندگی در آلمان» (@KarVaZendegiAlman) گروه
# مادر این خانواده‌ست — نه کانال تبلیغات. هر کسی وارد گروه‌های دروازه‌دار
# می‌شه، برای پیام گذاشتن باید عضو گروه مادر هم باشه. لولو عضو تازه رو تا
# وقتی عضو گروه مادر نشده ساکت (mute) نگه می‌داره و با یه اطلاعیه دوستانه
# و دکمه «✅ عضو شدم» راهنماییش می‌کنه. همه فراخوانی‌های محدود/آزاد کردن
# داخل try/except با لاگه تا اگه لولو هنوز توی گروهی ادمین نشده بود، ربات
# کرش نکنه و جریان آگهی‌ها سالم بمونه. لولو توی گروه مادر ادمینه، پس
# چک عضویت اون‌جا همیشه کار می‌کنه.
MOTHER_CHAT = GROUP_CHAT_ID   # -1005705129030 — @KarVaZendegiAlman
MOTHER_LINK = GROUP_LINK      # https://t.me/KarVaZendegiAlman
GATED_GROUPS = {
    -1002060712544,   # @Hamsarrr — دوستیابی و ازدواج
    -1001977851975,   # @Hamburgiraniha — اطلاعات هامبورگ
}
_GATE_NO_SEND = {
    "can_send_messages": False, "can_send_audios": False,
    "can_send_documents": False, "can_send_photos": False,
    "can_send_videos": False, "can_send_video_notes": False,
    "can_send_voice_notes": False, "can_send_polls": False,
    "can_send_other_messages": False, "can_add_web_page_previews": False,
}
_gate_notice_ts = {}   # (chat_id, user_id) -> زمان آخرین اطلاعیه (سقف ۱ ساعت برای چک پیام‌ها)
_gate_notices = {}     # (chat_id, user_id) -> message_id اطلاعیه

def _is_mother_member(user_id):
    """عضویت در گروه مادر؛ restricted با is_member هم عضو حساب می‌شه.
    روی خطای API True برمی‌گرده تا کسی اشتباهی قفل نشه — هم‌سبک
    is_group_member."""
    try:
        r = api("getChatMember", chat_id=MOTHER_CHAT, user_id=user_id)
        res = r.get("result") or {}
        if res.get("status") in ("member", "administrator", "creator"):
            return True
        if res.get("status") == "restricted" and res.get("is_member"):
            return True
        return False
    except Exception as e:
        print("gate: mother member check failed:", user_id, e, flush=True)
        return True

def _gate_exempt(user_id, chat_id):
    """مالک و ادمین‌ها/سازنده همان گروه از دروازه معاف‌اند."""
    if user_id is None:
        return False
    if is_owner(user_id):
        return True
    try:
        r = api("getChatMember", chat_id=chat_id, user_id=user_id)
        return (r.get("result") or {}).get("status") in ("administrator", "creator")
    except Exception:
        return False

def _gate_restrict(chat_id, user_id):
    try:
        api("restrictChatMember", chat_id=chat_id, user_id=user_id,
            permissions=_GATE_NO_SEND)
        return True
    except Exception as e:
        print("gate: restrict failed (admin rights?):", chat_id, user_id, e, flush=True)
        return False

def _gate_unrestrict(chat_id, user_id):
    try:
        r = api("getChat", chat_id=chat_id)
        perms = (r.get("result") or {}).get("permissions") or {
            "can_send_messages": True, "can_send_audios": True,
            "can_send_documents": True, "can_send_photos": True,
            "can_send_videos": True, "can_send_video_notes": True,
            "can_send_voice_notes": True, "can_send_polls": True,
            "can_send_other_messages": True, "can_add_web_page_previews": True,
            "can_invite_users": True}
        api("restrictChatMember", chat_id=chat_id, user_id=user_id, permissions=perms)
        return True
    except Exception as e:
        print("gate: unrestrict failed (admin rights?):", chat_id, user_id, e, flush=True)
        return False

def gate_enforce(chat_id, user, force_notice=False):
    """اگه کاربر عضو گروه مادر نیست: محدودش کن و (با سقف زمانی) اطلاعیه بده.
    True یعنی کاربر پشت دروازه‌ست. هیچ استثنایی بیرون پرتاب نمی‌شه."""
    try:
        uid = (user or {}).get("id")
        if uid is None or user.get("is_bot"):
            return False
        if _gate_exempt(uid, chat_id):
            return False
        if _is_mother_member(uid):
            return False
        _gate_restrict(chat_id, uid)
        key = (int(chat_id), int(uid))
        now = time.time()
        if not force_notice and now - _gate_notice_ts.get(key, 0) < 3600:
            return True
        _gate_notice_ts[key] = now
        name = esc(user.get("first_name") or "دوست عزیز")
        text = (f"سلام <a href=\"tg://user?id={uid}\">{name}</a> 🌿\n"
                "همه گروه‌ها و کانال‌های ما <b>یه خانواده</b>‌ان و گروه «کار و زندگی در آلمان»، گروه مادر این خانواده‌ست.\n"
                "برای اینکه بتونی اینجا پیام بذاری، اول عضو گروه مادر شو:\n\n"
                "۱) روی دکمه «🏠 عضویت در گروه کار و زندگی در آلمان» بزن و عضو شو.\n"
                "۲) بعد دکمه «✅ عضو شدم» رو بزن تا دسترسی‌ت باز بشه.")
        rows = [[("🏠 عضویت در گروه کار و زندگی در آلمان", "url:" + MOTHER_LINK)],
                [("✅ عضو شدم", f"gate:check:{uid}")]]
        res = send(chat_id, text, kb(rows))
        if res.get("ok"):
            _gate_notices[key] = res["result"]["message_id"]
        return True
    except Exception as e:
        print("gate: enforce failed:", chat_id, e, flush=True)
        return False

def is_group_member(user_id, chat_id=GROUP_CHAT_ID):
    try:
        r = api("getChatMember", chat_id=chat_id, user_id=user_id)
        return (r.get("result") or {}).get("status") in ("member", "administrator", "creator")
    except Exception:
        return True

def join_prompt(chat_id, g=None, msg_id=None):
    title = group_name(g) if g else "کار و زندگی در آلمان"
    text = (f"سلام 👋 به ربات آگهی <b>کار و زندگی در آلمان</b> خوش اومدی.\n"
            f"برای ثبت آگهی، اول عضو گروه «{esc(title)}» شو؛ آگهی‌ات بعد از بررسی توی همون گروه منتشر می‌شه.\n\n"
            "۱) روی دکمه «عضویت در گروه» بزن و عضو شو.\n"
            "۲) بعد دکمه «✅ عضو شدم» رو بزن.")
    rows = []
    link = ("https://t.me/" + g["username"]) if g and g.get("username") else (GROUP_LINK if not g else None)
    if link:
        rows.append([("👥 عضویت در گروه", "url:" + link)])
    rows.append([("✅ عضو شدم", "join_check")])
    if msg_id:
        edit(chat_id, msg_id, text, kb(rows))
    else:
        send(chat_id, text, kb(rows))

def send(chat_id, text, markup=None):
    return api("sendMessage", chat_id=chat_id, text=text, reply_markup=markup,
               parse_mode="HTML", disable_web_page_preview=True)

def edit(chat_id, msg_id, text, markup=None):
    try:
        return api("editMessageText", chat_id=chat_id, message_id=msg_id, text=text,
                   reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        return send(chat_id, text, markup)

def goto_city_choice(state, chat_id, msg_id=None):
    sess = state["sessions"].get(str(chat_id)) or {"data": {}}
    sess["stage"] = "city"
    sess.setdefault("data", {})
    state["sessions"][str(chat_id)] = sess
    rows = [[(c, f"city:{c}")] for c in CITIES]
    rows.append([("✍️ شهر دیگر", "city:other")])
    rows.append([("🔍 جست‌وجوی آگهی", "search:start")])
    rows.append([("📋 آگهی‌های من", "myads")])
    rows.append([("🆘 پشتیبانی", "support:start")])
    text = ("سلام 👋 به ربات آگهی <b>کار و زندگی در آلمان</b> خوش اومدی.\n"
            "اینجا می‌تونی آگهی کار، مسکن و خرید و فروش ثبت کنی. آگهی‌ات بعد از بررسی، با یه کد داخل گروه منتشر می‌شه.\n"
            "اگه کاری با مدیریت داری، دکمه «🆘 پشتیبانی» رو بزن.\n\n"
            "اول <b>شهر</b> رو انتخاب کن:")
    if msg_id:
        edit(chat_id, msg_id, text, kb(rows))
    else:
        send(chat_id, text, kb(rows))
    if not sess.get("_kb"):
        sess["_kb"] = True
        send(chat_id, "⌨️ پایین صفحه دو دکمه ثابته: «➕ ثبت آگهی تازه» برای شروع یه آگهی جدید و دکمه قرمز «↩️ برگشت به عقب» برای یه قدم برگشتن.", back_keyboard())

def begin_with_group(state, chat_id, g, msg_id=None, user_id=None):
    """شروع جریان برای یک گروه مشخص: دروازه عضویت همان گروه، بعد انتخاب شهر."""
    state["sessions"][str(chat_id)] = {"stage": "gate", "group": int(g["chat_id"]), "data": {}}
    if user_id is not None and not is_group_member(user_id, int(g["chat_id"])):
        join_prompt(chat_id, g, msg_id)
        return
    goto_city_choice(state, chat_id, msg_id)

def start_flow(state, chat_id, msg_id=None, user_id=None):
    if user_id is not None and is_blacklisted(user_id):
        text = ("🌿 سلام. متأسفانه امکان ثبت آگهی برای حساب شما در این ربات فعال نیست.\n"
                "اگه فکر می‌کنی اشتباهی شده، با مدیریت گروه در تماس باش. 🙏")
        if msg_id:
            edit(chat_id, msg_id, text)
        else:
            send(chat_id, text)
        return
    groups = active_groups()
    if not groups:
        text = "🌿 در حال حاضر گروه فعالی برای ثبت آگهی نیست. لطفاً بعداً دوباره تلاش کن یا با مدیریت در تماس باش."
        if msg_id:
            edit(chat_id, msg_id, text)
        else:
            send(chat_id, text)
        return
    if len(groups) == 1:
        begin_with_group(state, chat_id, groups[0], msg_id, user_id)
        return
    state["sessions"][str(chat_id)] = {"stage": "pick_group", "data": {}}
    rows = [[(group_name(g), f"tgrp:{g['chat_id']}")] for g in groups]
    text = ("سلام 👋 به ربات آگهی <b>کار و زندگی در آلمان</b> خوش اومدی.\n"
            "اینجا می‌تونی آگهی کار، مسکن و خرید و فروش ثبت کنی.\n\n"
            "اول بگو آگهی‌ات برای <b>کدوم گروه</b>ه؟")
    if msg_id:
        edit(chat_id, msg_id, text, kb(rows))
    else:
        send(chat_id, text, kb(rows))

def send_category_card(chat_id, category, sess=None):
    cards = load(CARDS_F, {})
    fid = cards.get(category)
    if not fid:
        return
    try:
        # همیشه عکس تازه می‌فرستیم تا عکس بالای همه و سؤال مستقیم زیرش بیفته.
        res = api("sendPhoto", chat_id=chat_id, photo=fid, caption=category)
        if sess is not None and res.get("ok"):
            sess["card_msg_id"] = res["result"]["message_id"]
    except Exception:
        pass

def ask_question(chat_id, sess, msg_id=None):
    key, qtext = questions_for(sess["data"].get("category"), sess["data"].get("ptype"))[sess["step"]]
    markup = kb([[("⏭ توضیح ندارم", "skip_desc")]]) if key == "desc" else None
    if key == "desc" and sess["data"].get("city") == "🇮🇷 کل ایران":
        # قانون ماهان: برای «کل ایران» اسم شهر باید توی توضیحات بیاد؛ پس توضیح اجباریه.
        qtext = ("📝 آخر کار: توضیحات آگهی رو بنویس و <b>حتماً اسم شهرت رو توش بیار</b> "
                 "(چون «کل ایران» رو انتخاب کردی، اسم شهرت باید توی توضیحات باشه):")
        markup = None
    if msg_id:
        edit(chat_id, msg_id, qtext, markup)
    else:
        send(chat_id, qtext, markup)

def ask_media(chat_id, sess):
    sess["stage"] = "media"
    sess.setdefault("media_photos", [])
    send(chat_id,
         "🖼 حالا <b>عکس یا فیلم</b> آگهی رو بفرست؛ هر چند تا عکس خواستی می‌تونی بفرستی و یه فیلم هم می‌تونی اضافه کنی.\n"
         "وقتی تموم شد دکمه «تمام شد» رو بزن.",
         kb([[("✅ تمام شد", "media_done")], [("⏭ بدون عکس و فیلم", "media_none")]]))

def show_summary(chat_id, sess, msg_id=None):
    d = sess["data"]
    lines = [f"🏙 شهر: {d.get('city')}", f"🗂 دسته: {d.get('category')}"]
    if d.get("deal_type"):
        lines.append(f"🔁 نوع آگهی: {d['deal_type']}")
    for key, _q in questions_for(d.get("category"), d.get("ptype")):
        if d.get(key):
            lines.append(f"{LABELS.get(key, key)}: {d.get(key)}")
    n_photos = len(sess.get("media_photos", []))
    lines.append(f"🖼 عکس: {n_photos} تا" if n_photos else "🖼 عکس: ندارد")
    if sess.get("media_video"):
        lines.append("🎬 فیلم: دارد")
    text = ("🧾 <b>پیش‌نمایش آگهی‌ات:</b>\n\n" + "\n".join(lines) +
            "\n\nاگه درسته، دکمه ثبت رو بزن تا برای بررسی بره:")
    markup = kb([[("✅ ثبت آگهی", "submit")], [("❌ لغو", "cancel")]])
    if msg_id:
        edit(chat_id, msg_id, text, markup)
    else:
        send(chat_id, text, markup)

def do_back(state, chat_id, sess, msg_id=None):
    """یک قدم برگشت در فرم آگهی؛ هم از دکمه ثابت پایین چت صدا زده می‌شه هم از کال‌بک."""
    if not sess:
        return
    st = sess.get("stage")
    def show(text, markup):
        if msg_id:
            edit(chat_id, msg_id, text, markup)
        else:
            send(chat_id, text, markup)
    if st == "category":
        goto_city_choice(state, chat_id, msg_id)
    elif st == "deal_type":
        sess["stage"] = "category"
        rows = [[(c, f"cat:{i}")] for i, c in enumerate(CATEGORIES)]
        show(f"🏙 شهر: <b>{sess['data'].get('city')}</b>\nحالا <b>دسته آگهی</b> رو انتخاب کن:", kb(rows))
    elif st == "ptype":
        sess["stage"] = "deal_type"
        opts = DEAL_OPTIONS[sess["data"]["category"]]
        show(f"برای <b>{sess['data']['category']}</b>، کدوم درسته؟",
             kb([[(label, f"deal:{key}")] for label, key in opts]))
    elif st == "form":
        if sess["step"] > 0:
            sess["step"] -= 1
            ask_question(chat_id, sess)
        elif sess["data"].get("category") in PTYPE_CATS:
            sess["stage"] = "ptype"
            send(chat_id, "🏠 این ملک، <b>خانه (دربست)</b> هست یا <b>آپارتمان</b>؟",
                 kb([[("🏠 خانه (دربست)", "ptype:house")], [("🏢 آپارتمان", "ptype:apt")]]))
        elif sess["data"].get("category") in DEAL_OPTIONS:
            sess["stage"] = "deal_type"
            opts = DEAL_OPTIONS[sess["data"]["category"]]
            send(chat_id, f"برای <b>{sess['data']['category']}</b>، کدوم درسته؟",
                 kb([[(label, f"deal:{key}")] for label, key in opts]))
        else:
            sess["stage"] = "category"
            rows = [[(c, f"cat:{i}")] for i, c in enumerate(CATEGORIES)]
            send(chat_id, f"🏙 شهر: <b>{sess['data'].get('city')}</b>\nحالا <b>دسته آگهی</b> رو انتخاب کن:", kb(rows))
    elif st == "media":
        sess["stage"] = "form"
        qlist = questions_for(sess["data"].get("category"), sess["data"].get("ptype"))
        sess["step"] = len(qlist) - 1
        ask_question(chat_id, sess)
    elif st == "summary":
        ask_media(chat_id, sess)
    elif st == "support_text":
        state["sessions"].pop(str(chat_id), None)
        show("❌ پیام پشتیبانی لغو شد. برای ثبت آگهی روی /start بزن. 🌿", None)

def handle_callback(state, cq):
    if flood_blocked((cq.get("from") or {}).get("id")):
        return  # دیوار ۲: کاربر در دوره نادیده‌گرفتن سیل است؛ کاملاً بی‌جواب.
    chat_id = cq["message"]["chat"]["id"]
    msg_id = cq["message"]["message_id"]
    data = cq.get("data", "")
    if data.startswith("gate:check:"):
        # دروازه خانواده: فقط خود کاربرِ پشت دروازه یا مالک/ادمین گروه حق
        # زدن این دکمه رو داره. جواب کال‌بک این‌جا جدا داده می‌شه (با هشدار
        # نمایشی) تا جواب عمومی پایین دوباره صدا زده نشه.
        try:
            target_uid = int(data.rsplit(":", 1)[1])
        except Exception:
            api("answerCallbackQuery", callback_query_id=cq["id"])
            return
        clicker_id = (cq.get("from") or {}).get("id")
        if int(clicker_id or 0) != target_uid and not _gate_exempt(clicker_id, chat_id):
            api("answerCallbackQuery", callback_query_id=cq["id"],
                text="این دکمه برای شخص دیگری است 🌿", show_alert=True)
            return
        if _is_mother_member(target_uid):
            _gate_unrestrict(chat_id, target_uid)
            _gate_notices.pop((int(chat_id), int(target_uid)), None)
            api("answerCallbackQuery", callback_query_id=cq["id"],
                text="آفرین! عضویتت تأیید شد و دسترسی‌ت باز شد 🎉")
            try:
                api("deleteMessage", chat_id=chat_id, message_id=msg_id)
            except Exception:
                edit(chat_id, msg_id,
                     "✅ عضویت در گروه مادر تأیید شد؛ حالا می‌تونی اینجا پیام بذاری. خوش اومدی 🌿")
        else:
            api("answerCallbackQuery", callback_query_id=cq["id"],
                text="هنوز عضو گروه «کار و زندگی در آلمان» نشدی 🌱 اول عضو شو، بعد دوباره این دکمه رو بزن.",
                show_alert=True)
        return
    api("answerCallbackQuery", callback_query_id=cq["id"])
    sess = state["sessions"].get(str(chat_id))
    if data.startswith(("own:", "pub:", "rej:", "blk:", "unblk:", "gdeact:", "gact:", "rt:")):
        # دکمه‌های مدیریتی: فقط مالکِ انسان واقعی (دیوار ۱)؛ تلاش بقیه —
        # از جمله هر رباتی با هر آیدی — بی‌جواب می‌مونه.
        # کارهای حساس اول از دروازه PIN رد می‌شن؛ اگه PIN لازم باشه کار نگه
        # داشته می‌شه تا مالک رمز رو بفرسته (handle_pin_pending).
        if is_owner_sender(cq.get("from")):
            if is_sensitive_action(data) and not pin_gate(state, chat_id, msg_id, data):
                return
            handle_owner_callback(cq, chat_id, msg_id, data)
        return
    if data == "join_check":
        gid = (sess or {}).get("group") or GROUP_CHAT_ID
        g = find_group(gid)
        if is_group_member(cq["from"]["id"], gid):
            goto_city_choice(state, chat_id, msg_id)
        else:
            rows = []
            link = ("https://t.me/" + g["username"]) if g and g.get("username") else GROUP_LINK
            if link:
                rows.append([("👥 عضویت در گروه", "url:" + link)])
            rows.append([("✅ عضو شدم", "join_check")])
            edit(chat_id, msg_id,
                 "هنوز عضویتت رو توی گروه نمی‌بینم 🌱 اول روی دکمه «عضویت در گروه» بزن و عضو شو، بعد «✅ عضو شدم» رو بزن.",
                 kb(rows))
    elif data.startswith("tgrp:"):
        try:
            gid = int(data[5:])
        except Exception:
            return
        g = find_group(gid)
        if not g or not g.get("active"):
            return
        begin_with_group(state, chat_id, g, msg_id, cq["from"]["id"])
    elif data.startswith("city:"):
        city = data[5:]
        sess = state["sessions"].get(str(chat_id)) or {"data": {}}
        sess.setdefault("data", {})
        if city == "other":
            sess["stage"] = "city_text"
            state["sessions"][str(chat_id)] = sess
            edit(chat_id, msg_id, "✍️ اسم شهر رو بنویس:")
        else:
            sess["data"]["city"] = city
            sess["stage"] = "category"
            state["sessions"][str(chat_id)] = sess
            rows = [[(c, f"cat:{i}")] for i, c in enumerate(CATEGORIES)]
            edit(chat_id, msg_id, f"🏙 شهر: <b>{city}</b>\nحالا <b>دسته آگهی</b> رو انتخاب کن:", kb(rows))
    elif data.startswith("cat:"):
        if not sess:
            return
        sess["data"]["category"] = CATEGORIES[int(data[4:])]
        for _k in ("deal_type", "ptype", "floor", "size", "rooms", "price", "area",
                   "contact", "desc", "title", "model", "year", "mileage", "accident"):
            sess["data"].pop(_k, None)
        send_category_card(chat_id, sess["data"]["category"], sess)
        # پیام فهرست دسته‌ها رو حذف می‌کنیم تا عکس بالا بمونه و سؤال مستقیم زیر عکس بیفته.
        try:
            api("deleteMessage", chat_id=chat_id, message_id=msg_id)
        except Exception:
            try:
                edit(chat_id, msg_id, f"✅ {sess['data']['category']}")
            except Exception:
                pass
        if sess["data"]["category"] in DEAL_OPTIONS:
            sess["stage"] = "deal_type"
            opts = DEAL_OPTIONS[sess["data"]["category"]]
            send(chat_id, f"برای <b>{sess['data']['category']}</b>، کدوم درسته؟",
                 kb([[(label, f"deal:{key}")] for label, key in opts]))
        else:
            sess["stage"] = "form"
            sess["step"] = 0
            ask_question(chat_id, sess)
    elif data == "support:start":
        state["sessions"][str(chat_id)] = {"stage": "support_text", "data": {}}
        edit(chat_id, msg_id,
             "🆘 <b>پشتیبانی</b>\n\nپیامت رو همین‌جا بنویس و بفرست؛ مستقیم و <b>خصوصی</b> می‌رسه دست مدیریت و خونده می‌شه.\nاگه منصرف شدی، دکمه «❌ لغو» یا «↩️ برگشت به عقب» رو بزن.",
             kb([[("❌ لغو", "support:cancel")]]))
    elif data == "support:cancel":
        state["sessions"].pop(str(chat_id), None)
        edit(chat_id, msg_id, "❌ لغو شد. برای ثبت آگهی روی /start بزن. 🌿")
    elif data == "newad":
        start_flow(state, chat_id, msg_id, user_id=(cq.get("from") or {}).get("id"))
    elif data == "search:start":
        rows = [[(c, f"scity:{c}")] for c in CITIES]
        rows.append([("❌ لغو", "search:cancel")])
        edit(chat_id, msg_id, "🔍 <b>جست‌وجوی آگهی</b>\nاول شهر رو انتخاب کن:", kb(rows))
    elif data == "search:cancel":
        state["sessions"].pop(str(chat_id), None)
        edit(chat_id, msg_id, "❌ لغو شد. برای شروع دوباره روی /start بزن. 🌿")
    elif data.startswith("scity:"):
        scity = data[6:]
        state["sessions"][str(chat_id)] = {"stage": "search_cat", "search_city": scity}
        rows = [[(c, f"scat:{i}")] for i, c in enumerate(CATEGORIES)]
        rows.append([("❌ لغو", "search:cancel")])
        edit(chat_id, msg_id, f"🔍 شهر: <b>{esc(scity)}</b>\nحالا دسته رو انتخاب کن:", kb(rows))
    elif data.startswith("scat:"):
        sess = state["sessions"].get(str(chat_id)) or {}
        scity = sess.get("search_city") or ""
        try:
            scat = CATEGORIES[int(data[5:])]
        except Exception:
            scat = ""
        state["sessions"].pop(str(chat_id), None)
        found = [a for a in load(PUBLISHED_F, [])
                 if a.get("status") == "published" and a.get("city") == scity
                 and a.get("category") == scat]
        found = found[-10:][::-1]
        if not found:
            edit(chat_id, msg_id,
                 f"🔍 برای <b>{esc(scat)}</b> در <b>{esc(scity)}</b> فعلاً آگهی فعالی نیست.\n"
                 "می‌تونی توی گروه بگردی یا بعداً دوباره سر بزنی. 🌿")
        else:
            lines = [f"🔍 <b>{esc(scat)}</b> در <b>{esc(scity)}</b> — {len(found)} آگهی فعال:\n"]
            rows = []
            for a in found:
                extra = a.get("price") or ""
                lines.append(f"🔖 <b>{esc(a.get('code') or '')}</b> — {esc(a.get('area') or a.get('model') or '')} {esc(extra)}")
                mid = a.get("group_msg_id")
                if mid:
                    rows.append([(f"👁 دیدن آگهی {a.get('code')}", f"url:https://t.me/KarVaZendegiAlman/{mid}")])
            lines.append("\nبرای دیدن هر آگهی دکمه‌ش رو بزن.")
            edit(chat_id, msg_id, "\n".join(lines), kb(rows) if rows else None)
    elif data == "myads":
        mine = [a for a in load(PUBLISHED_F, [])
                if a.get("user_id") == chat_id and a.get("status") == "published"]
        if not mine:
            edit(chat_id, msg_id, "📋 الان آگهی فعالی نداری.\nبرای ثبت آگهی تازه روی /start بزن. 🌿")
        else:
            lines = ["📋 <b>آگهی‌های فعال تو:</b>\n"]
            rows = []
            for a in mine[-10:]:
                lines.append(f"🔖 <b>{esc(a.get('code') or '')}</b> — {esc(a.get('category') or '')}، {esc(a.get('city') or '')}")
                rows.append([(f"🔒 بستن {a.get('code')}", f"sold:{a.get('code')}")])
            lines.append("\nهر کدوم فروخته یا اجاره رفت، دکمه بستنش رو بزن تا شماره و آیدیت از روش برداشته بشه.")
            edit(chat_id, msg_id, "\n".join(lines), kb(rows))
    elif data.startswith("renew:"):
        code = data[6:]
        published = load(PUBLISHED_F, [])
        ad = next((a for a in published if a.get("code") == code
                   and a.get("user_id") == chat_id), None)
        if ad and ad.get("status") == "published":
            ad["expire_base"] = int(time.time())
            ad["warned27"] = False
            save(PUBLISHED_F, published)
            edit(chat_id, msg_id, f"♻️ آگهی‌ت با کد <b>{code}</b> برای ۳۰ روز دیگه تمدید شد. 🌿")
        else:
            edit(chat_id, msg_id, "این آگهی دیگه فعال نیست.")
    elif data == "back":
        do_back(state, chat_id, sess, msg_id)
    elif data.startswith("ptype:"):
        if not sess or sess.get("stage") != "ptype":
            return
        sess["data"]["ptype"] = "خانه (دربست)" if data == "ptype:house" else "آپارتمان"
        if data == "ptype:house":
            sess["data"].pop("floor", None)
        edit(chat_id, msg_id, f"✅ {sess['data']['ptype']}")
        sess["stage"] = "form"
        sess["step"] = 0
        ask_question(chat_id, sess)
    elif data == "skip_desc":
        if not sess or sess.get("stage") != "form":
            return
        qlist = questions_for(sess["data"].get("category"), sess["data"].get("ptype"))
        if qlist[sess["step"]][0] != "desc":
            return
        sess["data"]["desc"] = ""
        sess["step"] += 1
        if sess["step"] < len(qlist):
            ask_question(chat_id, sess)
        else:
            ask_media(chat_id, sess)
    elif data.startswith("deal:"):
        if not sess or sess.get("stage") != "deal_type":
            return
        opts = dict((key, label) for label, key in DEAL_OPTIONS.get(sess["data"].get("category"), []))
        sess["data"]["deal_type"] = opts.get(data[5:], "")
        if sess["data"].get("category") in PTYPE_CATS:
            sess["stage"] = "ptype"
            # انتخاب ثبت و دکمه‌ها برداشته می‌شن؛ سؤال بعدی تازه و زیر عکس میاد.
            edit(chat_id, msg_id, f"✅ {sess['data'].get('deal_type') or ''}")
            send(chat_id, "🏠 این ملک، <b>خانه (دربست)</b> هست یا <b>آپارتمان</b>؟",
                 kb([[("🏠 خانه (دربست)", "ptype:house")],
                     [("🏢 آپارتمان", "ptype:apt")]]))
        else:
            sess["stage"] = "form"
            sess["step"] = 0
            edit(chat_id, msg_id, f"✅ {sess['data'].get('deal_type') or ''}")
            ask_question(chat_id, sess)
    elif data in ("media_done", "media_none"):
        if sess and sess["stage"] == "media":
            if data == "media_none":
                sess["media_photos"] = []
                sess["media_video"] = None
            sess["stage"] = "summary"
            show_summary(chat_id, sess, msg_id)
    elif data == "submit":
        if sess and sess["stage"] == "summary":
            users = load(USERS_F, {})
            ukey = str(chat_id)
            if ukey not in users:
                users[ukey] = "M-" + str(1000 + len(users) + 1)
                save(USERS_F, users)
            member_id = users[ukey]
            code = "KV-" + str(1000 + len(load(PUBLISHED_F, [])) + len(load(PENDING_F, [])) + 1)
            ad = dict(sess["data"])
            g = find_group(sess.get("group")) or find_group(GROUP_CHAT_ID)
            ad["group_chat_id"] = int(g["chat_id"]) if g else GROUP_CHAT_ID
            ad["group_title"] = g.get("title") if g else ""
            ad["group_username"] = g.get("username") if g else None
            photos = sess.get("media_photos", [])
            ad.update({"code": code, "user_id": chat_id,
                       "username": cq["from"].get("username"),
                       "member_id": member_id,
                       "photos": photos,
                       "photo": photos[0] if photos else None,
                       "video": sess.get("media_video"),
                       "ts": int(time.time()), "status": "pending"})
            state["sessions"].pop(str(chat_id), None)
            dup, dup_where = find_duplicate(ad)
            if dup:
                if dup_where == "published":
                    edit(chat_id, msg_id,
                         "⛔️ <b>این آگهی تکراریه.</b>\n\n"
                         f"همین آگهی با کد <b>{dup.get('code')}</b> همین حالا توی گروه فعاله؛ "
                         "هر آگهی فقط <b>یه بار</b> منتشر می‌شه و نمی‌شه دوباره گذاشتش.\n"
                         "اگه فروخته یا اجاره رفته، اول با دکمه «بستن آگهی» ببندش؛ بعدش می‌تونی دوباره ثبتش کنی. 🌿")
                else:
                    edit(chat_id, msg_id,
                         "⛔️ <b>این آگهی تکراریه.</b>\n\n"
                         "همین آگهی با همین مشخصات قبلاً ثبت شده و دوباره نمی‌شه گذاشتش. "
                         "اگه اون آگهی بسته بشه، می‌تونی دوباره ثبتش کنی. 🌿")
                return
            # قانون ماهان (2026-12-29): تصمیم با خود رباته؛ مالک درگیر تأیید و
            # رد و بلاک نمی‌شه. تمیز بود فوری منتشر می‌شه؛ ایراد داشت خودکار
            # رد می‌شه و دلیلش فقط به خود آگهی‌گذار گفته می‌شه، نه به مالک.
            reasons = auto_check(ad)
            if not reasons:
                ok, link = publish_ad(ad)
                if ok:
                    edit(chat_id, msg_id,
                         f"✅ آگهی‌ات بررسی و <b>منتشر شد</b>!\n\n"
                         f"🔖 کد آگهی: <b>{code}</b>\n"
                         f"🆔 شناسه تو: <b>{member_id}</b>\n"
                         f"🔗 {link}\n\n"
                         "این کد و شناسه رو برای پیگیری یا بستن آگهی نگه دار. 🌿",
                         kb([[("➕ ثبت آگهی تازه", "newad")]]))
                    return
                edit(chat_id, msg_id,
                     "⚠️ موقع انتشار یه خطای فنی پیش اومد و آگهی‌ات ثبت نشد.\n"
                     "چند دقیقه دیگه با دکمه «➕ ثبت آگهی تازه» دوباره امتحان کن. 🌿",
                     kb([[("➕ ثبت آگهی تازه", "newad")]]))
                return
            why = "\n".join(f"• {esc(r)}" for r in reasons)
            edit(chat_id, msg_id,
                 f"❌ آگهی‌ات منتشر نشد، چون:\n\n{why}\n\n"
                 "اصلاحش کن و دوباره ثبت کن؛ دکمه «➕ ثبت آگهی تازه» پایین صفحه هم همیشه هست. 🌿",
                 kb([[("➕ ثبت آگهی تازه", "newad")]]))
            return
    elif data.startswith("sold:"):
        code = data[5:]
        published = load(PUBLISHED_F, [])
        ad = next((a for a in published if a.get("code") == code
                   and a.get("user_id") == chat_id), None)
        if ad and ad.get("status") != "sold":
            ad["status"] = "sold"
            save(PUBLISHED_F, published)
            base = ad.get("text") or ""
            base = re.sub(r"📞 تماس: .+", "📞 تماس:\n🔴 <b>از دسترس خارج شد</b>", base)
            base = re.sub(r"🆔 شناسه آگهی‌دهنده:.*\n?", "", base)
            stamp = ""
            new_text = stamp + base
            gtarget = ad.get("group_chat_id") or GROUP_CHAT_ID
            photos = ad.get("photos") or ([ad["photo"]] if ad.get("photo") else [])
            done = False
            if photos:
                try:
                    raw = download_file(photos[0])
                    if raw:
                        gif = stamp_gif_bytes(raw)
                        res = api_upload("editMessageMedia",
                                         {"chat_id": gtarget, "message_id": ad.get("group_msg_id"),
                                          "media": {"type": "animation", "media": "attach://stamp",
                                                    "caption": new_text, "parse_mode": "HTML"}},
                                         "stamp", "stamped.gif", gif)
                        done = bool(res.get("ok"))
                    if raw and not done:
                        stamped = stamp_photo_bytes(raw)
                        res = api_upload("editMessageMedia",
                                         {"chat_id": gtarget, "message_id": ad.get("group_msg_id"),
                                          "media": {"type": "photo", "media": "attach://stamp",
                                                    "caption": new_text, "parse_mode": "HTML"}},
                                         "stamp", "stamped.jpg", stamped)
                        done = bool(res.get("ok"))
                except Exception:
                    done = False
            if not done:
                try:
                    if ad.get("has_photo") or ad.get("video"):
                        api("editMessageCaption", chat_id=gtarget,
                            message_id=ad.get("group_msg_id"), caption=new_text,
                            parse_mode="HTML")
                    else:
                        api("editMessageText", chat_id=gtarget,
                            message_id=ad.get("group_msg_id"), text=new_text,
                            parse_mode="HTML", disable_web_page_preview=True)
                except Exception:
                    pass
            oid = load_settings().get("owner_id")
            if oid and int(oid) != int(chat_id):
                contact = ad.get("contact") or (ad.get("data") or {}).get("contact") or "—"
                send(oid, f"🔒 آگهی <b>{esc(code)}</b> بسته شد (از دسترس خارج شد).\n"
                          f"راه تماس آگهی‌دهنده (فقط برای تو): {esc(contact)}\n"
                          f"شناسه آگهی‌دهنده: {esc(ad.get('member_id') or '—')}")
            edit(chat_id, msg_id,
                 f"✅ آگهی‌ات با کد <b>{code}</b> بسته شد و توی گروه روش نوشته شد «از دسترس خارج شد». ممنون 🌿")
        else:
            edit(chat_id, msg_id, "این آگهی قبلاً بسته شده یا پیداش نکردم.")
    elif data == "cancel":
        state["sessions"].pop(str(chat_id), None)
        edit(chat_id, msg_id, "❌ لغو شد. هر وقت خواستی با /start دوباره شروع کن.")

WELCOME = ("🌿 به گروه <b>«کار و زندگی در آلمان»</b> خوش اومدید!\n\n"
           "📢 برای ثبت آگهی (کار، خانه و ویلا، مغازه، باغ و زمین، انباری، ماشین، خرید و فروش، خدمات) روی ربات بزنید: "
           "@KarVaZendegiBot\n"
           "ربات قدم‌به‌قدم راهنماییتون می‌کنه: اول شهر، بعد دسته، بعد مشخصات آگهی. "
           "آگهی‌تون بعد از بررسی، با یه کد توی همین گروه منتشر می‌شه.\n\n"
           "📌 قوانین گروه رو توی پیام‌های پین‌شده بخونید. ممنون که همراه ما هستید 🙏")

WELCOME_GENERIC = ("🌿 به گروه خوش اومدید!\n\n"
                   "📢 برای ثبت آگهی (کار، خانه و ویلا، مغازه، باغ و زمین، انباری، ماشین، خرید و فروش، خدمات) روی ربات بزنید: "
                   "@KarVaZendegiBot\n"
                   "ربات قدم‌به‌قدم راهنماییتون می‌کنه و آگهی‌تون بعد از بررسی توی همین گروه منتشر می‌شه.\n\n"
                   "📌 قوانین گروه رو توی پیام‌های پین‌شده بخونید. ممنون که همراه ما هستید 🙏")

def activate_group(msg):
    """فعال‌سازی ربات در یک گروه تازه؛ فقط مالک صدا می‌زند (چک مالک قبل از اینجاست)."""
    chat = msg["chat"]
    cid = int(chat["id"])
    title = chat.get("title") or "گروه"
    oid = load_settings().get("owner_id")
    problem = None
    try:
        r = api("getChatMember", chat_id=cid, user_id=BOT_ID)
        m = r.get("result") or {}
        st = m.get("status")
        if st in ("left", "kicked"):
            problem = "ربات عضو این گروه نیست."
        elif st == "restricted" and not m.get("can_send_messages", True):
            problem = ("ربات در این گروه محدود شده و اجازه فرستادن پیام نداره؛ "
                       "لطفاً ربات رو مدیر (ادمین) گروه کن یا محدودیت ارسال پیامش رو بردار.")
    except Exception as e:
        print("activate perm check error:", e, flush=True)
    if problem:
        if oid:
            try:
                send(oid, f"⚠️ فعال‌سازی ربات در گروه «{esc(title)}» کامل نشد.\n\nمشکل: {esc(problem)}")
            except Exception:
                pass
        return
    s = load_settings()
    groups = s.setdefault("groups", [])
    g = next((x for x in groups if int(x.get("chat_id", 0)) == cid), None)
    if g:
        g.update({"username": chat.get("username"), "title": title, "active": True})
    else:
        groups.append({"chat_id": cid, "username": chat.get("username"),
                       "title": title, "active": True})
    save_settings(s)
    try:
        send(cid, "✅ ربات آگهی در این گروه <b>فعال شد</b>.\n"
                  "از این به بعد اعضا می‌تونن برای همین گروه از طریق ربات آگهی ثبت کنن و آگهی‌های تأییدشده همینجا منتشر می‌شه. 🌿")
    except Exception:
        pass

def handle_message(state, msg):
    if flood_blocked((msg.get("from") or {}).get("id")):
        return  # دیوار ۲: کاربر در دوره نادیده‌گرفتن سیل است؛ کاملاً بی‌جواب.
    chat = msg["chat"]
    text = msg.get("text", "")
    cmd = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
    if chat["type"] != "private":
        if cmd == "/activate":
            # فعال‌سازی گروه: فقط مالکِ انسان واقعی (دیوار ۱)؛ دستور بقیه —
            # از جمله ربات‌ها و پیام‌های ناشناس/کانالی — کاملاً بی‌جواب می‌مونه.
            if is_owner_sender(msg.get("from"), msg):
                activate_group(msg)
            return
        if cmd == "/setstorage":
            # وصل‌کردن «گروه انبار» روتین‌ها: فقط مالکِ انسان واقعی (دیوار ۱).
            if is_owner_sender(msg.get("from"), msg):
                try:
                    import routines
                    routines.set_storage(msg["chat"]["id"], msg["chat"].get("title") or "")
                except Exception as e:
                    print("routines setstorage failed:", e, flush=True)
            return
        new_members = msg.get("new_chat_members") or []
        humans = [m for m in new_members if not m.get("is_bot")]
        if int(chat["id"]) in GATED_GROUPS:
            # دروازه خانواده: عضو تازه گروه دروازه‌دار اول باید عضو گروه
            # مادر (@KarVaZendegiAlman) باشه؛ پیام‌های سرویس عضویت همیشه
            # می‌رسن، حتی با حالت حریم خصوصی ربات.
            for m in humans:
                gate_enforce(chat["id"], m, force_notice=True)
            # چک فرصت‌طلبانه روی پیام‌های عادی گروه (اگه ربات ببینتشون):
            # هر کی هنوز عضو گروه مادر نیست، همون‌جا پشت دروازه می‌ره.
            if not new_members:
                sender = msg.get("from") or {}
                if sender and not sender.get("is_bot"):
                    gate_enforce(chat["id"], sender)
        if humans:
            g = find_group(chat["id"])
            if g and g.get("active"):
                if int(chat["id"]) == GROUP_CHAT_ID:
                    send(chat["id"], WELCOME)
                else:
                    send(chat["id"], WELCOME_GENERIC)
            else:
                send(chat["id"], "جهت گذاشتن آگهی و تبلیغات وارد این آیدی شوید 👇\n@KarVaZendegiBot")
        return
    chat_id = chat["id"]
    sess = state["sessions"].get(str(chat_id))
    if text.strip() == BACK_TEXT:
        do_back(state, chat_id, sess)
        return
    if text.strip() == NEWAD_TEXT:
        start_flow(state, chat_id, user_id=msg["from"]["id"])
        return
    if cmd.startswith("/") and is_owner_sender(msg.get("from"), msg):
        # هر دستور تازه مالک، جریان نیمه‌کاره PIN رو لغو می‌کنه (خود /setpin از نو شروع می‌کنه).
        if cmd != "/setpin":
            state.pop("pin_flow", None)
        state.pop("pin_pending", None)
        state.pop("rescue_flow", None)
    if cmd == "/owner_setup":
        try_owner_claim(msg)
        return
    if cmd == "/setpin":
        # تنظیم/تغییر رمز دومرحله‌ای: فقط چت خصوصی مالکِ انسان واقعی
        # (دیوار ۱)؛ برای بقیه — از جمله ربات‌ها — بی‌جواب می‌مونه.
        if is_owner_sender(msg.get("from"), msg):
            start_setpin(state, chat_id)
        return
    if cmd == "/setupcontent":
        # تنظیم محتوای هلاکویی (عکس + فایل‌های صوتی) برای روتین‌ها: فقط مالک.
        if is_owner_sender(msg.get("from"), msg):
            try:
                import routines
                routines.start_setup(chat_id)
            except Exception as e:
                print("routines setup failed:", e, flush=True)
        return
    _flow = state.get("pin_flow") or {}
    if _flow and int(_flow.get("chat_id") or 0) == int(chat_id):
        if is_owner_sender(msg.get("from"), msg):
            handle_pin_flow(state, msg, text)
        else:
            state.pop("pin_flow", None)
        return
    _pend = state.get("pin_pending") or {}
    if _pend and int(_pend.get("chat_id") or 0) == int(chat_id):
        if is_owner_sender(msg.get("from"), msg):
            handle_pin_pending(state, msg, text)
        else:
            state.pop("pin_pending", None)
        return
    if cmd == "/resetposhtiban":
        # نجات رمز پشتیبان: فقط چت خصوصی مالکِ انسان واقعی (دیوار ۱)،
        # پشت دروازه PIN لولو؛ برای بقیه کاملاً بی‌جواب می‌مونه.
        if is_owner_sender(msg.get("from"), msg):
            pin_gate_rescue(state, chat_id)
        return
    _res = state.get("rescue_flow") or {}
    if _res and int(_res.get("chat_id") or 0) == int(chat_id):
        if is_owner_sender(msg.get("from"), msg):
            handle_rescue_flow(state, msg, text)
        else:
            state.pop("rescue_flow", None)
        return
    # روتین‌ها: پیام‌های جریان تنظیم محتوا و فوروارد فرم/ویدیو از کانال
    # همسریابی برای افزودن به صف چرخش (فقط مالکِ انسان واقعی؛ دیوار ۱).
    if is_owner_sender(msg.get("from"), msg):
        try:
            import routines
            if routines.handle_private_message(msg):
                return
        except Exception as e:
            print("routines message hook failed:", e, flush=True)
    if cmd in ("/panel", "/stats", "/routines"):
        # پنل و آمار: فقط مالکِ انسان واقعی (دیوار ۱)؛ برای بقیه بی‌جواب می‌مونه.
        if is_owner_sender(msg.get("from"), msg):
            if cmd == "/panel":
                show_panel(chat_id)
            elif cmd == "/routines":
                try:
                    import routines
                    routines.show_panel(chat_id)
                except Exception as e:
                    print("routines panel failed:", e, flush=True)
            else:
                send(chat_id, stats_text())
        return
    if text.startswith("/start") or text.startswith("/new"):
        start_flow(state, chat_id, user_id=msg["from"]["id"])
        return
    if not sess:
        # متن آزاد مالک (نه دستور، نه وسط جریان ثبت آگهی) → گفت‌وگوی دوستانه.
        if text and not text.lstrip().startswith("/") and is_owner_sender(msg.get("from"), msg):
            send(chat_id, owner_chat_reply(text))
        else:
            send(chat_id, "برای ثبت آگهی روی /start بزن. 🌿")
        return
    if sess.get("stage") == "pick_group":
        start_flow(state, chat_id, user_id=msg["from"]["id"])
        return
    if sess.get("stage") == "support_text":
        # پیام پشتیبانی عضو: خصوصی برای مالک فوروارد می‌شه و فرستنده تأیید می‌گیره.
        if is_owner_sender(msg.get("from"), msg):
            state["sessions"].pop(str(chat_id), None)
            send(chat_id, "این بخش برای پیام اعضای گروه به شماست ماهان جان 🌿")
            return
        if not text:
            send(chat_id, "🆘 پیامت رو به صورت متن بنویس و بفرست:")
            return
        oid = load_settings().get("owner_id")
        u = msg.get("from") or {}
        name = esc(u.get("first_name") or "کاربر")
        uname = ("@" + u["username"]) if u.get("username") else "—"
        if oid:
            send(int(oid), f"🆘 <b>پیام پشتیبانی تازه</b>\nاز طرف: <a href=\"tg://user?id={u.get('id')}\">{name}</a> ({uname})\n\n{esc(text)}")
        state["sessions"].pop(str(chat_id), None)
        send(chat_id, "✅ پیامت رسید دست مدیریت. ممنون 🙏\nبرای ثبت آگهی روی /start بزن. 🌿")
        return
    if sess["stage"] == "city_text":
        sess["data"]["city"] = text.strip()
        sess["stage"] = "category"
        rows = [[(c, f"cat:{i}")] for i, c in enumerate(CATEGORIES)]
        send(chat_id, f"🏙 شهر: <b>{text.strip()}</b>\nحالا <b>دسته آگهی</b> رو انتخاب کن:", kb(rows))
        return
    if sess["stage"] == "media":
        photos = msg.get("photo")
        video = msg.get("video")
        if photos:
            sess.setdefault("media_photos", []).append(photos[-1]["file_id"])
            send(chat_id, f"📸 عکس دریافت شد (تا حالا {len(sess['media_photos'])} تا). باز هم بفرست یا دکمه «تمام شد» رو بزن.",
                 kb([[("✅ تمام شد", "media_done")], [("⏭ بدون عکس و فیلم", "media_none")]]))
        elif video:
            sess["media_video"] = video["file_id"]
            send(chat_id, "🎬 فیلم دریافت شد. عکس هم می‌تونی بفرستی یا دکمه «تمام شد» رو بزن.",
                 kb([[("✅ تمام شد", "media_done")], [("⏭ بدون عکس و فیلم", "media_none")]]))
        else:
            send(chat_id, "🖼 عکس یا فیلم بفرست، یا دکمه «بدون عکس و فیلم» رو بزن.",
                 kb([[("✅ تمام شد", "media_done")], [("⏭ بدون عکس و فیلم", "media_none")]]))
        return
    if sess["stage"] == "form":
        qlist = questions_for(sess["data"].get("category"), sess["data"].get("ptype"))
        key = qlist[sess["step"]][0]
        if not text:
            send(chat_id, "لطفاً جواب رو به صورت متن بنویس.")
            return
        if key == "contact":
            c = text.strip()
            digits = re.sub(r"\D", "", c)
            if not (len(digits) >= 7 or re.search(r"@[A-Za-z0-9_]{5,}", c)):
                send(chat_id, "⚠️ این راه تماس معتبر نیست؛ تا وقتی درستش نکنی آگهی ثبت نمی‌شه.\n📞 یه شماره تلفن درست بنویس یا آیدی تلگرامت رو با @ بنویس (مثلاً: @YourID):")
                return
        sess["data"][key] = text.strip()
        sess["step"] += 1
        if sess["step"] < len(qlist):
            ask_question(chat_id, sess)
        else:
            ask_media(chat_id, sess)

def main():
    state = load(STATE_F, {"offset": 0, "sessions": {}})
    print("bot started", GROUP, flush=True)
    # ——— روتین‌های خودکار (فاز ۱ استقلال لولو) ———
    # خطا در بالا اومدن روتین‌ها هرگز لولو رو نمی‌خوابونه؛ فقط لاگ می‌شه.
    try:
        import routines
        routines.init({"api": api, "send": send, "edit": edit, "kb": kb,
                       "esc": esc, "load_settings": load_settings,
                       "is_owner_sender": is_owner_sender})
        routines.start()
        print("routines started alongside lulu", flush=True)
    except Exception as e:
        print("routines failed to start:", e, flush=True)
    while True:
        try:
            res = api("getUpdates", offset=state["offset"], timeout=50,
                      allowed_updates=["message", "callback_query"])
            for upd in res.get("result", []):
                state["offset"] = upd["update_id"] + 1
                if "callback_query" in upd:
                    handle_callback(state, upd["callback_query"])
                elif "message" in upd:
                    handle_message(state, upd["message"])
                save(STATE_F, state)
        except Exception as e:
            print("error:", e, flush=True)
            time.sleep(5)

if __name__ == "__main__":
    main()

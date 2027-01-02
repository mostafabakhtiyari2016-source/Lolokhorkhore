#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""روتین‌های خودکار لولو خورخوره — فاز ۱ «استقلال لولو» (دستور ماهان، ۲۰۲۶-۱۲-۳۰).

کارهایی که این ماژول خودش، سر ساعت و بدون نیاز به Muse انجام می‌ده:
  • چرخش همسریابی در @Hamsaryabi2023 — فرم، ویدیو، فرم، ویدیو، فرم، ویدیو
    از ساعت ۱۳:۰۰ با فاصله ~۳۰ دقیقه (کپی از پیام‌های خود کانال، صف چرخشی).
  • نکته دکتر هلاکویی در @Hamsarrr — دیگه سر ساعت نمی‌آد؛ فرمان مستقیم
    مالک است (قانون نهایی ماهان، ۲۰۲۶-۱۲-۳۱): مالک فایل صوتی/ویس را با
    کپشن «هلاکویی» یا «/هلاکویی» در چت خصوصی می‌فرستد و همان لحظه با
    عکس ذخیره‌شده دکتر هلاکویی در گروه منتشر می‌شود. آرشیو و «اجرای
    فوری» پنل سر جایشان هست.
  • فرمان اسلش مالک: هر رسانه یا متن ساده‌ای در چت خصوصی که با «/»
    شروع شود و دستور شناخته‌شده ربات نباشد، همان‌طور که هست در
    @Hamsarrr منتشر می‌شود (کپشن تازه = متن بعد از اسلش).
  • سؤال گفت‌وگوی روزانه در @Hamsarrr — ساعت ۱۰:۰۰ از لیست سؤال‌ها.
  • نرخ ظهر طلا و ارز — ساعت ۱۲:۰۰ در @Hamburgih و @Werbung2024
    از منابع رایگان بدون کلید (پایین فایل).
  • گزارش روزانه کوتاه برای مالک — ساعت ۲۱:۰۰.

اخبار عمداً این‌جا نیست: مثل قبل، خبر را Muse آماده می‌کند و از مسیر
publish_via_lulu منتشر می‌شود (تصمیم ماهان، ۲۰۲۶-۱۲-۳۰ ساعت ۲۱:۰۹).

فقط کتابخانه استاندارد پایتون. همه ساعت‌ها Europe/Berlin.
وضعیت (صف‌ها، نوبت‌ها، روشن/خاموش بودن روتین‌ها، file_id محتواها) در
routines_state.json ذخیره می‌شود و — چون حافظه Render با ری‌استارت پاک
می‌شود — یک نسخه هم داخل «گروه انبار» خصوصی نگه داشته می‌شود: پیام وضعیت
پین‌شده در همان گروه. راه‌اندازی انبار: مالک یک گروه خصوصی می‌سازد، ربات
را عضو می‌کند و داخل گروه /setstorage می‌فرستد (راهنما در DEPLOY-fa.md).
"""
import json, os, time, html, datetime, threading, urllib.request, urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_F = os.path.join(BASE, "routines_state.json")
ARCHIVE_F = os.path.join(BASE, "holakouei_archive.json")
QUESTIONS_F = os.path.join(BASE, "questions.json")
ROTATION_SEED_F = os.path.join(BASE, "rotation_forms.json")

# ——— مقصدها ———
HAMSARRR = "@Hamsarrr"            # گروه دوستیابی و ازدواج
HAMSARYABI = "@Hamsaryabi2023"    # کانال همسریابی
RATE_CHATS = ["@Hamburgih", "@Werbung2024"]

# ——— فوتر ثابت سه‌خطی «لینک‌های ما» (قالب نهایی تأییدشده ماهان، ۲۰۲۶-۱۲-۲۹) ———
FOOTER_HTML = ("<b>همه کانال‌ها و گروه‌های ما اینجاست، بزن روش:</b>\n"
               + "⠀" * 8 + "👇👇👇👇\n"
               "<b>🔴👈 <a href=\"https://t.me/Hamburgih/1135\">لینک‌های ما</a> 👉🔴</b>")

# ——— زمان‌بندی (Europe/Berlin) ———
ROTATION_TIMES = ["13:00", "13:30", "14:00", "14:30", "15:00", "15:30"]
ROTATION_KINDS = ["form", "video", "form", "video", "form", "video"]
QUESTION_TIME = "10:00"
RATES_TIME = "12:00"
REPORT_TIME = "21:00"

ROUTINE_LABELS = {
    "rotation": "🔄 چرخش همسریابی",
    "holakouei": "🌿 نکته هلاکویی",
    "question": "💬 سؤال روزانه",
    "rates": "💰 نرخ ظهر",
}

# طلا: منبع رایگان بدون کلید پیدا و تست شد (api.gold-api.com)؛ اگه روزی از
# کار افتاد، با همین سوییچ می‌شه خاموشش کرد تا پست نرخ بدون طلا بره.
GOLD_ENABLED = True

# ——— منطقه زمانی برلین: اول zoneinfo، وگرنه قاعده دستی ساعت تابستانی ———
try:
    from zoneinfo import ZoneInfo
    BERLIN = ZoneInfo("Europe/Berlin")
except Exception:  # کانتینر بدون tzdata: قاعده رسمی اروپا پیاده شده.
    class _BerlinTZ(datetime.tzinfo):
        """Europe/Berlin بدون tzdata: تابستانی (UTC+2) از آخرین یکشنبه مارس
        ساعت ۰۱:۰۰ UTC تا آخرین یکشنبه اکتبر ساعت ۰۱:۰۰ UTC؛ وگرنه UTC+1."""

        def _last_sunday(self, year, month):
            if month == 12:
                d = datetime.date(year, 12, 31)
            else:
                d = datetime.date(year, month + 1, 1) - datetime.timedelta(days=1)
            return d - datetime.timedelta(days=(d.weekday() + 1) % 7)

        def _is_dst_utc(self, utc_naive):
            y = utc_naive.year
            start = datetime.datetime(y, 3, self._last_sunday(y, 3).day, 1, 0)
            end = datetime.datetime(y, 10, self._last_sunday(y, 10).day, 1, 0)
            return start <= utc_naive < end

        def utcoffset(self, dt):
            if dt is None:
                return datetime.timedelta(hours=1)
            naive = dt.replace(tzinfo=None)
            # ساعت ۲ تا ۳ بامداد روز پایان تابستان دوبار تکرار می‌شود؛
            # بار دوم با fold=1 مشخص است (PEP 495).
            if (naive.date() == self._last_sunday(naive.year, 10)
                    and naive.hour == 2 and dt.fold):
                return datetime.timedelta(hours=1)
            # آفست درست آن است که با فرض خودش سازگار باشد.
            for off_h in (2, 1):
                utc_guess = naive - datetime.timedelta(hours=off_h)
                if self._is_dst_utc(utc_guess) == (off_h == 2):
                    return datetime.timedelta(hours=off_h)
            return datetime.timedelta(hours=1)

        def dst(self, dt):
            return self.utcoffset(dt) - datetime.timedelta(hours=1)

        def tzname(self, dt):
            return "CEST" if self.dst(dt) else "CET"

        def fromutc(self, dt):
            naive = dt.replace(tzinfo=None)
            off = datetime.timedelta(hours=2 if self._is_dst_utc(naive) else 1)
            res = (dt + off).replace(tzinfo=self)
            end = datetime.datetime(naive.year, 10,
                                    self._last_sunday(naive.year, 10).day, 1, 0)
            if end <= naive < end + datetime.timedelta(hours=1):
                res = res.replace(fold=1)  # بار دوم ساعت تکراری
            return res

    BERLIN = _BerlinTZ()


def berlin_now():
    return datetime.datetime.now(BERLIN)


# ——— رابط با bot.py (در init مقداردهی می‌شود) ———
H = {}          # {"api","send","edit","kb","esc","load_settings","is_owner_sender"}
_lock = threading.RLock()
_state = None   # وضعیت در حافظه؛ منبع اصلی فایل/انبار است.


def init(host):
    H.update(host)


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_local():
    tmp = STATE_F + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_F)


# ——— وضعیت پیش‌فرض و بارگذاری ———
def _default_state():
    seed = _load_json(ROTATION_SEED_F, {})
    return {
        "toggles": {"rotation": True, "holakouei": True, "question": True, "rates": True},
        "stopped_all": False,
        "storage_chat_id": None,
        "storage_msg_id": None,
        "forms": list(seed.get("forms", [])),
        "videos": list(seed.get("videos", [])),
        "form_index": int(seed.get("form_index", 0)),
        "video_index": int(seed.get("video_index", 0)),
        "holakouei_morning_index": 0,
        "holakouei_afternoon_index": 0,
        "question_index": 0,
        "content": {"photo_file_id": None, "audio_file_ids": {}, "rates_photo_file_id": None},
        "setup": None,
        "pending_add": None,
        "last_runs": {},
        "today": {"date": "", "items": [], "errors": []},
        "saved_at": 0,
    }


def _remote_load():
    """خواندن وضعیت از پیام پین‌شده گروه انبار؛ None اگه در دسترس نیست."""
    sid = (_state or {}).get("storage_chat_id") or os.environ.get("ROUTINES_STORAGE_CHAT")
    if not sid:
        return None
    try:
        r = H["api"]("getChat", chat_id=int(sid))
        pinned = (r.get("result") or {}).get("pinned_message") or {}
        text = pinned.get("text") or ""
        marker = "LULU-ROUTINES-STATE v1"
        if not text.startswith(marker):
            return None
        data = json.loads(text[len(marker):].strip())
        if isinstance(data, dict) and "toggles" in data:
            data["storage_chat_id"] = int(sid)
            data["storage_msg_id"] = pinned.get("message_id")
            return data
    except Exception as e:
        print("routines: remote state load failed:", e, flush=True)
    return None


def _remote_save():
    """نوشتن وضعیت روی پیام پین‌شده گروه انبار (ویرایش همان پیام)."""
    sid = _state.get("storage_chat_id")
    if not sid:
        return
    try:
        payload = "LULU-ROUTINES-STATE v1\n" + json.dumps(_state, ensure_ascii=False)
        mid = _state.get("storage_msg_id")
        if mid:
            H["api"]("editMessageText", chat_id=int(sid), message_id=int(mid), text=payload)
        else:
            r = H["api"]("sendMessage", chat_id=int(sid), text=payload)
            if r.get("ok"):
                _state["storage_msg_id"] = r["result"]["message_id"]
                try:
                    H["api"]("pinChatMessage", chat_id=int(sid),
                             message_id=int(r["result"]["message_id"]),
                             disable_notification=True)
                except Exception as e:
                    print("routines: pin state failed:", e, flush=True)
                _save_local()
    except Exception as e:
        # ویرایش ممکن است چون متن عوض نشده خطا بدهد؛ بی‌صدا رد می‌شویم.
        print("routines: remote state save failed:", e, flush=True)


def _save():
    _state["saved_at"] = int(time.time())
    _save_local()
    _remote_save()


def _ensure_state():
    global _state
    if _state is not None:
        return _state
    local = _load_json(STATE_F, None)
    base = _default_state()
    if isinstance(local, dict) and "toggles" in local:
        base.update(local)
    _state = base
    env_sid = os.environ.get("ROUTINES_STORAGE_CHAT")
    if env_sid:
        try:
            _state["storage_chat_id"] = int(env_sid)
        except Exception:
            pass
    remote = _remote_load()
    if remote and int(remote.get("saved_at", 0)) >= int(_state.get("saved_at", 0)):
        merged = _default_state()
        merged.update(remote)
        _state = merged
        _save_local()
    return _state


def _log(item=None, error=None):
    st = _ensure_state()
    today = berlin_now().date().isoformat()
    if st["today"].get("date") != today:
        st["today"] = {"date": today, "items": [], "errors": []}
    if item:
        st["today"]["items"].append(item)
    if error:
        st["today"]["errors"].append(error)


def _owner_id():
    try:
        oid = H["load_settings"]().get("owner_id")
        return int(oid) if oid else None
    except Exception:
        return None


def _notify_owner(text):
    oid = _owner_id()
    if oid:
        try:
            H["send"](oid, text)
        except Exception:
            pass


# ——— محتوای ثابت (آرشیو و سؤال‌ها از فایل‌های مخزن) ———
def _archive():
    return _load_json(ARCHIVE_F, {}).get("tips", [])


def _questions():
    return _load_json(QUESTIONS_F, {}).get("questions", [])


# ——— ارقام فارسی و تاریخ ———
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa_num(value, decimals=0):
    s = f"{float(value):,.{decimals}f}"
    s = s.replace(",", "٬").replace(".", "٫")
    return s.translate(_FA_DIGITS)


_WEEKDAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]
_MONTHS_FA = ["ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن", "ژوئیه",
              "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر"]
_JALALI_MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
                  "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]


def gregorian_to_jalali(gy, gm, gd):
    """تبدیل میلادی به شمسی (الگوریتم استاندارد جلالی)."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + g_d_m[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def _fa_plain(n):
    """عدد با ارقام فارسی ولی بدون جداکننده هزارگان (برای سال)."""
    return str(int(n)).translate(_FA_DIGITS)


def fa_date_line(dt):
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return (f"{_WEEKDAYS_FA[dt.weekday()]} {fa_num(dt.day)} {_MONTHS_FA[dt.month - 1]} "
            f"{_fa_plain(dt.year)} / {fa_num(jd)} {_JALALI_MONTHS[jm - 1]} {_fa_plain(jy)}")


# ——— نرخ‌ها: منابع رایگان بدون کلید (تست‌شده ۲۰۲۶-۱۲-۳۰) ———
def _fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "LuluKhorkhoreBot/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_rates():
    """خروجی: dict با نرخ‌ها برحسب یورو + نام/لینک منبع.
    FX: open.er-api.com (بدون کلید، پایه یورو).
    طلا: api.gold-api.com (بدون کلید، اونس به دلار) و تبدیل به یورو؛
    پشتیبان طلا و FX: فهرست ارزهای fawazahmed0 روی CDN جی‌اس‌دلیور."""
    fx = _fetch_json("https://open.er-api.com/v6/latest/EUR")
    if fx.get("result") != "success":
        raise RuntimeError("FX source returned an error")
    r = fx["rates"]
    out = {"USD": float(r["USD"]), "GBP": float(r["GBP"]),
           "JPY": float(r["JPY"]), "TRY": float(r["TRY"]),
           "source_name": "ExchangeRate-API",
           "source_url": "https://www.exchangerate-api.com"}
    gold_usd = None
    if GOLD_ENABLED:
        try:
            g = _fetch_json("https://api.gold-api.com/price/XAU")
            gold_usd = float(g["price"])
            out["gold_source_name"] = "GoldAPI"
            out["gold_source_url"] = "https://gold-api.com"
        except Exception:
            try:
                alt = _fetch_json("https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/eur.json")
                oz_per_eur = float(alt["eur"]["xau"])
                if oz_per_eur > 0:
                    out["xau_eur"] = 1.0 / oz_per_eur
                    out["gold_source_name"] = "Currency API"
                    out["gold_source_url"] = "https://github.com/fawazahmed0/exchange-api"
            except Exception:
                pass
    if gold_usd:
        out["xau_eur"] = gold_usd / out["USD"]
    return out


def build_rates_text(now=None):
    now = now or berlin_now()
    d = fetch_rates()
    lines = [f"<b>💰 نرخ طلا و ارز — {fa_date_line(now)}</b>"]
    if d.get("xau_eur"):
        lines.append(f"🟡 اونس طلا: {fa_num(d['xau_eur'])} یورو "
                     f"(هر گرم: {fa_num(d['xau_eur'] / 31.1034768, 1)} یورو)")
    else:
        lines.append("🟡 نرخ طلا امروز در دسترس نبود")
    lines.append(f"💵 دلار آمریکا: ۱ دلار = {fa_num(1 / d['USD'], 3)} یورو")
    lines.append(f"💷 پوند انگلیس: ۱ پوند = {fa_num(1 / d['GBP'], 3)} یورو")
    lines.append(f"💴 ین ژاپن: ۱۰۰ ین = {fa_num(100 / d['JPY'], 2)} یورو")
    lines.append(f"🇹🇷 لیر ترکیه: ۱۰۰ لیر = {fa_num(100 / d['TRY'], 2)} یورو")
    lines.append(f"💶 یورو: ۱ یورو = {fa_num(d['USD'], 3)} دلار")
    src_name = d.get("gold_source_name") or d["source_name"]
    src_url = d.get("gold_source_url") or d["source_url"]
    lines.append(f"منبع: {H['esc'](src_name)} — <a href=\"{src_url}\">لینک خبر</a>")
    lines.append(FOOTER_HTML)
    return "\n".join(lines)


# ——— اجرای روتین‌ها ———
def run_rotation_item(kind):
    st = _ensure_state()
    with _lock:
        queue = st["forms"] if kind == "form" else st["videos"]
        key = "form_index" if kind == "form" else "video_index"
        if not queue:
            _log(error=f"صف {'فرم' if kind == 'form' else 'ویدیو'} چرخش خالی است")
            _save()
            return False
        idx = int(st[key]) % len(queue)
        mid = int(queue[idx])
        st[key] = (idx + 1) % len(queue)
        try:
            r = H["api"]("copyMessage", chat_id=HAMSARYABI,
                         from_chat_id=HAMSARYABI, message_id=mid)
            if not r.get("ok"):
                raise RuntimeError(str(r)[:200])
            _log(item=f"چرخش همسریابی: {'فرم' if kind == 'form' else 'ویدیو'} (پیام {mid}) منتشر شد")
            _save()
            return True
        except Exception as e:
            # صف گیر نکند: از این مورد رد می‌شویم ولی خطا در گزارش روزانه می‌آید.
            _log(error=f"چرخش همسریابی: کپی پیام {mid} ناموفق بود ({str(e)[:120]})")
            _save()
            return False


def run_holakouei(slot):
    st = _ensure_state()
    entries = [t for t in _archive() if t.get("slot") == slot]
    if not entries:
        _log(error=f"آرشیو هلاکویی برای نوبت {slot} خالی است")
        _save()
        return False
    key = f"holakouei_{slot}_index"
    with _lock:
        idx = int(st.get(key, 0)) % len(entries)
        entry = entries[idx]
        st[key] = (idx + 1) % len(entries)
        content = st.get("content") or {}
        photo = content.get("photo_file_id")
        audio = (content.get("audio_file_ids") or {}).get(entry["id"])
        label = "صبح" if slot == "morning" else "بعدازظهر"
        if not photo or not audio:
            _log(error=f"نکته هلاکویی {label} منتشر نشد: محتوا (عکس/صدا) هنوز با /setupcontent تنظیم نشده")
            _save()
            _notify_owner("🌿 لولو: نکته هلاکویی امروز منتشر نشد چون عکس و فایل‌های صوتی هنوز تنظیم نشده‌اند. "
                          "دستور /setupcontent رو بزن و قدم‌به‌قدم بفرستشون؛ راهنماش توی پنل روتین‌هاست.")
            return False
        try:
            H["api"]("sendPhoto", chat_id=HAMSARRR, photo=photo,
                     caption="🌿 نکته امروز دکتر هلاکویی 🌿")
            H["send"](HAMSARRR, entry["text"] + "\n\n" + FOOTER_HTML)
            H["api"]("sendAudio", chat_id=HAMSARRR, audio=audio,
                     title=entry.get("audio_title") or None,
                     performer="دکتر فرهنگ هلاکویی")
            _log(item=f"نکته هلاکویی {label} منتشر شد: «{entry.get('audio_title', '')}»")
            _save()
            return True
        except Exception as e:
            _log(error=f"نکته هلاکویی {label} ناموفق بود ({str(e)[:120]})")
            _save()
            return False


def run_question():
    st = _ensure_state()
    qs = _questions()
    if not qs:
        _log(error="لیست سؤال‌های روزانه خالی است")
        _save()
        return False
    with _lock:
        idx = int(st.get("question_index", 0)) % len(qs)
        q = qs[idx]
        st["question_index"] = (idx + 1) % len(qs)
        try:
            H["send"](HAMSARRR,
                      "💬 <b>سؤال گفت‌وگوی امروز</b>\n\n" + H["esc"](q) +
                      "\n\nنظرتون رو همین‌جا بنویسید 🌿\n\n" + FOOTER_HTML)
            _log(item="سؤال گفت‌وگوی روزانه منتشر شد")
            _save()
            return True
        except Exception as e:
            _log(error=f"سؤال روزانه ناموفق بود ({str(e)[:120]})")
            _save()
            return False


def run_rates():
    st = _ensure_state()
    with _lock:
        try:
            text = build_rates_text()
        except Exception as e:
            _log(error=f"نرخ ظهر گرفته نشد ({str(e)[:120]})")
            _save()
            _notify_owner("💰 لولو: نرخ ظهر امروز گرفته نشد؛ منبع نرخ در دسترس نبود. جزئیات توی گزارش شب می‌آد.")
            return False
        photo = (st.get("content") or {}).get("rates_photo_file_id")
        ok_all = True
        for chat in RATE_CHATS:
            try:
                if photo:
                    H["api"]("sendPhoto", chat_id=chat, photo=photo,
                             caption=text, parse_mode="HTML")
                else:
                    H["send"](chat, text)
                _log(item=f"نرخ ظهر در {chat} منتشر شد")
            except Exception as e:
                ok_all = False
                _log(error=f"نرخ ظهر در {chat} ناموفق بود ({str(e)[:120]})")
        _save()
        return ok_all


def run_daily_report():
    st = _ensure_state()
    today = berlin_now().date().isoformat()
    log = st.get("today") or {}
    items = log.get("items", []) if log.get("date") == today else []
    errors = log.get("errors", []) if log.get("date") == today else []
    lines = [f"🗓 <b>گزارش روزانه روتین‌های لولو</b> — {fa_date_line(berlin_now())}"]
    if st.get("stopped_all"):
        lines.append("⛔️ همه روتین‌ها الان با دکمه توقف اضطراری خاموش‌اند.")
    if items:
        lines.append("\n✅ <b>منتشر شد:</b>")
        lines += [f"• {H['esc'](x)}" for x in items]
    else:
        lines.append("\nامروز چیزی منتشر نشد.")
    if errors:
        lines.append("\n⚠️ <b>خطاها:</b>")
        lines += [f"• {H['esc'](x)}" for x in errors]
    _notify_owner("\n".join(lines))


# ——— زمان‌بند ———
def _due_jobs(now):
    """فهرست (کلید یکتا، ساعت، تابع اجرا، نام روتین) برای امروز."""
    jobs = []
    for i, (t, kind) in enumerate(zip(ROTATION_TIMES, ROTATION_KINDS)):
        jobs.append((f"rotation:{i}", t, "rotation",
                     (lambda k: lambda: run_rotation_item(k))(kind)))
    # هلاکویی عمداً این‌جا نیست: انتشارش فرمانی است (کپشن «هلاکویی»)، نه ساعتی.
    jobs.append(("question", QUESTION_TIME, "question", run_question))
    jobs.append(("rates", RATES_TIME, "rates", run_rates))
    jobs.append(("report", REPORT_TIME, None, run_daily_report))
    return jobs


# ——— جبران دیرهنگام (اصلاحیه ۲۰۲۷-۰۱-۰۲) ———
# تا قبل از این اصلاحیه، هر کار فقط وقتی اجرا می‌شد که یک تیکِ زمان‌بند دقیقاً
# داخل همان دقیقه می‌افتاد؛ پس اگه سرویس رایگان رندر خواب بود یا ری‌استارت
# می‌شد، کار آن روز بی‌صدا و برای همیشه از دست می‌رفت (اتفاق ۱ و ۲ ژانویه
# ۲۰۲۷: چرخش و نرخ ظهر هر دو روز نیامدند). حالا هر کار تا مهلتش در همان روز
# جبران می‌شود، جبران در گزارش شب دیده می‌شود و مالک همان لحظه خبر می‌شود.
CATCHUP_DEADLINE = {"rotation": "20:30", "question": "11:59",
                    "rates": "15:00", "report": "23:59"}


def _tick():
    st = _ensure_state()
    now = berlin_now()
    hm = now.strftime("%H:%M")
    today = now.date().isoformat()
    if st["today"].get("date") != today:
        st["today"] = {"date": today, "items": [], "errors": []}
        # مُهرهای روزهای قبل دیگر لازم نیستند؛ این‌طوری وضعیتِ ذخیره‌شده در
        # پیام پین‌شده گروه انبار هم برای همیشه کوچک می‌ماند.
        st["last_runs"] = {k: v for k, v in st.get("last_runs", {}).items()
                           if str(v).startswith(today)}
        _save()
    rotation_fired = False
    for key, at, routine, fn in _due_jobs(now):
        stamp = f"{today} {at}"
        if st["last_runs"].get(key) == stamp or hm < at:
            continue
        late = hm > at
        if late and hm > CATCHUP_DEADLINE.get(routine or "report", "23:59"):
            # مهلت جبران هم گذشته؛ مُهر می‌زنیم تا هر تیک دوباره تلاش نشود و
            # ازدست‌رفتن کار در گزارش شب مالک دیده می‌شود.
            st["last_runs"][key] = stamp
            _log(error=f"کار ساعت {at} امروز از دست رفت (جبران هم دیر بود)")
            _save()
            continue
        if routine == "rotation":
            # در هر تیک فقط یک آیتم چرخش؛ ترتیب صف همیشه حفظ می‌شود و در
            # روزهای سالم هم فقط یک اسلات سر دقیقه‌اش می‌رسد، پس فرقی نیست.
            if rotation_fired:
                continue
            rotation_fired = True
        st["last_runs"][key] = stamp
        _save()
        if routine is None:
            try:
                fn()
            except Exception as e:
                print("routines: report failed:", e, flush=True)
            continue
        if st.get("stopped_all") or not st["toggles"].get(routine, True):
            continue
        try:
            fn()
            if late:
                _log(item=f"⏰ جبران دیرهنگام: {ROUTINE_LABELS.get(routine, key)} "
                          f"ساعت {at} الان منتشر شد")
                _save()
                if st.get("catchup_notice_date") != today:
                    st["catchup_notice_date"] = today
                    _save()
                    _notify_owner("⏰ لولو: امروز چند کار سر ساعتش نرسید (احتمالاً "
                                  "سرویس خواب بوده)؛ دارم جبرانشون می‌کنم. "
                                  "جزئیات توی گزارش ساعت ۲۱ می‌آد.")
        except Exception as e:
            print("routines: job failed:", key, e, flush=True)
            _log(error=f"خطای داخلی روتین {key}: {str(e)[:120]}")
            _save()


def _scheduler():
    time.sleep(90)
    while True:
        try:
            _tick()
        except Exception as e:
            print("routines: scheduler error:", e, flush=True)
        time.sleep(20)


def start():
    _ensure_state()
    threading.Thread(target=_scheduler, daemon=True).start()
    print("routines: scheduler started", flush=True)


# ——— پنل کنترل مالک ———
def _next_runs_text():
    now = berlin_now()
    out = {}
    for key, at, routine, _fn in _due_jobs(now):
        if routine:
            out.setdefault(routine, []).append(at)
    return out


def show_panel(chat_id, msg_id=None):
    st = _ensure_state()
    nxt = _next_runs_text()
    lines = ["🗓 <b>پنل روتین‌های خودکار لولو</b>\n"]
    if st.get("stopped_all"):
        lines.append("⛔️ <b>همه روتین‌ها متوقف‌اند</b> (توقف اضطراری).\n")
    rows = []
    for name, label in ROUTINE_LABELS.items():
        on = st["toggles"].get(name, True) and not st.get("stopped_all")
        times = "، ".join(nxt.get(name, []))
        lines.append(f"{'✅' if on else '⏸'} {label} — {'روشن' if on else 'خاموش'}"
                     + (f" ({times})" if times else ""))
        tgl = "⏸ خاموش‌کردن" if st["toggles"].get(name, True) else "▶️ روشن‌کردن"
        rows.append([(f"{tgl} {label}", f"rt:tgl:{name}"),
                     (f"▶️ اجرای فوری {label}", f"rt:run:{name}")])
    content = st.get("content") or {}
    have_audio = len(content.get("audio_file_ids") or {})
    total_audio = len(_archive())
    lines.append(f"\n🎙 محتوای هلاکویی: عکس {'✅' if content.get('photo_file_id') else '❌'} — "
                 f"فایل صوتی {have_audio} از {total_audio}")
    lines.append("🌿 روش تازه هلاکویی (بدون ساعت ثابت): فایل صوتی یا ویس رو با کپشن «هلاکویی» "
                 "یا «/هلاکویی» همین‌جا بفرست؛ همون لحظه با عکس دکتر هلاکویی توی گروه می‌آد و "
                 "اگه توی کپشن متن نکته رو هم بنویسی، همون متن هم همراهش منتشر می‌شه. "
                 "هر رسانه یا متن دیگه‌ای هم که با «/» شروع بشه و دستور ربات نباشه، "
                 "همان‌طور که هست توی گروه گذاشته می‌شه.")
    lines.append(f"🏦 گروه انبار (حافظه دائمی): {'✅ وصل است' if st.get('storage_chat_id') else '❌ هنوز وصل نشده'}")
    lines.append(f"📋 صف چرخش: {len(st.get('forms', []))} فرم، {len(st.get('videos', []))} ویدیو")
    rows.append([("🎙 تنظیم محتوای هلاکویی (عکس و صداها)", "rt:setup")])
    rows.append([("🏦 راهنمای گروه انبار", "rt:storage")])
    if st.get("stopped_all"):
        rows.append([("▶️ راه‌اندازی دوباره همه روتین‌ها", "rt:resumeall")])
    else:
        rows.append([("⛔️ توقف اضطراری همه روتین‌ها", "rt:stopall")])
    rows.append([("🔙 برگشت به پنل", "own:panel")])
    text = "\n".join(lines)
    if msg_id:
        H["edit"](chat_id, msg_id, text, H["kb"](rows))
    else:
        H["send"](chat_id, text, H["kb"](rows))


def handle_callback(chat_id, msg_id, data):
    """دکمه‌های rt:* — قبل از رسیدن به این‌جا مالک‌بودن و PIN (برای کارهای
    حساس) در bot.py چک شده است."""
    st = _ensure_state()
    if data == "rt:panel":
        show_panel(chat_id, msg_id)
        return
    if data.startswith("rt:tgl:"):
        name = data.split(":", 2)[2]
        if name in ROUTINE_LABELS:
            st["toggles"][name] = not st["toggles"].get(name, True)
            _save()
        show_panel(chat_id, msg_id)
        return
    if data.startswith("rt:run:"):
        name = data.split(":", 2)[2]
        H["edit"](chat_id, msg_id, f"⏳ در حال اجرای فوری {ROUTINE_LABELS.get(name, '')}…")
        if name == "rotation":
            # اجرای فوری چرخش: یکی‌درمیان فرم/ویدیو، با یک شمارنده ساده.
            flip = bool(st.get("runnow_flip"))
            st["runnow_flip"] = not flip
            _save()
            run_rotation_item("video" if flip else "form")
        elif name == "holakouei":
            run_holakouei("morning")
        elif name == "question":
            run_question()
        elif name == "rates":
            run_rates()
        show_panel(chat_id)
        return
    if data == "rt:stopall":
        st["stopped_all"] = True
        _save()
        show_panel(chat_id, msg_id)
        return
    if data == "rt:resumeall":
        st["stopped_all"] = False
        _save()
        show_panel(chat_id, msg_id)
        return
    if data == "rt:setup":
        start_setup(chat_id)
        return
    if data.startswith("rt:setup:"):
        sub = data.split(":", 2)[2]
        if sub == "skip":
            _setup_advance(chat_id)
        elif sub == "cancel":
            st["setup"] = None
            _save()
            H["send"](chat_id, "تنظیم محتوا متوقف شد؛ هر وقت آماده بودی /setupcontent رو بزن.")
        return
    if data.startswith("rt:add:"):
        sub = data.split(":", 2)[2]
        pend = st.get("pending_add")
        if sub in ("form", "video") and pend:
            lst = st["forms"] if sub == "form" else st["videos"]
            mid = int(pend["message_id"])
            if mid not in [int(x) for x in lst]:
                lst.append(mid)
            st["pending_add"] = None
            _save()
            H["edit"](chat_id, msg_id,
                      f"✅ به صف {'فرم‌ها' if sub == 'form' else 'ویدیوها'} اضافه شد (پیام {mid}).")
        else:
            st["pending_add"] = None
            _save()
            H["edit"](chat_id, msg_id, "لغو شد.")
        return
    if data == "rt:storage":
        H["edit"](chat_id, msg_id,
                 "🏦 <b>گروه انبار لولو</b>\n\n"
                 "حافظه سرور رایگان با هر ری‌استارت پاک می‌شود؛ برای همین لولو وضعیتش "
                 "(صف چرخش، نوبت‌ها و روشن/خاموش بودن روتین‌ها) را در یک گروه خصوصی "
                 "به اسم «انبار» نگه می‌دارد تا هیچ‌وقت از دست نرود.\n\n"
                 "راه‌اندازی (فقط یک بار):\n"
                 "۱) یک گروه خصوصی تازه بساز (مثلاً به اسم «انبار لولو»).\n"
                 "۲) ربات لولو (@KarVaZendegiBot) را به گروه اضافه کن و ادمینش کن.\n"
                 "۳) داخل همان گروه بنویس: /setstorage\n"
                 "لولو همان‌جا تأیید می‌کند و از آن لحظه حافظه‌اش دائمی است.",
                 H["kb"]([[("🔙 برگشت به روتین‌ها", "rt:panel")]]))
        return


# ——— تنظیم محتوا: گرفتن عکس و فایل‌های صوتی هلاکویی از مالک ———
def _setup_missing_audio_ids():
    st = _ensure_state()
    have = (st.get("content") or {}).get("audio_file_ids") or {}
    return [t["id"] for t in _archive() if t["id"] not in have]


def _setup_prompt(chat_id):
    st = _ensure_state()
    setup = st.get("setup") or {}
    content = st.get("content") or {}
    if not content.get("photo_file_id"):
        H["send"](chat_id,
                  "🎙 <b>تنظیم محتوای هلاکویی — قدم ۱ از ۲</b>\n\n"
                  "عکس دکتر هلاکویی رو همین‌جا بفرست (همون عکسی که همیشه بالای نکته‌ها می‌آد).")
        return
    skipped = set(setup.get("skipped", []))
    missing_all = _setup_missing_audio_ids()
    missing = [i for i in missing_all if i not in skipped]
    if not missing:
        st["setup"] = None
        _save()
        if missing_all:
            H["send"](chat_id,
                      "تنظیم محتوا فعلاً تمام شد؛ چند فایل صوتی رد شدن. "
                      "هر وقت داشتی‌شون، با /setupcontent دوباره کاملش کن.")
        else:
            H["send"](chat_id,
                      "✅ <b>تنظیم محتوا کامل شد!</b>\n"
                      "عکس و همه فایل‌های صوتی هلاکویی ذخیره شدن و روتین نکته‌ها آماده‌ست. 🌿")
        return
    entry = next(t for t in _archive() if t["id"] == missing[0])
    label = "صبح" if entry["slot"] == "morning" else "بعدازظهر"
    done = len(_archive()) - len(missing_all) + len(skipped & set(missing_all))
    H["send"](chat_id,
              f"🎙 <b>تنظیم محتوای هلاکویی — قدم ۲ از ۲</b> (فایل {done + 1} از {len(_archive())})\n\n"
              f"فایل صوتی نکته {label} «{H['esc'](entry.get('audio_title', ''))}» رو بفرست.\n"
              f"اسم فایل اصلی روی کامپیوتر: <code>{H['esc'](entry.get('audio_file_hint', ''))}</code>",
              H["kb"]([[("⏭ این فایل رو ندارم — رد شو", "rt:setup:skip")],
                       [("❌ پایان تنظیمات", "rt:setup:cancel")]]))


def _setup_advance(chat_id):
    """رد کردن فایل صوتی فعلی در جریان تنظیم (بدون ذخیره file_id)."""
    st = _ensure_state()
    setup = st.setdefault("setup", {"chat_id": int(chat_id), "skipped": []})
    skipped = setup.setdefault("skipped", [])
    missing = [i for i in _setup_missing_audio_ids() if i not in skipped]
    if missing:
        skipped.append(missing[0])
    _save()
    _setup_prompt(chat_id)


def start_setup(chat_id):
    st = _ensure_state()
    st["setup"] = {"chat_id": int(chat_id), "skipped": []}
    _save()
    _setup_prompt(chat_id)


def _setup_active(chat_id):
    st = _ensure_state()
    setup = st.get("setup")
    return bool(setup) and int(setup.get("chat_id") or 0) == int(chat_id)


def _handle_setup_message(msg):
    chat_id = msg["chat"]["id"]
    st = _ensure_state()
    content = st.setdefault("content", {"photo_file_id": None, "audio_file_ids": {}, "rates_photo_file_id": None})
    photos = msg.get("photo")
    audio = msg.get("audio") or (msg.get("document") if (msg.get("document") or {}).get("mime_type", "").startswith("audio/") else None)
    if not content.get("photo_file_id"):
        if photos:
            content["photo_file_id"] = photos[-1]["file_id"]
            _save()
            H["send"](chat_id, "✅ عکس ذخیره شد.")
            _setup_prompt(chat_id)
        else:
            H["send"](chat_id, "📸 اول عکس دکتر هلاکویی رو بفرست (به‌صورت عکس، نه فایل):")
        return True
    missing = [i for i in _setup_missing_audio_ids()
               if i not in (st.get("setup") or {}).get("skipped", [])]
    if not missing:
        _setup_prompt(chat_id)
        return True
    if audio:
        content.setdefault("audio_file_ids", {})[missing[0]] = audio["file_id"]
        _save()
        entry = next(t for t in _archive() if t["id"] == missing[0])
        H["send"](chat_id, f"✅ فایل صوتی «{H['esc'](entry.get('audio_title', ''))}» ذخیره شد.")
        _setup_prompt(chat_id)
    else:
        H["send"](chat_id, "🎙 فایل صوتی همین نکته رو بفرست (mp3)، یا دکمه «رد شو» رو بزن.")
    return True


# ——— فوروارد فرم/ویدیو از کانال → افزودن به صف چرخش ———
def _handle_forward(msg):
    fwd_chat = msg.get("forward_from_chat") or {}
    fwd_mid = msg.get("forward_from_message_id")
    if not fwd_mid or (fwd_chat.get("username") or "").lower() != "hamsaryabi2023":
        return False
    st = _ensure_state()
    st["pending_add"] = {"message_id": int(fwd_mid)}
    _save()
    H["send"](msg["chat"]["id"],
              f"این پیام کانال همسریابی (شماره {fwd_mid}) به صف چرخش اضافه بشه؟",
              H["kb"]([[("📄 افزودن به صف فرم‌ها", "rt:add:form"),
                        ("🎬 افزودن به صف ویدیوها", "rt:add:video")],
                       [("❌ لغو", "rt:add:cancel")]]))
    return True


# ——— فرمان مستقیم مالک (اسلش): انتشار فوری در گروه دوستیابی ———
# قانون نهایی ماهان (۲۰۲۶-۱۲-۳۱): اسلش خودش علامت است. فقط مالک، فقط چت
# خصوصی، و فقط وقتی جریان /setupcontent فعال نیست:
#   • فایل صوتی/ویس/فایل صوتی با کپشن شامل «هلاکویی» (با یا بدون اسلش اول)
#     → نکته هلاکویی: اول عکس ذخیره‌شده دکتر، بعد متن باقی‌مانده کپشن
#     (اگه چیزی بماند)، بعد خود صدا.
#   • هر رسانه دیگری که کپشنش با «/» شروع شود → همان‌طور که هست در گروه،
#     با کپشن تازه‌ای که بعد از اسلش می‌ماند. اگه کپشن با «/هلاکویی» شروع
#     شود ولی رسانه صدا نباشد، متن بعد از «هلاکویی» کپشن تازه است.
#   • متن ساده‌ای که با «/» شروع شود و دستور شناخته‌شده ربات نباشد →
#     متن بعد از اسلش در گروه منتشر می‌شود.
# پیام غیرمالک یا چت گروهی با این قالب‌ها کاملاً نادیده گرفته می‌شود.
KNOWN_COMMANDS = {
    # دستورهای bot.py و routines.py (و پشتیبان، برای اشتباه‌نگرفتن):
    "/start", "/new", "/panel", "/stats", "/routines", "/setupcontent",
    "/setstorage", "/setpin", "/owner_setup", "/activate",
    "/resetposhtiban", "/resetlulu", "/status", "/report",
    "/restart", "/backup", "/restore",
}

_SEND_ASIS = {"photo": ("sendPhoto", "photo"), "video": ("sendVideo", "video"),
              "audio": ("sendAudio", "audio"), "voice": ("sendVoice", "voice"),
              "document": ("sendDocument", "document")}


def _msg_media(msg):
    """(نوع، file_id) رسانه پیام؛ (None, None) اگه پیام رسانه‌ای ندارد."""
    if msg.get("audio"):
        return "audio", msg["audio"]["file_id"]
    if msg.get("voice"):
        return "voice", msg["voice"]["file_id"]
    doc = msg.get("document") or {}
    if doc.get("file_id"):
        if (doc.get("mime_type") or "").startswith("audio/"):
            return "audio", doc["file_id"]
        return "document", doc["file_id"]
    if msg.get("video"):
        return "video", msg["video"]["file_id"]
    photos = msg.get("photo")
    if photos:
        return "photo", photos[-1]["file_id"]
    return None, None


def _holakouei_extra_text(caption):
    """متن نکته از کپشن فرمان هلاکویی: اسلش اول و واژه‌های «دکتر/هلاکویی» حذف."""
    t = (caption or "").strip()
    if t.startswith("/"):
        t = t[1:].lstrip()
    for w in ("دکتر", "هلاکویی"):
        t = t.replace(w, " ")
    return " ".join(t.split()).strip(" :：-،")


def _post_owner_holakouei(msg, kind, fid, caption):
    chat_id = msg["chat"]["id"]
    st = _ensure_state()
    photo = (st.get("content") or {}).get("photo_file_id")
    if not photo:
        H["send"](chat_id,
                  "🌿 عکس دکتر هلاکویی هنوز تنظیم نشده؛ اول دستور /setupcontent رو بزن و "
                  "عکس رو بفرست تا نکته‌ها با عکس منتشر بشن.")
        return True
    extra = _holakouei_extra_text(caption)
    try:
        H["api"]("sendPhoto", chat_id=HAMSARRR, photo=photo,
                 caption="🌿 نکته امروز دکتر هلاکویی 🌿")
        if extra:
            H["send"](HAMSARRR, H["esc"](extra) + "\n\n" + FOOTER_HTML)
        if kind == "voice":
            H["api"]("sendVoice", chat_id=HAMSARRR, voice=fid)
        else:
            H["api"]("sendAudio", chat_id=HAMSARRR, audio=fid,
                     performer="دکتر فرهنگ هلاکویی")
        _log(item="نکته هلاکویی با فرمان مستقیم مالک منتشر شد")
        _save()
        H["send"](chat_id, "✅ گذاشتم تو گروه دوستیابی")
        return True
    except Exception as e:
        _log(error=f"انتشار نکته هلاکویی با فرمان مالک ناموفق بود ({str(e)[:120]})")
        _save()
        H["send"](chat_id, "❌ انتشار نکته هلاکویی ناموفق بود؛ دوباره تلاش کن.")
        return True


def _post_media_asis(msg, kind, fid, caption_text):
    """انتشار همان رسانه در گروه، با کپشن تازه (خالی = بدون کپشن)."""
    chat_id = msg["chat"]["id"]
    method, field = _SEND_ASIS[kind]
    params = {"chat_id": HAMSARRR, field: fid}
    if caption_text:
        params["caption"] = caption_text
    try:
        H["api"](method, **params)
        _log(item="رسانه مالک با فرمان اسلش، همان‌طور که بود در گروه منتشر شد")
        _save()
        H["send"](chat_id, "✅ گذاشتم تو گروه دوستیابی")
        return True
    except Exception as e:
        _log(error=f"انتشار رسانه مالک با فرمان اسلش ناموفق بود ({str(e)[:120]})")
        _save()
        H["send"](chat_id, "❌ انتشار در گروه ناموفق بود؛ دوباره تلاش کن.")
        return True


def _handle_owner_command(msg):
    """فرمان اسلش مالک در چت خصوصی. True یعنی پیام مصرف شد."""
    chat_id = msg["chat"]["id"]
    oid = _owner_id()
    sender = (msg.get("from") or {}).get("id")
    if not oid or sender is None or int(sender) != int(oid):
        return False
    if (msg.get("chat") or {}).get("type") not in (None, "private"):
        return False
    kind, fid = _msg_media(msg)
    caption = msg.get("caption") or ""
    if kind:
        if "هلاکویی" in caption and kind in ("audio", "voice"):
            return _post_owner_holakouei(msg, kind, fid, caption)
        if caption.startswith("/"):
            body = caption[1:].lstrip()
            first = body.split()[0] if body.split() else ""
            if first == "هلاکویی":
                # رسانه غیرصوتی با «/هلاکویی»: همان‌طور که هست، با متن باقی‌مانده.
                return _post_media_asis(msg, kind, fid, body[len("هلاکویی"):].strip())
            return _post_media_asis(msg, kind, fid, body)
        return False
    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        return False
    cmd = text.split()[0].split("@")[0].lower()
    if cmd in KNOWN_COMMANDS:
        return False
    body = text[1:].strip()
    if not body:
        return False
    try:
        H["send"](HAMSARRR, H["esc"](body))
        _log(item="متن مالک با فرمان اسلش در گروه منتشر شد")
        _save()
        H["send"](chat_id, "✅ گذاشتم تو گروه دوستیابی")
        return True
    except Exception as e:
        _log(error=f"انتشار متن مالک با فرمان اسلش ناموفق بود ({str(e)[:120]})")
        _save()
        H["send"](chat_id, "❌ انتشار در گروه ناموفق بود؛ دوباره تلاش کن.")
        return True


def handle_private_message(msg):
    """قلاب پیام خصوصی مالک (از bot.py صدا زده می‌شود): جریان تنظیم محتوا،
    فورواردهای کانال همسریابی و فرمان‌های مستقیم مالک (اسلش/هلاکویی).
    True یعنی پیام مصرف شد."""
    chat_id = msg["chat"]["id"]
    if _setup_active(chat_id):
        return _handle_setup_message(msg)
    if msg.get("forward_from_chat"):
        return _handle_forward(msg)
    return _handle_owner_command(msg)


# ——— گروه انبار ———
def set_storage(chat_id, title=""):
    st = _ensure_state()
    st["storage_chat_id"] = int(chat_id)
    st["storage_msg_id"] = None
    _save_local()
    _remote_save()
    _save()
    try:
        H["send"](int(chat_id),
                  "🏦 <b>انبار لولو فعال شد.</b>\n"
                  "از این به بعد وضعیت روتین‌های خودکار لولو (صف چرخش، نوبت‌ها و تنظیمات) "
                  "همین‌جا در پیام پین‌شده نگه داشته می‌شود تا با ری‌استارت سرور از دست نرود. "
                  "این گروه را پاک نکن و پیام پین‌شده را دست نزن. 🌿")
    except Exception:
        pass
    oid = _owner_id()
    if oid:
        _notify_owner(
            "🏦 لولو: گروه انبار وصل شد و حافظه روتین‌ها از این به بعد در پیام پین‌شده همان گروه نگه داشته می‌شود.\n\n"
            "🔒 <b>یک قدم آخر برای دائمی‌شدن کامل:</b> آیدی عددی گروه انبار اینه:\n"
            f"<code>{int(chat_id)}</code>\n"
            "این را در تنظیمات Render سرویس لولو، بخش Environment، با اسم "
            "<code>ROUTINES_STORAGE_CHAT</code> وارد کن تا بعد از هر ری‌استارت یا "
            "دیپلوی تازه هم لولو گروه انبارش را گم نکند. (راهنمای قدم‌به‌قدم در فایل استقرار هست.)")

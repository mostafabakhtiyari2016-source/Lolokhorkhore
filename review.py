#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ابزار بررسی آگهی‌ها برای Muse:
  python3 review.py list
  python3 review.py approve KV-1001
  python3 review.py reject KV-1001 "دلیل و چیزی که کم است"
"""
import json, os, sys, urllib.request, urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
ENV = {}
with open(os.path.join(BASE, ".env")) as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            ENV[k.strip()] = v.strip()
TOKEN = ENV["BOT_TOKEN"]
GROUP = "@" + ENV.get("GROUP_USERNAME", "KarVaZendegiAlman")
API = f"https://api.telegram.org/bot{TOKEN}/"
PENDING_F = os.path.join(BASE, "pending.json")
PUBLISHED_F = os.path.join(BASE, "published.json")

def load(p, d):
    try:
        with open(p) as f: return json.load(f)
    except Exception: return d

def save(p, data):
    tmp = p + ".tmp"
    with open(tmp, "w") as f: json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)

def api(method, **params):
    data = urllib.parse.urlencode(
        {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
         for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(API + method, data=data)
    with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)

CARDS_F = os.path.join(BASE, "assets", "file_ids.json")

def ad_text(ad):
    if ad.get("model"):
        body = (f"🚗 مدل: {ad.get('model','')}\n"
                f"📅 سال ساخت: {ad.get('year','')}\n"
                f"🛣 کارکرد: {ad.get('mileage','')} کیلومتر\n"
                f"⚠️ تصادف: {ad.get('accident','')}\n\n"
                f"{ad.get('desc','')}\n\n")
        place = f"🏙 شهر: {ad.get('city','')}\n"
    else:
        body = f"{ad.get('desc','')}\n\n"
        place = f"🏙 شهر: {ad.get('city','')} — 📍 {ad.get('area','')}\n"
    title = ad.get("title") or ad.get("model") or ""
    extra = ""
    if ad.get("size"):
        extra += f"📐 متراژ: {ad['size']} متر\n"
    if ad.get("rooms") and ad.get("rooms") != "—":
        extra += f"🚪 اتاق: {ad['rooms']}\n"
    cat_clean = ad.get("category", "")
    for ch in "🏠🏡🏘🏪🌳📦🚗🛵🛋💼🔧🗂️ ":
        cat_clean = cat_clean.replace(ch, "_") if ch == " " else cat_clean.replace(ch, "")
    cat_clean = cat_clean.strip("_")
    tags = f"#{ad.get('city','')} #{cat_clean} #کار_و_زندگی_در_آلمان"
    return (f"{ad.get('category','')}\n"
            f"<b>{title}</b>\n\n"
            f"{body}"
            f"{extra}"
            f"💶 قیمت: {ad.get('price','')}\n"
            f"{place}"
            f"📞 تماس: {ad.get('contact','')}\n\n"
            f"🔖 کد آگهی: {ad['code']}\n"
            + (f"🆔 شناسه آگهی‌دهنده: {ad['member_id']}\n" if ad.get("member_id") else "")
            + f"{tags}\n"
            f"➖➖➖➖➖➖\n"
            f"🌿 کار و زندگی در آلمان: {GROUP}\n"
            f"🤖 ثبت آگهی: @KarVaZendegiBot")

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    pending = load(PENDING_F, [])
    if cmd == "list":
        print(json.dumps(pending, ensure_ascii=False, indent=1))
        return
    code = sys.argv[2]
    ad = next((a for a in pending if a["code"] == code), None)
    if not ad:
        print("NOT_FOUND"); return
    if cmd == "approve":
        photos = ad.get("photos") or ([ad["photo"]] if ad.get("photo") else [])
        video = ad.get("video")
        photo = photos[0] if photos else None
        text = ad_text(ad)
        if video and not photos:
            res = api("sendVideo", chat_id=GROUP, video=video,
                      caption=text, parse_mode="HTML")
        elif len(photos) >= 2:
            media = [{"type": "photo", "media": p} for p in photos[:10]]
            media[0].update({"caption": text, "parse_mode": "HTML"})
            if video:
                media.append({"type": "video", "media": video})
            res = api("sendMediaGroup", chat_id=GROUP, media=media)
            if res.get("ok"):
                res = {"ok": True, "result": res["result"][0]}
        elif photo:
            res = api("sendPhoto", chat_id=GROUP, photo=photo,
                      caption=text, parse_mode="HTML")
        else:
            cards = load(CARDS_F, {})
            card = cards.get(ad.get("category", ""))
            if card:
                res = api("sendPhoto", chat_id=GROUP, photo=card,
                          caption=text, parse_mode="HTML")
                photo = card
            else:
                res = api("sendMessage", chat_id=GROUP, text=text,
                          parse_mode="HTML", disable_web_page_preview=True)
        link = ""
        mid = None
        if res.get("ok"):
            mid = res["result"]["message_id"]
            link = f"https://t.me/{GROUP[1:]}/{mid}"
        published = load(PUBLISHED_F, [])
        ad["status"] = "published"; ad["link"] = link
        ad["group_msg_id"] = mid
        ad["text"] = ad_text(ad)
        ad["has_photo"] = bool(photo)
        published.append(ad); save(PUBLISHED_F, published)
        save(PENDING_F, [a for a in pending if a["code"] != code])
        api("sendMessage", chat_id=ad["user_id"],
            text=(f"🎉 آگهی‌ات با کد <b>{code}</b> تأیید و در گروه منتشر شد!\n{link}\n\n"
                  "وقتی فروخته یا اجاره داده شد، دکمه زیر رو بزن تا آگهی بسته بشه:"),
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [[{"text": "✅ فروخته شد / بسته شود",
                                                "callback_data": f"sold:{code}"}]]})
        print("PUBLISHED", link)
    elif cmd == "reject":
        reason = sys.argv[3] if len(sys.argv) > 3 else "آگهی ناقص است."
        save(PENDING_F, [a for a in pending if a["code"] != code])
        api("sendMessage", chat_id=ad["user_id"],
            text=(f"سلام 🌿 آگهی‌ات با کد <b>{code}</b> فعلاً منتشر نشد:\n\n{reason}\n\n"
                  "لطفاً اصلاحش کن و با /start دوباره بفرست. ممنون 🙏"),
            parse_mode="HTML")
        print("REJECTED")

if __name__ == "__main__":
    main()

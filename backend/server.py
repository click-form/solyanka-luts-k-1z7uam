#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Бутерброд з ковбасою · 55г · 38,00","1":"Оселедець з цибулею · 100г · 80,00","2":"Сало в спеціях · 100г · 58,00","3":"М'ясна тарілка · 220,00","4":"Огірки солені · 100г · 32,00","5":"Закуска «Русь» · 200г · 80,00","6":"Салат Солянка · 200г, (грильовані овочі, свинина, аджика) · 170,00","7":"Салат Сезам · 158,00","8":"Салат Цезар з куркою · 148,00","9":"Салат з язиком · 200г, (язик, яйця, огірки сол, перець, майонез) · 158,00","10":"Салат Грецький · 130,00","11":"Салат Овочевий · 72,00","12":"Салат з капусти · 150г · 54,00","13":"Салат з буряка · 150г, (буряк, горіхи, часник, майонез) · 54,00","14":"Солянка м'ясна · 300/20г · 97,00","15":"Борщ український · 300/20/20г · 70,00","16":"Суп-пюре з печериць · 300г · 97,00","17":"Чебурек «Мікс» (з м'ясом і сиром) · 200г · 90,00","18":"Чебурек з м'ясом · 160г · 70,00","19":"Чебурек з сиром сулугуні · 160г · 70,00","20":"Пельмені в горщику · 150,00","21":"Пельмені зі свининою · 250г · 90,00","22":"Вареники з картоплею · 250г · 74,00","23":"Вареники з лівером · 250г · 80,00","24":"Вареники з вишнею · 250г · 90,00","25":"Морозиво з фруктами · 200г · 55,00","26":"Морозиво з топінгом · 50г · 18,00","27":"Сирники з сметаною · 150/30г · 45,00","28":"Фрукти · ваг. (яблуко/ банан/ апельсин/ ківі) 100г · 18,00","29":"Шоколад \"Корона\" молочний/чорний 90г · шт. · 40,00","30":"Шоколад \"Рошен\" з цілим горіхом 90г · шт. · 50,00","31":"Цукерки \"Монблан\" · шт. · 12,00","32":"Цукерки \"Ферреро\" · шт. · 20,00","33":"Цукерки \"Рафаелло\" · шт. · 18,00","34":"Кава Еспрессо · 60 г · 20,00","35":"Кава Американо · 120г · 20,00","36":"Капучіно · 150 г · 26,00","37":"Кава лате · 250г · 32,00","38":"Шоколадний напій «Несквік» · 250г · 32,00","39":"Чай заварний · (чорний/ зелений/ трав'яний/фруктовий) 200г · 28,00","40":"Молоко · 100 мл · 6,00","41":"Піца з копченостями · 190,00","42":"Піца з куркою · (курка, ананас, кукурудза, помідор, сир), 500г · 190,00","43":"Піца м'ясна · (шинка, салямі, помідор, маслини, сир), 500г · 190,00","44":"Омлет з шинкою та помідором · 230г · 90,00","45":"«Словацький делікатес» · 215,00","46":"Деруни з піджаркою · 200/100г · 140,00","47":"Філе хека запечене під сиром · 180г · 170,00","48":"Ребра запечені в томатно-медовому соусі ваг. · 100г · 80,00","49":"Пательня «Селянська» · 210,00","50":"Пательня «Мисливська» · 210,00","51":"Свіжина на сковороді · (свиняча вирізка, цибуля, часник), 250г · 180,00","52":"Відбивна зі свинини · 150г · 80,00","53":"Відбивна з курячого філе · 150г · 80,00","54":"Біфстроганов з курки з грибами · 200г · 120,00","55":"Печінка куряча на яблуках · 280г · 140,00","56":"Рис з овочами · 200г · 58,00","57":"Гречка з грибами · 200г · 58,00","58":"Картопля Фрі · 150/30г · 65,00","59":"Пюре картопляне · 200г · 58,00","60":"Овочі гриль · 150г · 100,00","61":"і6 · кус · 3,00","62":"УС (хрін/ гірчиця/ кетчуп/ майонез) · 50г · 20,00","63":"етана · 50г · 20,00","64":"мон · 100г · 30,00"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu", "pickup") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if (mode == "pickup" and not items) or not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        pickup = order["mode"] == "pickup"
        if pickup:
            guests = None
        if (not pickup and not 1 <= guests <= MAX_GUESTS) or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        title = "Самовивіз · без бронювання столика" if pickup else "Нове бронювання столика"
        text = f"<b>{title}</b>\n{html.escape(SITE_NAME)}\n\nІм'я: {html.escape(name)}\nТелефон: {html.escape(phone)}\n"
        if pickup:
            text += f"Дата отримання: {date}\nЧас отримання: {time_}\n"
        else:
            text += f"Дата: {date}\nЧас: {time_}\nГостей: {guests}\n"
        text += "Коментар: " + html.escape(comment or "-")
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()

# -*- coding: utf-8 -*-
"""Ahu Goozlum Telegram bot - repaired reliability update."""
from flask import Flask, request, jsonify
import requests
import json
import random
import datetime
import os
import threading
import time
import logging
import sqlite3
from cryptography.fernet import Fernet, InvalidToken

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ahu_bot")

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
OWNER_CHAT_ID = "8246257644"
PARTNER_CHAT_ID = "7706282234"
PASSWORD = os.environ.get("GALLERY_PASSWORD", "1386")
WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()

BIRTH_DAY, BIRTH_MONTH = 8, 8
IRAN_TZ = datetime.timezone(datetime.timedelta(hours=3, minutes=30))
WEBSITE_URL = "https://nesa-bot.onrender.com"
AUTHORIZED_USERS = {OWNER_CHAT_ID, PARTNER_CHAT_ID}
user_access = {}
PENDING_USERS = {}
BROADCAST_SELECTIONS = {}
BOT_ACTIVE = True

DATA_DIR = os.environ.get("DATA_DIR", ".").strip() or "."
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "bot_users.sqlite3")
KEY_PATH = os.path.join(DATA_DIR, "journal_encryption.key")

BROADCAST_TEXT = (
    "📢 اطلاعیه رسمی ربات\n\n"
    "کاربر گرامی، ربات بروزرسانی شد و بخش‌های جدیدی به آن اضافه شده است.\n"
    "برای مشاهده امکانات جدید، ربات را باز کنید و از منوی اصلی استفاده کنید.\n\n"
    "با تشکر از همراهی شما ❤️"
)
JOURNAL_TITLES = {"apology": "معذرت‌نامه", "hurt": "ناراحتی"}

def iran_now():
    return datetime.datetime.now(datetime.timezone.utc).astimezone(IRAN_TZ)

def db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    now = iran_now().isoformat()
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS bot_users(
            chat_id TEXT PRIMARY KEY, first_name TEXT DEFAULT '', last_name TEXT DEFAULT '',
            username TEXT DEFAULT '', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            approved INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS relationship_notes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, author_id TEXT NOT NULL,
            author_name TEXT DEFAULT '', encrypted_body BLOB NOT NULL, created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS gallery_photos(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            section TEXT NOT NULL,
            file_id TEXT NOT NULL,
            caption TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS processed_updates(
            update_id INTEGER PRIMARY KEY, processed_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS activity(
            chat_id TEXT PRIMARY KEY, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            count INTEGER NOT NULL DEFAULT 0, last_action TEXT DEFAULT '',
            first_name TEXT DEFAULT '', last_name TEXT DEFAULT '', username TEXT DEFAULT '')""")

        # Add columns if an older database exists.
        cols = {row[1] for row in c.execute("PRAGMA table_info(bot_users)").fetchall()}
        for name, definition in (
            ("first_name", "TEXT DEFAULT ''"),
            ("last_name", "TEXT DEFAULT ''"),
            ("username", "TEXT DEFAULT ''"),
            ("first_seen", "TEXT"),
            ("last_seen", "TEXT"),
            ("approved", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in cols:
                c.execute(f"ALTER TABLE bot_users ADD COLUMN {name} {definition}")

        # approved is a literal in SQL, so only four values are bound here.
        c.execute("""INSERT OR IGNORE INTO bot_users
            (chat_id,first_name,first_seen,last_seen,approved) VALUES(?,?,?, ?,1)""",
            (OWNER_CHAT_ID, "مالک", now, now))
        c.execute("""INSERT OR IGNORE INTO bot_users
            (chat_id,first_name,first_seen,last_seen,approved) VALUES(?,?,?, ?,1)""",
            (PARTNER_CHAT_ID, "❤️ پارتنر", now, now))
        c.execute("UPDATE bot_users SET approved=1 WHERE chat_id IN (?,?)",
                  (OWNER_CHAT_ID, PARTNER_CHAT_ID))

def get_cipher():
    configured = os.environ.get("JOURNAL_ENCRYPTION_KEY", "").strip()
    if configured:
        return Fernet(configured.encode("ascii"))
    if os.path.exists(KEY_PATH):
        with open(KEY_PATH, "rb") as f:
            key = f.read().strip()
    else:
        key = Fernet.generate_key()
        with open(KEY_PATH, "wb") as f:
            f.write(key)
        try:
            os.chmod(KEY_PATH, 0o600)
        except OSError:
            pass
    return Fernet(key)

init_db()
JOURNAL_CIPHER = get_cipher()

PHOTOS = {
    "📸 عکس ۱": {"path": "photos/IMG_20260801_224828_501.jpg", "caption": "🌹 عشق زندگیم... ❤️"},
    "📸 عکس ۲": {"path": "photos/null_14041109_222510829.jpg", "caption": "💫 قلب من... تو هستی"},
    "📸 عکس ۳": {"path": "photos/null_14041125_153021650.jpg", "caption": "🌸 بهار زندگی من..."},
    "📸 عکس ۴": {"path": "photos/IMG_20260707_153249_974.jpg", "caption": "🌙 ماه شب‌های من..."},
    "📸 عکس ۵": {"path": "photos/IMG_20260709_234307_968.jpg", "caption": "☀️ روشن‌ترین روز من..."},
    "📸 عکس ۶": {"path": "photos/IMG_20260719_211523_837.jpg", "caption": "❤️ تمام دنیای من..."},
    "📸 عکس ۷": {"path": "https://i.postimg.cc/5tDhyRgM/IMG-20260318-184739-714.jpg", "caption": "💖 عکس مخصوص... ❤️"},
    "📸 عکس جدید": {"path": "photos/file_00000000f1788210bc5e8d993e16a277.png", "caption": "🌹 این عکس مخصوص توست... ❤️"},
}
DEER_GALLERY = [
    ("https://i.postimg.cc/ZK4LFvRb/IMG-20261009-142818-837.jpg", "🦌 آهوی من... ❤️"),
    ("https://i.postimg.cc/gkmKqLJG/IMG-20261014-185713-111.jpg", "🌹 زیبای من..."),
    ("https://i.postimg.cc/wTgkcRvx/IMG-20261014-185714-929.jpg", "❤️ قشنگ‌ترین قاب من"),
    ("https://i.postimg.cc/SNkG7Ysy/IMG-20261014-185716-547.jpg", "✨ ماه من"),
    ("https://i.postimg.cc/L6D3y4YK/IMG-20261014-185718-400.jpg", "🌸 عزیز دلم"),
    ("https://i.postimg.cc/CL7svMBp/IMG-20261014-185728-651.jpg", "💖 تمام زیبایی من"),
    ("https://i.postimg.cc/nc2GdVjt/IMG-20261014-185728-937.jpg", "🌷 جانِ دلم"),
    ("https://i.postimg.cc/ZKHxfYBS/IMG-20261014-185729-001.jpg", "🦌 آهوی دوست‌داشتنی من ❤️"),
]
SECOND_QUOTES = [
    "هر ثانیه‌ای که می‌گذرد، عشق من به تو عمیق‌تر می‌شود... ❤️",
    "ثانیه‌ها می‌گذرند، اما عشق من به تو هرگز کهنه نمی‌شود... 🌹",
    "در هر ثانیه‌ای از زندگی‌ام، تو را نفس می‌کشم... 💫",
    "هر ثانیه که می‌گذرد، یک دلیل تازه برای دوست داشتن تو پیدا می‌کنم... ❤️",
]
BIRTHDAY_MESSAGE = """🎂 تولدت مبارک، ahu goozlum... ❤️

امروز فقط یک روز معمولی نیست...
امروز روزی است که یک فرشته پا به این دنیا گذاشت؛ فرشته‌ای که بعدها تمام دنیای من شد. 🌻

🍃 تولدت مبارک، زیباترین فصل زندگی من...

هر بار که لبخند می‌زنی، انگار یک گوشه از دنیا روشن‌تر می‌شود.
هر بار که صدایت را می‌شنوم، قلبم آرام‌تر می‌زند.
و هر بار که به تو فکر می‌کنم، می‌فهمم چقدر خوش‌شانسم که تو را در زندگی‌ام دارم.

🌻 نسا جان... امیدوارم امسال برایت پر از آرامش، خنده، اتفاق‌های قشنگ و آرزوهای برآورده‌شده باشد.

❤️ من همیشه کنارتم. نه فقط امروز، بلکه در تمام روزهایی که پیش رو داریم.

🎂 تولدت مبارک عشق من... 🌻
همیشه بخند ❤️ چون لبخندت زیباترین چیز دنیاست."""

def api_call(method, chat_id=None, data=None, files=None, timeout=30):
    if not TOKEN:
        log.error("BOT_TOKEN is missing")
        return False, {"description": "BOT_TOKEN is missing"}
    payload = dict(data or {})
    if chat_id is not None:
        payload["chat_id"] = str(chat_id)
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/{method}",
            data=payload, files=files, timeout=timeout
        )
        try:
            body = response.json()
        except Exception:
            body = {"description": response.text[:500]}
        if response.status_code != 200 or not body.get("ok"):
            log.error("Telegram %s failed: HTTP %s | %s", method, response.status_code, body)
            return False, body
        return True, body
    except requests.RequestException:
        log.exception("Telegram API request failed")
        return False, {"description": "request failed"}

def send_message(chat_id, text, reply_markup=None, protect_content=True):
    data = {"text": str(text), "protect_content": str(bool(protect_content)).lower()}
    if reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    ok, _ = api_call("sendMessage", chat_id, data, timeout=25)
    return ok

def send_media(method, chat_id, media_key, media, caption="", protect_content=True, extra=None, timeout=120):
    if not media:
        return False
    data = {"caption": caption or "", "protect_content": str(bool(protect_content)).lower()}
    if extra:
        data.update({key: value for key, value in extra.items() if value not in (None, "")})
    files = None
    if isinstance(media, str) and media.startswith("file_id:"):
        data[media_key] = media.split(":", 1)[1]
    elif isinstance(media, str) and media.startswith("http"):
        data[media_key] = media
    elif isinstance(media, str) and os.path.isfile(media):
        try:
            files = {media_key: open(media, "rb")}
        except OSError:
            log.exception("Cannot open media %s", media)
            return False
    else:
        log.error("Media not found: %s", str(media)[:100])
        return False
    try:
        return api_call(method, chat_id, data, files, timeout)[0]
    finally:
        if files:
            for file_obj in files.values():
                file_obj.close()

def send_photo(cid, media, caption="", protect_content=True):
    return send_media("sendPhoto", cid, "photo", media, caption, protect_content, timeout=60)

def send_video(cid, media, caption="", protect_content=True):
    return send_media("sendVideo", cid, "video", media, caption, protect_content, timeout=150)

def send_audio(cid, media, caption="", title="", performer="", protect_content=True):
    return send_media("sendAudio", cid, "audio", media, caption, protect_content,
                      {"title": title, "performer": performer}, 150)

def send_document(cid, media, caption="", protect_content=True):
    return send_media("sendDocument", cid, "document", media, caption, protect_content, timeout=150)

def send_voice(cid, media, caption="", protect_content=True):
    return send_media("sendVoice", cid, "voice", media, caption, protect_content, timeout=150)

def main_keyboard(cid=None):
    rows = [
        ["📸 عکس‌ها"], ["🦌 آهوی من"], ["💌 معذرت‌نامه", "💔 ناراحتی‌ها"],
        ["📅 روز آشنایی", "⏳ ساعت تا تولدت"], ["💬 چت دوطرفه"],
    ]
    if str(cid) == OWNER_CHAT_ID:
        rows += [["➕ افزودن عکس به گالری"], ["📊 وضعیت پارتنر"], ["📢 ارسال پیام بروزرسانی"]]
    rows += [["🔙 بازگشت به منو"]]
    return {"keyboard": rows, "resize_keyboard": True}

def photo_keyboard():
    rows = [
        ["📸 عکس ۱", "📸 عکس ۲", "📸 عکس ۳"],
        ["📸 عکس ۴", "📸 عکس ۵", "📸 عکس ۶"],
        ["📸 عکس ۷", "📸 عکس جدید"],
    ]
    with db() as c:
        added = c.execute(
            "SELECT id FROM gallery_photos WHERE section='photos' ORDER BY id"
        ).fetchall()
    for (photo_id,) in added:
        rows.append([f"📸 عکس اضافه {photo_id}"])
    rows.append(["🔙 بازگشت به منو"])
    return {"keyboard": rows, "resize_keyboard": True}

def chat_keyboard():
    return {"keyboard": [
        ["📤 ارسال پیام"], ["📤 ارسال عکس", "📤 ارسال فیلم"],
        ["📤 ارسال موزیک"], ["🔙 بازگشت به منو"],
    ], "resize_keyboard": True}

def password_keyboard():
    return {"keyboard": [["🔙 بازگشت به منو"]], "resize_keyboard": True}

def remember_user(cid, first="", last="", username="", register=False):
    cid = str(cid)
    now = iran_now().isoformat()
    with db() as c:
        exists = c.execute("SELECT 1 FROM bot_users WHERE chat_id=?", (cid,)).fetchone()
        if not exists and not register and cid not in AUTHORIZED_USERS:
            return
        c.execute("""INSERT INTO bot_users
            (chat_id,first_name,last_name,username,first_seen,last_seen,approved)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(chat_id) DO UPDATE SET
            first_name=CASE WHEN excluded.first_name!='' THEN excluded.first_name ELSE bot_users.first_name END,
            last_name=CASE WHEN excluded.last_name!='' THEN excluded.last_name ELSE bot_users.last_name END,
            username=CASE WHEN excluded.username!='' THEN excluded.username ELSE bot_users.username END,
            last_seen=excluded.last_seen""",
            (cid, first or "", last or "", username or "", now, now,
             1 if cid in AUTHORIZED_USERS else 0))

def is_approved(cid):
    cid = str(cid)
    if cid in AUTHORIZED_USERS:
        return True
    with db() as c:
        row = c.execute("SELECT approved FROM bot_users WHERE chat_id=?", (cid,)).fetchone()
    return bool(row and row[0])

def register_activity(cid, action, chat):
    if cid == OWNER_CHAT_ID:
        return
    now = iran_now().isoformat()
    first = chat.get("first_name", "")
    last = chat.get("last_name", "")
    username = chat.get("username", "")
    with db() as c:
        c.execute("""INSERT INTO activity
            (chat_id,first_seen,last_seen,count,last_action,first_name,last_name,username)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(chat_id) DO UPDATE SET
            last_seen=excluded.last_seen,count=activity.count+1,last_action=excluded.last_action,
            first_name=CASE WHEN excluded.first_name!='' THEN excluded.first_name ELSE activity.first_name END,
            last_name=CASE WHEN excluded.last_name!='' THEN excluded.last_name ELSE activity.last_name END,
            username=CASE WHEN excluded.username!='' THEN excluded.username ELSE activity.username END""",
            (cid, now, now, 1, action, first, last, username))
        row = c.execute("""SELECT first_seen,last_seen,count,last_action,first_name,last_name,username
                           FROM activity WHERE chat_id=?""", (cid,)).fetchone()
    if row:
        try:
            first_dt = datetime.datetime.fromisoformat(row[0]).strftime("%Y/%m/%d %H:%M")
        except Exception:
            first_dt = row[0]
        msg = (
            f"👀 تعامل جدید با ربات\n👤 آیدی عددی: {cid}\n• نام: {row[4] or 'نامشخص'}\n"
            f"• نام خانوادگی: {row[5] or 'نامشخص'}\n• یوزرنیم: @{row[6] or 'ندارد'}\n"
            f"📌 نوع تعامل: {action}\n📅 اولین تعامل: {first_dt}\n🔢 تعداد تعامل‌ها: {row[2]}"
        )
        send_message(OWNER_CHAT_ID, msg)

def known_users():
    with db() as c:
        return c.execute(
            "SELECT chat_id,first_name,last_name,username FROM bot_users ORDER BY first_name COLLATE NOCASE"
        ).fetchall()

def broadcast_keyboard(owner):
    selected = BROADCAST_SELECTIONS.setdefault(owner, {PARTNER_CHAT_ID})
    rows = []
    for uid, first, last, uname in known_users():
        label = "❤️ پارتنر (پیش‌فرض)" if uid == PARTNER_CHAT_ID else (
            (first + " " + last).strip() or ("@" + uname if uname else "کاربر " + uid)
        )
        mark = "☑️ " if uid in selected else "⬜️ "
        rows.append([{"text": mark + label[:35], "callback_data": "upd_toggle_" + uid}])
    rows += [
        [{"text": "📨 ارسال پیام به انتخاب‌شده‌ها", "callback_data": "upd_send"}],
        [{"text": "❌ لغو", "callback_data": "upd_cancel"}],
    ]
    return {"inline_keyboard": rows}

def show_broadcast_picker(cid):
    BROADCAST_SELECTIONS[cid] = {PARTNER_CHAT_ID}
    users = known_users()
    if not users:
        send_message(cid, "هنوز کاربری ثبت نشده است.")
        return
    send_message(cid, f"📢 انتخاب گیرندگان پیام بروزرسانی\n👥 تعداد کاربران: {len(users)}\nفرد یا افراد را انتخاب کن:",
                 broadcast_keyboard(cid))

def send_broadcast(cid):
    selected = BROADCAST_SELECTIONS.get(cid, set())
    if not selected:
        send_message(cid, "ابتدا حداقل یک کاربر را انتخاب کن.")
        return
    ok = bad = 0
    for uid in list(selected):
        if send_message(uid, BROADCAST_TEXT, protect_content=False):
            ok += 1
        else:
            bad += 1
    BROADCAST_SELECTIONS.pop(cid, None)
    send_message(cid, f"📊 نتیجه ارسال\n✅ موفق: {ok}\n❌ ناموفق: {bad}")

def save_note(kind, cid, author, body):
    encrypted = JOURNAL_CIPHER.encrypt(body.strip().encode("utf-8"))
    with db() as c:
        cur = c.execute(
            "INSERT INTO relationship_notes(kind,author_id,author_name,encrypted_body,created_at) VALUES(?,?,?,?,?)",
            (kind, cid, author, encrypted, iran_now().isoformat())
        )
        number = c.execute("SELECT COUNT(*) FROM relationship_notes WHERE kind=?", (kind,)).fetchone()[0]
    return cur.lastrowid, number

def journal_panel(cid, kind):
    title = "💌 صندوق معذرت‌نامه‌ها" if kind == "apology" else "💔 صندوق ناراحتی‌ها"
    desc = (
        "اینجا معذرت‌خواهی‌هامون رو بعد از دعوا ثبت می‌کنیم تا برای جبران و تکرار نکردن اشتباه‌ها یادمون بمونه. ❤️"
        if kind == "apology" else
        "اینجا ناراحتی‌هامون رو ثبت می‌کنیم تا بهتر بفهمیم چه چیزی دل همدیگه رو شکسته. ❤️"
    )
    kb = {"inline_keyboard": [
        [{"text": "➕ ثبت مورد جدید", "callback_data": "journal_add_" + kind}],
        [{"text": "📚 دیدن موارد ثبت‌شده", "callback_data": "journal_list_" + kind}],
        [{"text": "🔙 بستن صندوق", "callback_data": "journal_close"}],
    ]}
    send_message(cid, title + "\n\n" + desc, kb)

def start_journal(cid, kind):
    if cid not in AUTHORIZED_USERS:
        send_message(cid, "⛔ این صندوق فقط بین شما دو نفر مشترک است.")
        return
    user_access.setdefault(cid, {})["waiting_journal_password"] = kind
    send_message(cid, f"🔐 برای ورود به صندوق {JOURNAL_TITLES[kind]} رمز مخصوص رو وارد کن:",
                 password_keyboard())

def show_notes(cid, kind):
    with db() as c:
        rows = c.execute(
            "SELECT id,author_name,created_at FROM relationship_notes WHERE kind=? ORDER BY id DESC LIMIT 30",
            (kind,)
        ).fetchall()
    if not rows:
        send_message(cid, "📭 هنوز موردی ثبت نشده است.")
        return
    kb = {"inline_keyboard": []}
    for note_id, author, created in rows:
        try:
            dt = datetime.datetime.fromisoformat(created).strftime("%m/%d %H:%M")
        except Exception:
            dt = ""
        kb["inline_keyboard"].append([{
            "text": f"📄 {JOURNAL_TITLES[kind]} | {dt} | {author}"[:60],
            "callback_data": f"jview_{kind}_{note_id}"
        }])
    kb["inline_keyboard"].append([{"text": "➕ ثبت مورد جدید", "callback_data": "journal_add_" + kind}])
    send_message(cid, "📚 موارد ثبت‌شده؛ برای خواندن انتخاب کن:", kb)

def show_note(cid, kind, note_id):
    with db() as c:
        row = c.execute(
            "SELECT author_name,encrypted_body,created_at FROM relationship_notes WHERE id=? AND kind=?",
            (int(note_id), kind)
        ).fetchone()
    if not row:
        send_message(cid, "این یادداشت پیدا نشد.")
        return
    try:
        body = JOURNAL_CIPHER.decrypt(bytes(row[1])).decode("utf-8")
    except (InvalidToken, ValueError):
        body = "🔒 بازکردن یادداشت ممکن نیست؛ کلید رمزگذاری تغییر کرده است."
    send_message(cid, f"💌 {JOURNAL_TITLES[kind]}\n👤 ثبت‌کننده: {row[0]}\n📅 {row[2]}\n\n{body}")

def extract_file(message):
    caption = message.get("caption", "")
    if message.get("photo"):
        return {"type": "photo", "file_id": message["photo"][-1]["file_id"], "caption": caption}
    if message.get("video"):
        return {"type": "video", "file_id": message["video"]["file_id"], "caption": caption}
    if message.get("audio"):
        audio = message["audio"]
        return {"type": "audio", "file_id": audio["file_id"], "caption": caption,
                "title": audio.get("title") or "🎵", "performer": audio.get("performer") or "❤️"}
    if message.get("voice"):
        return {"type": "voice", "file_id": message["voice"]["file_id"], "caption": caption}
    if message.get("document"):
        doc = message["document"]
        mime = doc.get("mime_type", "").lower()
        name = doc.get("file_name", "").lower()
        if mime.startswith("image/") or name.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            kind = "photo"
        elif mime.startswith("video/") or name.endswith((".mp4", ".mov", ".mkv", ".avi", ".webm")):
            kind = "video"
        elif mime.startswith("audio/") or name.endswith((".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac")):
            kind = "audio"
        else:
            kind = "document"
        return {"type": kind, "file_id": doc["file_id"], "caption": caption,
                "title": name or "🎵", "performer": "❤️"}
    return None

def relay_file(target, filedata, protect):
    file_id = filedata.get("file_id")
    kind = filedata.get("type")
    caption = filedata.get("caption", "")
    if not file_id:
        return False
    ref = "file_id:" + file_id
    if kind == "photo":
        return send_photo(target, ref, caption, protect)
    if kind == "video":
        return send_video(target, ref, caption, protect)
    if kind == "audio":
        return send_audio(target, ref, caption, filedata.get("title", "🎵"),
                          filedata.get("performer", "❤️"), protect)
    if kind == "voice":
        return send_voice(target, ref, caption, protect)
    if kind == "document":
        return send_document(target, ref, caption, protect)
    return False

def meeting_seconds():
    start = datetime.datetime(2026, 3, 15, tzinfo=IRAN_TZ)
    return max(0, int((iran_now() - start).total_seconds()))

def hours_until_birthday():
    now = iran_now()
    target = datetime.datetime(now.year, BIRTH_MONTH, BIRTH_DAY, 0, 0, tzinfo=IRAN_TZ)
    if now >= target:
        target = datetime.datetime(now.year + 1, BIRTH_MONTH, BIRTH_DAY, 0, 0, tzinfo=IRAN_TZ)
    return int((target - now).total_seconds() // 3600)

def handle_message(cid, text, filedata=None):
    text = (text or "").strip()
    user = user_access.setdefault(cid, {"photos": False, "mode": None})

    # Owner-only photo upload flow: upload first, choose gallery, then caption.
    if user.get("waiting_gallery_upload"):
        if cid != OWNER_CHAT_ID:
            user["waiting_gallery_upload"] = False
            send_message(cid, "⛔ فقط صاحب ربات می‌تواند به گالری عکس اضافه کند.")
            return
        if text in ("لغو", "❌ لغو", "🔙 بازگشت به منو"):
            user["waiting_gallery_upload"] = False
            send_message(cid, "افزودن عکس لغو شد.", main_keyboard(cid))
            return
        if not filedata or filedata.get("type") != "photo":
            send_message(cid, "📸 لطفاً عکس را به‌صورت Photo بفرست؛ برای لغو بنویس «لغو».")
            return
        user["waiting_gallery_upload"] = False
        user["pending_gallery_photo"] = filedata["file_id"]
        kb = {"inline_keyboard": [
            [{"text": "🦌 آهوی من", "callback_data": "gallery_dest_deer"}],
            [{"text": "📸 عکس‌ها", "callback_data": "gallery_dest_photos"}],
            [{"text": "❌ لغو", "callback_data": "gallery_cancel"}],
        ]}
        send_message(cid, "❤️ عکس دریافت شد. در کدام بخش ذخیره‌اش کنم؟", kb)
        return

    if user.get("waiting_gallery_caption"):
        if cid != OWNER_CHAT_ID:
            user.pop("waiting_gallery_caption", None)
            user.pop("pending_gallery_photo", None)
            send_message(cid, "⛔ این امکان فقط برای صاحب ربات است.")
            return
        if text in ("لغو", "❌ لغو", "🔙 بازگشت به منو"):
            user.pop("waiting_gallery_caption", None)
            user.pop("pending_gallery_photo", None)
            send_message(cid, "ذخیره عکس لغو شد.", main_keyboard(cid))
            return
        if not text:
            send_message(cid, "✍️ یک کپشن برای عکس بنویس؛ یا «لغو» را بفرست.")
            return
        pending_id = user.pop("pending_gallery_photo", None)
        section = user.pop("pending_gallery_section", None)
        if not pending_id or section not in ("deer", "photos"):
            user.pop("waiting_gallery_caption", None)
            send_message(cid, "❌ اطلاعات عکس ناقص بود. دوباره از منو شروع کن.", main_keyboard(cid))
            return
        with db() as c:
            cur = c.execute(
                "INSERT INTO gallery_photos(section,file_id,caption,created_at) VALUES(?,?,?,?)",
                (section, pending_id, text[:900], iran_now().isoformat())
            )
            photo_number = cur.lastrowid
        user["waiting_gallery_caption"] = False
        section_title = "آهوی من" if section == "deer" else "عکس‌ها"
        send_message(cid, f"✅ عکس با موفقیت به بخش «{section_title}» اضافه شد. ❤️\nشماره عکس: {photo_number}", main_keyboard(cid))
        return

    if not is_approved(cid):
        if text == "/start":
            remember_user(cid, register=True)
            PENDING_USERS[cid] = {}
            kb = {"inline_keyboard": [[
                {"text": "✅ تایید", "callback_data": "approve_" + cid},
                {"text": "❌ رد", "callback_data": "reject_" + cid},
            ]]}
            send_message(OWNER_CHAT_ID, f"🚨 درخواست ورود جدید\n🆔 آیدی: {cid}\nپس از تایید، کاربر می‌تواند وارد ربات شود.", kb)
            send_message(cid, "⏳ درخواست ورود شما برای صاحب ربات ارسال شد.")
        else:
            send_message(cid, "🔒 ابتدا باید توسط صاحب ربات تایید شوید.")
        return

    if not BOT_ACTIVE and cid != OWNER_CHAT_ID:
        send_message(cid, "🔒 ربات غیرفعال شده است.")
        return

    if user.get("waiting_journal_password"):
        kind = user["waiting_journal_password"]
        if text == PASSWORD:
            user["waiting_journal_password"] = None
            user["journal_unlocked"] = kind
            send_message(cid, "✅ رمز صحیح است؛ صندوق مشترک باز شد. ❤️")
            journal_panel(cid, kind)
        else:
            send_message(cid, "❌ رمز اشتباهه؛ دوباره وارد کن.", password_keyboard())
        return

    if user.get("waiting_journal_note"):
        kind = user.pop("waiting_journal_note")
        if text in ("لغو", "❌ لغو", "🔙 بازگشت به منو"):
            send_message(cid, "ثبت یادداشت لغو شد.", main_keyboard(cid))
            return
        if not text:
            user["waiting_journal_note"] = kind
            send_message(cid, "متن یادداشت خالیه؛ دوباره بنویس.")
            return
        if len(text) > 3500:
            user["waiting_journal_note"] = kind
            send_message(cid, "متن خیلی طولانیه؛ کمتر از ۳۵۰۰ نویسه بنویس.")
            return
        author = "مالک" if cid == OWNER_CHAT_ID else "پارتنر"
        _, number = save_note(kind, cid, author, text)
        other = PARTNER_CHAT_ID if cid == OWNER_CHAT_ID else OWNER_CHAT_ID
        send_message(cid, f"✅ {JOURNAL_TITLES[kind]} شماره {number} ثبت شد. ❤️")
        send_message(other, f"🔔 مورد جدیدی در صندوق {JOURNAL_TITLES[kind]} ثبت شد. ❤️")
        journal_panel(cid, kind)
        return

    if text == "💌 معذرت‌نامه":
        start_journal(cid, "apology")
        return
    if text == "💔 ناراحتی‌ها":
        start_journal(cid, "hurt")
        return

    if text in ("/start", "🔙 بازگشت به منو"):
        user_access[cid] = {"photos": False, "mode": None}
        send_message(cid, "🌻❤️ به دنیای ahu goozlum خوش اومدی ❤️🌻\n\n📸 عکس‌های خصوصی\n📅 روز آشنایی\n⏳ شمارش معکوس تولد\n💬 چت دوطرفه",
                     main_keyboard(cid))
        return

    if text == "➕ افزودن عکس به گالری":
        if cid != OWNER_CHAT_ID:
            send_message(cid, "⛔ فقط صاحب ربات می‌تواند عکس اضافه کند.", main_keyboard(cid))
            return
        user["waiting_gallery_upload"] = True
        user.pop("pending_gallery_photo", None)
        user.pop("pending_gallery_section", None)
        send_message(cid, "📸 عکس موردنظرت رو بفرست. بعدش می‌پرسم در کدام بخش ذخیره شود.\nبرای لغو بنویس «لغو».")
        return

    if text == "📢 ارسال پیام بروزرسانی" and cid == OWNER_CHAT_ID:
        show_broadcast_picker(cid)
        return

    if text == "🦌 آهوی من":
        send_message(cid, "🦌 گالری آهوی من ❤️")
        for url, caption in DEER_GALLERY:
            send_photo(cid, url, caption, False)
        with db() as c:
            added = c.execute(
                "SELECT file_id,caption FROM gallery_photos WHERE section='deer' ORDER BY id"
            ).fetchall()
        for file_id, caption in added:
            send_photo(cid, "file_id:" + file_id, caption or "🦌 آهوی من ❤️", False)
        return

    if text == "💬 چت دوطرفه":
        if cid not in AUTHORIZED_USERS:
            send_message(cid, "❌ این بخش فقط برای مالک و پارتنر است.", main_keyboard(cid))
            return
        user["mode"] = "partner_chat"
        user["waiting_for_chat_message"] = False
        user["waiting_for_file"] = False
        send_message(cid, "💬 چت دوطرفه باز شد ❤️\nپیام، عکس، فیلم، موزیک، فایل یا ویس بفرست.",
                     chat_keyboard())
        return

    if text in ("📤 ارسال پیام", "📤 ارسال عکس", "📤 ارسال فیلم", "📤 ارسال موزیک"):
        if user.get("mode") != "partner_chat":
            send_message(cid, "ابتدا وارد چت دوطرفه شو.", main_keyboard(cid))
            return
        user["waiting_for_chat_message"] = (text == "📤 ارسال پیام")
        user["waiting_for_file"] = {
            "📤 ارسال عکس": "photo",
            "📤 ارسال فیلم": "video",
            "📤 ارسال موزیک": "audio",
        }.get(text, False)
        prompts = {
            "📤 ارسال پیام": "💬 پیامت رو بنویس:",
            "📤 ارسال عکس": "📸 عکس رو همینجا بفرست:",
            "📤 ارسال فیلم": "🎥 فیلم رو همینجا بفرست:",
            "📤 ارسال موزیک": "🎵 موزیک یا MP3 رو همینجا بفرست:",
        }
        send_message(cid, prompts[text], chat_keyboard())
        return

    if filedata:
        if cid not in AUTHORIZED_USERS:
            send_message(cid, "❌ اجازه استفاده از چت دوطرفه را نداری.")
            return
        if user.get("mode") != "partner_chat" or not user.get("waiting_for_file"):
            send_message(cid, "برای ارسال فایل، ابتدا وارد چت دوطرفه شو و نوع فایل را انتخاب کن.",
                         chat_keyboard())
            return
        target = PARTNER_CHAT_ID if cid == OWNER_CHAT_ID else OWNER_CHAT_ID
        ok = relay_file(target, filedata, cid == OWNER_CHAT_ID)
        user["waiting_for_file"] = False
        send_message(cid, "✅ فایل با موفقیت ارسال شد ❤️" if ok else
                     "❌ ارسال فایل ناموفق بود؛ لاگ Render را بررسی کن.", chat_keyboard())
        return

    if user.get("waiting_for_chat_message"):
        if cid not in AUTHORIZED_USERS:
            send_message(cid, "❌ اجازه ارسال پیام نداری.")
            return
        target = PARTNER_CHAT_ID if cid == OWNER_CHAT_ID else OWNER_CHAT_ID
        sender = "عشقت" if cid == OWNER_CHAT_ID else "پارتنرت"
        ok = send_message(target, f"💬 پیام از {sender}:\n\n{text}") if text else False
        user["waiting_for_chat_message"] = False
        send_message(cid, "✅ پیام ارسال شد! ❤️" if ok else "❌ ارسال پیام ناموفق بود.")
        return

    if text == "📊 وضعیت پارتنر" and cid == OWNER_CHAT_ID:
        with db() as c:
            data = c.execute(
                "SELECT first_seen,last_seen,count,last_action,first_name FROM activity WHERE chat_id=?",
                (PARTNER_CHAT_ID,)
            ).fetchone()
        if not data:
            send_message(cid, "❌ هنوز تعاملی ثبت نشده است.", main_keyboard(cid))
            return
        try:
            first_seen = datetime.datetime.fromisoformat(data[0]).strftime("%Y/%m/%d %H:%M:%S")
            last_seen = datetime.datetime.fromisoformat(data[1]).strftime("%Y/%m/%d %H:%M:%S")
            age = (iran_now() - datetime.datetime.fromisoformat(data[1])).total_seconds()
        except Exception:
            first_seen, last_seen, age = data[0], data[1], 999999
        status = "🟢 اخیراً فعال بوده" if age < 300 else "🔴 بیش از ۵ دقیقه تعامل نداشته"
        send_message(cid, f"📊 وضعیت پارتنر\n👤 نام: {data[4] or 'نامشخص'}\n📅 اولین تعامل: {first_seen}"
                     f"\n📅 آخرین تعامل: {last_seen}\n🔢 تعداد تعامل‌ها: {data[2]}\n"
                     f"📌 آخرین اقدام: {data[3]}\n❤️ {status}", main_keyboard(cid))
        return

    if user.get("waiting_for_password"):
        if text == PASSWORD:
            user["photos"] = True
            user["waiting_for_password"] = False
            send_message(cid, "✅ رمز درست بود! گالری باز شد ❤️", photo_keyboard())
        else:
            send_message(cid, "❌ رمز اشتباهه! دوباره امتحان کن ❤️", password_keyboard())
        return

    if text == "📸 عکس‌ها":
        if user.get("photos"):
            send_message(cid, "📸 کدوم عکس رو می‌خوای ببینی؟ ❤️", photo_keyboard())
        else:
            user["waiting_for_password"] = True
            send_message(cid, "🔐 برای ورود به گالری رمز مخصوص رو وارد کن ❤️", password_keyboard())
        return

    if text.startswith("📸 عکس اضافه "):
        if not user.get("photos"):
            user["waiting_for_password"] = True
            send_message(cid, "🔐 این قسمت خصوصی است. رمز مخصوص رو وارد کن ❤️", password_keyboard())
            return
        try:
            photo_id = int(text.rsplit(" ", 1)[1])
        except (ValueError, IndexError):
            send_message(cid, "❌ شماره عکس معتبر نیست.", photo_keyboard())
            return
        with db() as c:
            row = c.execute(
                "SELECT file_id,caption FROM gallery_photos WHERE id=? AND section='photos'",
                (photo_id,)
            ).fetchone()
        if row:
            send_photo(cid, "file_id:" + row[0], row[1] or "❤️", False)
        else:
            send_message(cid, "❌ این عکس پیدا نشد.", photo_keyboard())
        return

    if text in PHOTOS:
        if not user.get("photos"):
            user["waiting_for_password"] = True
            send_message(cid, "🔐 این قسمت خصوصی است. رمز مخصوص رو وارد کن ❤️", password_keyboard())
        else:
            item = PHOTOS[text]
            if not send_photo(cid, item["path"], item["caption"]):
                send_message(cid, "❌ ارسال عکس ناموفق بود؛ خطا در لاگ ثبت شده است.")
        return

    if text == "📅 روز آشنایی":
        seconds = meeting_seconds()
        days = seconds // 86400
        send_message(cid, f"💞 روز آشنایی ما ❤️\n📅 ۲۴ اسفند ۱۴۰۴\n\n🌻 {days} روز از قشنگ‌ترین فصل زندگی من گذشته."
                     f"\n⏱️ {seconds:,} ثانیه...\n\n{random.choice(SECOND_QUOTES)}")
        return

    if text == "⏳ ساعت تا تولدت":
        send_message(cid, f"🎂 شمارش معکوس برای تولد ahu goozlum\n\n⏳ فقط {hours_until_birthday():,} ساعت مونده ❤️")
        return

    send_message(cid, "❌ این دستور رو نمی‌شناسم.\nاز دکمه‌های پایین استفاده کن ❤️", main_keyboard(cid))

def answer_callback(callback_id, text=None):
    data = {"callback_query_id": callback_id}
    if text:
        data["text"] = text
    api_call("answerCallbackQuery", data=data)

def process_callback(cbq):
    callback_id = cbq.get("id", "")
    sender = cbq.get("from", {})
    cid = str(sender.get("id", ""))
    data = cbq.get("data", "")

    if cid not in AUTHORIZED_USERS:
        answer_callback(callback_id, "دسترسی ندارید")
        return

    if data == "gallery_cancel":
        user = user_access.setdefault(cid, {})
        user.pop("pending_gallery_photo", None)
        user.pop("pending_gallery_section", None)
        user.pop("waiting_gallery_caption", None)
        send_message(cid, "❌ افزودن عکس لغو شد.", main_keyboard(cid))

    elif data in ("gallery_dest_deer", "gallery_dest_photos"):
        if cid != OWNER_CHAT_ID:
            answer_callback(callback_id, "فقط صاحب ربات دسترسی دارد")
            return
        user = user_access.setdefault(cid, {})
        if not user.get("pending_gallery_photo"):
            send_message(cid, "❌ عکس در انتظار ذخیره پیدا نشد. دوباره شروع کن.", main_keyboard(cid))
        else:
            section = "deer" if data.endswith("_deer") else "photos"
            user["pending_gallery_section"] = section
            user["waiting_gallery_caption"] = True
            title = "آهوی من" if section == "deer" else "عکس‌ها"
            send_message(cid, f"✍️ عکس برای بخش «{title}» انتخاب شد. حالا کپشن یا متن زیر عکس رو بفرست:")

    elif data.startswith("jview_"):
        parts = data.split("_")
        if len(parts) == 3 and parts[1] in JOURNAL_TITLES and user_access.get(cid, {}).get("journal_unlocked") == parts[1]:
            show_note(cid, parts[1], parts[2])
        else:
            send_message(cid, "🔐 ابتدا صندوق مربوطه را با رمز باز کن.")

    elif data.startswith("journal_add_"):
        kind = data[len("journal_add_"):]
        if kind in JOURNAL_TITLES and user_access.get(cid, {}).get("journal_unlocked") == kind:
            user_access.setdefault(cid, {})["waiting_journal_note"] = kind
            send_message(cid, f"✍️ متن {JOURNAL_TITLES[kind]} رو بنویس. برای لغو بنویس: لغو")
        else:
            send_message(cid, "🔐 ابتدا از منوی اصلی وارد صندوق شو و رمز را بزن.")

    elif data.startswith("journal_list_"):
        kind = data[len("journal_list_"):]
        if kind in JOURNAL_TITLES and user_access.get(cid, {}).get("journal_unlocked") == kind:
            show_notes(cid, kind)
        else:
            send_message(cid, "🔐 ابتدا صندوق را با رمز باز کن.")

    elif data == "journal_close":
        user_access.setdefault(cid, {})["journal_unlocked"] = None
        send_message(cid, "🔒 صندوق بسته شد.", main_keyboard(cid))

    elif cid == OWNER_CHAT_ID and data.startswith("upd_toggle_"):
        uid = data[len("upd_toggle_"):]
        with db() as c:
            exists = c.execute("SELECT 1 FROM bot_users WHERE chat_id=?", (uid,)).fetchone()
        if exists:
            selected = BROADCAST_SELECTIONS.setdefault(cid, {PARTNER_CHAT_ID})
            if uid in selected:
                selected.remove(uid)
            else:
                selected.add(uid)
            message = cbq.get("message", {})
            if message.get("message_id"):
                api_call("editMessageReplyMarkup", data={
                    "chat_id": cid,
                    "message_id": message["message_id"],
                    "reply_markup": json.dumps(broadcast_keyboard(cid), ensure_ascii=False),
                })

    elif cid == OWNER_CHAT_ID and data == "upd_send":
        send_broadcast(cid)

    elif cid == OWNER_CHAT_ID and data == "upd_cancel":
        BROADCAST_SELECTIONS.pop(cid, None)
        message = cbq.get("message", {})
        if message.get("message_id"):
            api_call("editMessageText", data={
                "chat_id": cid, "message_id": message["message_id"],
                "text": "❌ ارسال پیام بروزرسانی لغو شد.",
            })

    elif cid == OWNER_CHAT_ID and data.startswith("approve_"):
        uid = data.split("_", 1)[1]
        now = iran_now().isoformat()
        with db() as c:
            c.execute("""INSERT INTO bot_users
                (chat_id,first_name,first_seen,last_seen,approved)
                VALUES(?,?,?,?,1)
                ON CONFLICT(chat_id) DO UPDATE SET approved=1""",
                (uid, "کاربر", now, now))
        PENDING_USERS.pop(uid, None)
        send_message(uid, "✅ درخواست ورود شما تایید شد. برای شروع، /start را بفرستید.")
        send_message(cid, "✅ کاربر تایید شد و دسترسی او در دیتابیس ذخیره شد.")

    elif cid == OWNER_CHAT_ID and data.startswith("reject_"):
        uid = data.split("_", 1)[1]
        PENDING_USERS.pop(uid, None)
        send_message(uid, "❌ درخواست ورود رد شد.")
        send_message(cid, "❌ کاربر رد شد.")

    answer_callback(callback_id)

def birthday_timer():
    sent_date = None
    while True:
        try:
            now = iran_now()
            if (now.month, now.day, now.hour, now.minute) == (BIRTH_MONTH, BIRTH_DAY, 0, 0) and sent_date != now.date():
                send_message(OWNER_CHAT_ID, BIRTHDAY_MESSAGE)
                send_message(PARTNER_CHAT_ID, BIRTHDAY_MESSAGE)
                item = PHOTOS["📸 عکس ۱"]
                if os.path.isfile(item["path"]):
                    send_photo(OWNER_CHAT_ID, item["path"], item["caption"])
                    send_photo(PARTNER_CHAT_ID, item["path"], item["caption"])
                sent_date = now.date()
        except Exception:
            log.exception("birthday_timer failed")
        time.sleep(20)

@app.route("/", methods=["GET", "POST"])
def webhook():
    if request.method == "GET":
        return "Ahu bot is running", 200
    if WEBHOOK_SECRET and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        return "Forbidden", 403
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return "OK", 200

        update_id = data.get("update_id")
        if update_id is not None:
            with db() as c:
                try:
                    c.execute(
                        "INSERT INTO processed_updates(update_id,processed_at) VALUES(?,?)",
                        (int(update_id), iran_now().isoformat())
                    )
                except sqlite3.IntegrityError:
                    log.info("Duplicate update ignored: %s", update_id)
                    return "OK", 200
                c.execute("""DELETE FROM processed_updates
                    WHERE update_id NOT IN (
                        SELECT update_id FROM processed_updates ORDER BY update_id DESC LIMIT 5000
                    )""")

        if "message" in data:
            message = data["message"]
            chat = message.get("chat", {})
            cid = str(chat.get("id", ""))
            if not cid:
                return "OK", 200
            text = message.get("text", "")
            filedata = extract_file(message)
            remember_user(
                cid, chat.get("first_name", ""), chat.get("last_name", ""),
                chat.get("username", ""), register=(text == "/start" or text.startswith("/start "))
            )
            action = (
                "🚀 کاربر /start زد" if text == "/start" else
                ("🖱️ پیام/دکمه: " + text[:120] if text else
                 ("📎 فایل: " + filedata["type"] if filedata else "💬 Update بدون متن"))
            )
            try:
                handle_message(cid, text, filedata)
            except Exception:
                log.exception("handle_message crashed for %s", cid)
            if cid != OWNER_CHAT_ID:
                try:
                    register_activity(cid, action, chat)
                except Exception:
                    log.exception("activity report failed")

        elif "callback_query" in data:
            try:
                process_callback(data["callback_query"])
            except Exception:
                log.exception("callback processing failed")

        elif "edited_message" in data:
            message = data["edited_message"]
            chat = message.get("chat", {})
            cid = str(chat.get("id", ""))
            if cid and cid != OWNER_CHAT_ID:
                register_activity(cid, "✏️ پیام ویرایش شد", chat)
        else:
            log.info("Unhandled update type: %s", list(data.keys()))

    except Exception:
        log.exception("WEBHOOK TOP-LEVEL ERROR")
    return "OK", 200

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "service": "ahu-bot",
        "token_configured": bool(TOKEN),
        "chat": "enabled",
        "audio": "enabled",
        "mp3": "enabled",
        "protected_media": "enabled",
        "documents": "enabled",
        "voice": "enabled",
        "database": os.path.exists(DB_PATH),
    })

_timer_started = False
_timer_lock = threading.Lock()

def start_timer_once():
    global _timer_started
    with _timer_lock:
        if not _timer_started:
            threading.Thread(target=birthday_timer, daemon=True, name="birthday-timer").start()
            _timer_started = True

start_timer_once()

if __name__ == "__main__":
    log.info("Starting Ahu Goozlum bot; owner=%s partner=%s", OWNER_CHAT_ID, PARTNER_CHAT_ID)
    log.info("BOT_TOKEN configured: %s", bool(TOKEN))
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)

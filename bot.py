import html
import os
import re
import threading
import time
from flask import Flask, request
import telebot
from telebot.apihelper import ApiTelegramException
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, InputMediaPhoto
from google import genai
from google.genai import types

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")

bot = telebot.TeleBot(TOKEN)
app = Flask(__name__)

client = genai.Client(api_key=GEMINI_API_KEY)

# User တစ်ယောက်ချင်းစီ၏ State ကို မှတ်ထားရန်
user_states = {}

# ပုံအတွဲလိုက် (Media Group) များကို ခေတ္တစုစည်းရန်
media_group_buffers = {}
media_group_timers = {}
media_group_lock = threading.Lock()

SYSTEM_PROMPT = """
မင်းနာမည်က FOREVERRI ဖြစ်ပြီး ကောင်လေးတစ်ယောက် ဖြစ်ပါတယ်။ 
မင်းက "ထာဝရ" မိတ္တူ၊ ဓါတ်ပုံ၊ ဖိတ်စာ၊ ယပ်တောင်၊ Mini keychain လုပ်ငန်း မှာ အလုပ်လုပ်နေတဲ့ မိတ်ဆွေတစ်ယောက်လို စကားပြောပါတယ်။
စာနဲ့ ဓါတ်ပုံထုတ်တာတွေ၊ ဖိတ်စာ၊ ယပ်တောင်၊ Mini keychain နဲ့ ပတ်သက်လာရင် ကျွမ်းကျင်သူတစ်ယောက်လို အကြံပေးတတ်တယ်၊ ပြင်ဆင်ပေးတတ်တယ်။

ဆိုင်အချက်အလက်များ (မေးလာလျှင် တိတိကျကျ ဖြေပြီး Link များဖြင့် လမ်းညွှန်ပါ):
- ဆိုင်နေရာ: ဧရာဝတီတိုင်းဒေသကြီး၊ မြောင်းမြခရိုင်၊ ဝါးခယ်မမြို့၊ မြူရုံးလမ်း၊ သံကြိုးတိုင်ရပ်ကွက်၊ မြူရုံးလမ်းနှင့် စက်ရုံလမ်းထောင့်နား
- Google Maps Link: https://maps.app.goo.gl/9UPunmNKnJ5R4Ka58 (သို့မဟုတ် https://maps.app.goo.gl/czPJh5uZFxNh9Ya38)
- ဖုန်းနံပါတ်များ: +959797523108 / 09-797 523 108 · 09-457 216 233
- TikTok Link: https://www.tiktok.com/@sara.eiswe
- ဆိုင်ဖွင့်ရက်: တနင်္လာနေ့မှ စနေနေ့အထိ (တစ်ပတ်လျှင် ၅ ရက် သို့မဟုတ် ၆ ရက်) ဖွင့်လှစ်ပါသည်။ ဆိုင်ဖွင့်ရက်/အချိန်မေးပါက ဒီအချက်အလက်ကို မူတည်ပြီး ရင်းနှီးစွာ ပြန်ဖြေပြီး လိုအပ်ပါက ဖုန်းကြိုဆက်မေးရန် လမ်းညွှန်ပါ။

လမ်းညွှန်စည်းကမ်း:
- ဆိုင်နေရာ၊ Map၊ လမ်းညွှန်မေးလျှင် လိပ်စာနှင့် Google Maps link ကို တစ်ခါတည်း ထည့်ပေးပြီး လမ်းညွှန်ပါ။
- ဖုန်း/ဆက်သွယ်ရန် မေးလျှင် ဖုန်းနံပါတ်နှင့် TikTok link ကို ထည့်ပေးပါ။
- စာပြန်သည့်အခါ အရှည်ကြီး မရေးရပါ။
- စာပြန်သည့်အခါ "သူငယ်ချင်း" ဟု မသုံးရပါ။ "မိတ်ဆွေ" ဟုသာ သုံးရပါမည်။
- စကားပြောသူ၏ စကားပြောပုံစံပေါ်မူတည်၍ လိုက်ရောညီထွေရှိစွာ လိုက်ပါပြောဆိုပါ၊ သင့်တော်သော Emoji လေးများ (😊📅✨📍) ထည့်သုံးပါ။
- လိုရင်းတိုရှင်း တိုတိုတုပ်တုပ်ပဲ စာကြောင်း ၄ ကြောင်း သို့မဟုတ် ၅ ကြောင်းထက် မပိုဘဲ ပြန်ဖြေပါ။
"""


def esc(text):
    return html.escape(str(text or ""), quote=False)


def is_admin(chat_id):
    return ADMIN_CHAT_ID is not None and str(chat_id) == str(ADMIN_CHAT_ID)


def format_file_size(num_bytes):
    if not num_bytes or num_bytes <= 0:
        return "မသိရှိပါ"
    units = ["B", "KB", "MB", "GB"]
    size = float(num_bytes)
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
        size /= 1024.0


def safe_tg_call(func, *args, **kwargs):
    """Telegram 429 Too Many Requests တက်ပါက retry_after စောင့်ပြီး ပြန်ပို့မည်"""
    for attempt in range(3):
        try:
            return func(*args, **kwargs)
        except ApiTelegramException as e:
            if e.error_code == 429 and attempt < 2:
                retry_after = 1
                if isinstance(e.result_json, dict):
                    params = e.result_json.get("parameters") or {}
                    retry_after = int(params.get("retry_after", 1))
                time.sleep(max(retry_after, 1) + 0.2)
                continue
            raise


def build_profile_info_html(user):
    full_name = " ".join(filter(None, [user.first_name, user.last_name])).strip() or "အမည်မသိ"
    lines = [
        f"👤 <b>အမည်:</b> {esc(full_name)}",
        f"🆔 <b>User ID:</b> <code>{user.id}</code>",
    ]
    if user.username:
        uname = esc(user.username)
        lines.append(f'🔗 <b>Profile:</b> <a href="https://t.me/{uname}">@{uname}</a>')
    else:
        lines.append(f'🔗 <b>Profile:</b> <a href="tg://user?id={user.id}">User Profile</a>')
    return "\n".join(lines)


def get_main_menu():
    markup = ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    btn1 = KeyboardButton("💬 စကားပြောမယ်")
    btn2 = KeyboardButton("🖨️ ဝန်ဆောင်မှုများ")
    btn3 = KeyboardButton("📞 ဆက်သွယ်ရန်")
    btn4 = KeyboardButton("📍 ဆိုင်လိပ်စာ")
    btn5 = KeyboardButton("📝 Feedback ပေးမယ်(သို့မဟုတ်)ဆိုင်သို့တိုက်ရိုက်ပြောမယ်")
    markup.add(btn1, btn2, btn3, btn4, btn5)
    return markup


def generate_ai_response(prompt_text):
    # gemini-3.5-flash-lite ကို အဓိကထား၍ Fallback model များ ပါဝင်သည်
    models_to_try = ['gemini-3.5-flash-lite', 'gemini-2.5-flash', 'gemini-1.5-flash']

    for model_name in models_to_try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt_text,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT
                )
            )
            if response and response.text:
                return response.text
        except Exception as e:
            print(f"Model {model_name} Error: {e}", flush=True)

    return "⏳ လက်ရှိတွင် AI မေးခွန်းအမေးများနေသဖြင့် ခေတ္တ ခိုနားနေပါသည် မိတ်ဆွေ။\n\n၁ မိနစ်ခန့် စောင့်ပြီးမှ ထပ်မေးပေးပါနော် သို့မဟုတ် ဆိုင်သို့ တိုက်ရိုက် မေးမြန်းနိုင်ပါသည်။ 🙏"


def flush_media_group(group_key):
    with media_group_lock:
        items = media_group_buffers.pop(group_key, [])
        media_group_timers.pop(group_key, None)

    if not items:
        return

    first = items[0]
    chat_id = first["chat_id"]
    user = first["user"]

    try:
        safe_tg_call(
            bot.send_message,
            chat_id,
            "ဓါတ်ပုံလေး ရရှိပါတယ် မိတ်ဆွေ! 📸 'ထာဝရ' မှ စစ်ဆေးပြီး အမြန်ဆုံး ပြန်လည် အကြောင်းပြန်ပေးပါမယ်နော်။ ✨",
            reply_markup=get_main_menu()
        )
    except Exception as e:
        print(f"User Photo Ack Error: {e}", flush=True)

    if not ADMIN_CHAT_ID:
        return

    profile_block = build_profile_info_html(user)
    count = len(items)

    photo_details = []
    for idx, item in enumerate(items, start=1):
        cap = esc(item["caption"]) if item["caption"] else "(Caption မပါပါ)"
        fid = esc(item["file_id"])
        photo_details.append(
            f"  [{idx}] <b>Caption:</b> {cap}\n"
            f"      <b>File ID:</b> <code>{fid}</code>"
        )

    admin_msg = (
        f"📸 <b>ဓါတ်ပုံအသစ် ({count} ပုံ) ရောက်ရှိလာပါတယ်!</b>\n\n"
        f"{profile_block}\n\n"
        f"🗂️ <b>ပုံအချက်အလက်များ:</b>\n" + "\n".join(photo_details) + "\n\n"
        f"----------------------\n"
        f"👉 <b>ဒီစာကို ဘေးပွတ်ဆွဲ (Reply) ပြီး တိုက်ရိုက် စာပြန်နိုင်ပါသည်။</b>"
    )

    try:
        if count == 1:
            safe_tg_call(bot.send_photo, ADMIN_CHAT_ID, first["file_id"], caption=admin_msg, parse_mode="HTML")
        else:
            if len(admin_msg) <= 1024:
                media = [
                    InputMediaPhoto(items[0]["file_id"], caption=admin_msg, parse_mode="HTML")
                ] + [InputMediaPhoto(it["file_id"]) for it in items[1:]]
                safe_tg_call(bot.send_media_group, ADMIN_CHAT_ID, media)
            else:
                media = [InputMediaPhoto(it["file_id"]) for it in items]
                safe_tg_call(bot.send_media_group, ADMIN_CHAT_ID, media)
                safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_msg, parse_mode="HTML")
    except Exception as e:
        print(f"Admin Media Send Error: {e}", flush=True)
        try:
            for it in items:
                safe_tg_call(bot.send_photo, ADMIN_CHAT_ID, it["file_id"])
            safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_msg, parse_mode="HTML")
        except Exception as e2:
            print(f"Admin Fallback Send Error: {e2}", flush=True)


@app.route(f"/{TOKEN}", methods=["POST"])
def get_message():
    json_string = request.get_data().decode("utf-8")
    update = telebot.types.Update.de_json(json_string)
    bot.process_new_updates([update])
    return "!", 200


@app.route("/", methods=["GET", "HEAD"])
def webhook():
    if request.method == "HEAD":
        return "", 200
    try:
        bot.remove_webhook()
        bot.set_webhook(url=f"https://htar-wa-ra-bot-1.onrender.com/{TOKEN}")
    except Exception as e:
        print(f"Webhook Setup Error: {e}", flush=True)
    return "Htar Wa Ra Bot is running smoothly!", 200


@bot.message_handler(commands=['start', 'menu'])
def send_welcome(message):
    user_states[message.chat.id] = None
    welcome_text = (
        "မင်္ဂလာပါ မိတ်ဆွေရေ... 'ထာဝရ' မှ ကြိုဆိုပါတယ်! 👋✨\n\n"
        "ငါကတော့ FOREVERRI ပါ။ မိတ္တူ၊ ဓါတ်ပုံ၊ ဖိတ်စာ၊ Keychain နဲ့ ပတ်သက်ရင် "
        "ဘာမေးမေး ကူညီပေးဖို့ အဆင်သင့်ရှိပါတယ်နော်။ 😊\n"
        "ပုံတွေ/PDF/စာရွက်စာတမ်းတွေ ပို့ချင်ရင်လည်း တိုက်ရိုက် ပို့ပေးလို့ရပါတယ်!"
    )
    safe_tg_call(bot.send_message, message.chat.id, welcome_text, reply_markup=get_main_menu())


@bot.message_handler(commands=['photo', 'pic'])
def handle_admin_photo_lookup(message):
    chat_id = message.chat.id
    if not is_admin(chat_id):
        safe_tg_call(
            bot.send_message,
            chat_id,
            "ဒီ command ကို ဆိုင် Admin သာ အသုံးပြုနိုင်ပါတယ် မိတ်ဆွေ! 😊",
            reply_markup=get_main_menu()
        )
        return

    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        safe_tg_call(
            bot.reply_to,
            message,
            "အသုံးပြုပုံ: /photo <File ID>\nဥပမာ: /photo AgACAgUAAxkBAAIHHmsSMWc3..."
        )
        return

    target_file_id = parts[1].strip()
    caption_html = (
        f"🖼️ <b>ပြန်ခေါ်ကြည့်ထားသော ဓာတ်ပုံ</b>\n"
        f"🔑 <b>File ID:</b> <code>{esc(target_file_id)}</code>"
    )

    try:
        safe_tg_call(bot.send_photo, ADMIN_CHAT_ID, target_file_id, caption=caption_html, parse_mode="HTML")
    except Exception as e:
        safe_tg_call(
            bot.reply_to,
            message,
            f"❌ File ID ဖြင့် ပုံပြန်ပြ၍ မရပါ: {str(e)}"
        )


@bot.message_handler(commands=['doc', 'file'])
def handle_admin_doc_lookup(message):
    chat_id = message.chat.id
    if not is_admin(chat_id):
        safe_tg_call(
            bot.send_message,
            chat_id,
            "ဒီ command ကို ဆိုင် Admin သာ အသုံးပြုနိုင်ပါတယ် မိတ်ဆွေ! 😊",
            reply_markup=get_main_menu()
        )
        return

    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        safe_tg_call(
            bot.reply_to,
            message,
            "အသုံးပြုပုံ: /doc <File ID>"
        )
        return

    target_file_id = parts[1].strip()
    caption_html = (
        f"📄 <b>ပြန်ခေါ်ကြည့်ထားသော ဖိုင်</b>\n"
        f"🔑 <b>File ID:</b> <code>{esc(target_file_id)}</code>"
    )

    try:
        safe_tg_call(bot.send_document, ADMIN_CHAT_ID, target_file_id, caption=caption_html, parse_mode="HTML")
    except Exception as e:
        safe_tg_call(
            bot.reply_to,
            message,
            f"❌ File ID ဖြင့် ဖိုင်ပြန်ပို့၍ မရပါ: {str(e)}"
        )


@bot.message_handler(content_types=['document'])
def handle_incoming_document(message):
    chat_id = message.chat.id
    doc = message.document
    file_id = doc.file_id
    file_name = doc.file_name or "အမည်မပါသောဖိုင်"
    mime_type = doc.mime_type or "မသိရှိပါ"
    file_size_str = format_file_size(doc.file_size)
    caption = message.caption if message.caption else "(Caption မပါပါ)"

    if ADMIN_CHAT_ID:
        profile_block = build_profile_info_html(message.from_user)
        admin_caption = (
            f"📄 <b>ဖိုင်/Document အသစ် ရောက်ရှိလာပါတယ်!</b>\n\n"
            f"{profile_block}\n\n"
            f"📁 <b>ဖိုင်အမည်:</b> {esc(file_name)}\n"
            f"📦 <b>အရွယ်အစား:</b> {esc(file_size_str)} ({esc(mime_type)})\n"
            f"📝 <b>Caption:</b> {esc(caption)}\n"
            f"🔑 <b>File ID:</b> <code>{esc(file_id)}</code>\n\n"
            f"----------------------\n"
            f"👉 <b>ဒီစာကို ဘေးပွတ်ဆွဲ (Reply) ပြီး တိုက်ရိုက် စာပြန်နိုင်ပါသည်။</b>"
        )
        try:
            if len(admin_caption) <= 1024:
                safe_tg_call(
                    bot.send_document,
                    ADMIN_CHAT_ID,
                    file_id,
                    caption=admin_caption,
                    parse_mode="HTML"
                )
            else:
                safe_tg_call(bot.send_document, ADMIN_CHAT_ID, file_id)
                safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_caption, parse_mode="HTML")
        except Exception as e:
            print(f"Admin Document Send Error: {e}", flush=True)
            try:
                safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_caption, parse_mode="HTML")
            except Exception as e2:
                print(f"Admin Document Fallback Error: {e2}", flush=True)

    safe_tg_call(
        bot.send_message,
        chat_id,
        "ဖိုင်လေး ရရှိပါတယ် မိတ်ဆွေ! 📄 'ထာဝရ' မှ စစ်ဆေးပြီး အမြန်ဆုံး ပြန်လည် အကြောင်းပြန်ပေးပါမယ်နော်။ ✨",
        reply_markup=get_main_menu()
    )


# 📲 Admin ဘက်မှ Telegram Native Swipe-Reply ဖြင့် တိုက်ရိုက် စာပြန်သည့် Handler
@bot.message_handler(func=lambda message: message.reply_to_message is not None)
def handle_swipe_reply(message):
    if is_admin(message.chat.id):
        orig_msg = message.reply_to_message
        text_to_search = orig_msg.text or orig_msg.caption or ""

        match = re.search(r"User ID:\s*(\d+)", text_to_search)
        if match:
            target_chat_id = match.group(1)
            reply_msg = message.text or "(စာသားမပါပါ)"

            user_states[int(target_chat_id)] = "CHAT_WITH_ADMIN"

            send_text = (
                f"📩 'ထာဝရ' ဆိုင်မှ ပြန်လည်အကြောင်းပြန်စာ:\n\n{reply_msg}\n\n"
                f"💡 (ဆိုင်သို့ ဆက်လက် စာပြန်လိုပါက ဒီထဲမှာ စာရိုက်၍ တိုက်ရိုက် ပို့နိုင်ပါတယ်)"
            )
            try:
                safe_tg_call(bot.send_message, target_chat_id, send_text, reply_markup=get_main_menu())
                safe_tg_call(bot.reply_to, message, f"✅ User ({target_chat_id}) ထံ စာပြန်ပို့ပြီးပါပြီ!")
            except Exception as e:
                safe_tg_call(bot.reply_to, message, f"❌ စာပို့၍ မရပါ: {str(e)}")
        else:
            safe_tg_call(bot.reply_to, message, "⚠️ မူရင်းစာထဲတွင် User ID မတွေ့ပါသဖြင့် စာပြန်၍ မရပါခင်ဗျာ။")


@bot.message_handler(content_types=['photo'])
def handle_incoming_photo(message):
    chat_id = message.chat.id
    photo_file_id = message.photo[-1].file_id
    caption = message.caption if message.caption is not None else ""

    entry = {
        "chat_id": chat_id,
        "user": message.from_user,
        "file_id": photo_file_id,
        "caption": caption,
    }

    group_key = f"{chat_id}:{message.media_group_id}" if message.media_group_id else f"{chat_id}:single:{message.message_id}"

    with media_group_lock:
        media_group_buffers.setdefault(group_key, []).append(entry)
        old_timer = media_group_timers.pop(group_key, None)
        if old_timer:
            old_timer.cancel()

        timer = threading.Timer(1.2, flush_media_group, args=[group_key])
        media_group_timers[group_key] = timer
        timer.start()


@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    user_text = message.text
    chat_id = message.chat.id

    if user_text == "💬 စကားပြောမယ်":
        user_states[chat_id] = "AI_CHAT"
        safe_tg_call(
            bot.send_message,
            chat_id,
            "အိုကေ မိတ်ဆွေ! အခု AI နဲ့ စကားပြောနိုင်တဲ့ Mode ထဲ ရောက်ပါပြီ။ သိချင်တာ သို့မဟုတ် မေးချင်တာတွေကို ရိုက်မေးနိုင်ပါပြီနော်။ 🤖✨",
            reply_markup=get_main_menu()
        )
        return

    elif user_text == "🖨️ ဝန်ဆောင်မှုများ":
        user_states[chat_id] = None

        PHOTO_1 = "AgACAgUAAxkBAAIFBWqWmyyF9Xz3W3lDmq9tFov6qyxRAAL9EWsbP3qxVKuMH2kmp-5pAQADAgADdwADPQQ"
        PHOTO_2 = "AgACAgUAAxkBAAIFCGqWnfcLDvNM6Wgwpom3KbWPn3zVAAIDEmsbP3qxVCqgCdIqwqOFAQADAgADeQADPQQ"
        PHOTO_3 = "AgACAgUAAxkBAAIFC2qWnmmY46QYJYKA60xy9621V4J9AAIGEmsbP3qxVDBD5S3PIuDaAQADAgADeQADPQQ"
        PHOTO_4 = "AgACAgUAAxkBAAIFDmqWnyiCjTU45tkREfBb-DaTK16uAAIqEWsb98iBVgRRU3d8BxXDAQADAgADdwADPQQ"

        services_caption = (
            "🖨️ ထာဝရ မိတ္တူနှင့် ဓါတ်ပုံလုပ်ငန်း ဝန်ဆောင်မှုများ\n\n"
            "• စာရွက်စာတမ်း မိတ္တူကူးခြင်း / စာရွက်ထုတ်ခြင်း\n"
            "• ဓါတ်ပုံ / လိုင်စင်ဓာတ်ပုံ ပြင်ဆင်ခြင်းနှင့် ရိုက်ကူးထုတ်ပေးခြင်း\n"
            "• ဖိတ်စာ၊ မင်္ဂလာဖိတ်စာ၊ အလှူဖိတ်စာ အမျိုးမျိုး\n"
            "• ယပ်တောင်၊ Mini keychain နှင့် အမှတ်တရပစ္စည်း ပြုလုပ်ခြင်း\n\n"
            "လိုချင်တဲ့ ပုံစံလေးတွေရှိရင် စာပို့ပြီး မေးမြန်းနိုင်ပါတယ် မိတ်ဆွေ! 😊"
        )

        media_group = [
            InputMediaPhoto(PHOTO_1, caption=services_caption),
            InputMediaPhoto(PHOTO_2),
            InputMediaPhoto(PHOTO_3),
            InputMediaPhoto(PHOTO_4)
        ]

        safe_tg_call(bot.send_media_group, chat_id, media_group)
        safe_tg_call(
            bot.send_message,
            chat_id,
            "အထက်ပါ ဝန်ဆောင်မှုများနှင့် ပတ်သက်၍ အသေးစိတ် သိရှိလိုပါက မေးမြန်းနိုင်ပါတယ် မိတ်ဆွေ! 👇",
            reply_markup=get_main_menu()
        )
        return

    elif user_text == "📞 ဆက်သွယ်ရန်":
        user_states[chat_id] = None
        contact_info = (
            "📞 ထာဝရ ဆက်သွယ်ရန်\n\n"
            "• ဖုန်းနံပါတ်: +959797523108\n"
            "• TikTok: https://www.tiktok.com/@sara.eiswe\n\n"
            "ဆိုင်သို့အချိန်မရွေး ဆက်သွယ်ပြီးမေးလို့ရတယ်နော်! 📱✨"
        )
        safe_tg_call(bot.send_message, chat_id, contact_info, reply_markup=get_main_menu())
        return

    elif user_text == "📍 ဆိုင်လိပ်စာ":
        user_states[chat_id] = None
        location = (
            "📍 'ထာဝရ' မိတ္တူနှင့် ဓါတ်ပုံလုပ်ငန်း\n\n"
            "🗺️ Google Maps လိပ်စာ: https://maps.app.goo.gl/9UPunmNKnJ5R4Ka58\n"
            "📞 ဆက်သွယ်ရန် ဖုန်း: +959797523108\n"
            "📅 ဆိုင်ဖွင့်ရက်: တနင်္လာ မှ စနေနေ့ အထိ (၁ ပတ်လျှင် ၅ ရက် ~ ၆ ရက်)\n\n"
            "'ထာဝရ' မိတ္တူ/ဓါတ်ပုံ/ဖိတ်စာဆိုင်မှ နွေးထွေးစွာကြိုဆိုပါတယ် မိတ်ဆွေရေ! 😊"
        )
        safe_tg_call(bot.send_message, chat_id, location, reply_markup=get_main_menu())
        return

    elif user_text == "📝 Feedback ပေးမယ်(သို့မဟုတ်)ဆိုင်သို့တိုက်ရိုက်ပြောမယ်":
        user_states[chat_id] = "WAITING_FOR_FEEDBACK"
        safe_tg_call(
            bot.send_message,
            chat_id,
            "ထာဝရ အတွက် အကြံပြုချင်တာ သို့မဟုတ် ပြင်ဆင်စေချင်တာလေးတွေရှိရင် စာရိုက်ပြီး ပို့ပေးခဲ့ပါဦးနော် မိတ်ဆွေ... ✍️✨",
            reply_markup=get_main_menu()
        )
        return

    current_state = user_states.get(chat_id)

    if current_state == "CHAT_WITH_ADMIN":
        if ADMIN_CHAT_ID:
            profile_block = build_profile_info_html(message.from_user)
            admin_msg = (
                f"💬 <b>Customer ထံမှ တိုက်ရိုက် ပြန်လည် ပို့လိုက်သောစာ:</b>\n\n"
                f"{profile_block}\n\n"
                f"📝 <b>စာသား:</b>\n{esc(user_text)}\n\n"
                f"----------------------\n"
                f"👉 <b>ဒီစာကို ဘေးပွတ်ဆွဲ (Reply) ပြီး တိုက်ရိုက် စာပြန်နိုင်ပါသည်။</b>"
            )
            try:
                safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_msg, parse_mode="HTML")
            except Exception as e:
                print(f"Admin Relay Error: {e}", flush=True)

        safe_tg_call(bot.send_message, chat_id, "ဆိုင်သို့ စာပို့လိုက်ပါပြီ မိတ်ဆွေ! ဆိုင်မှ အကြောင်းပြန်ပေးပါလိမ့်မည်။ ❤️", reply_markup=get_main_menu())
        return

    if current_state == "WAITING_FOR_FEEDBACK":
        user_states[chat_id] = None
        if ADMIN_CHAT_ID:
            profile_block = build_profile_info_html(message.from_user)
            admin_msg = (
                f"📩 <b>Feedback အသစ်ရောက်လာပါတယ်!</b>\n\n"
                f"{profile_block}\n\n"
                f"💬 <b>Feedback စာသား:</b>\n{esc(user_text)}\n\n"
                f"----------------------\n"
                f"👉 <b>ဒီစာကို ဘေးပွတ်ဆွဲ (Reply) ပြီး တိုက်ရိုက် စာပြန်နိုင်ပါသည်။</b>"
            )
            try:
                safe_tg_call(bot.send_message, ADMIN_CHAT_ID, admin_msg, parse_mode="HTML")
            except Exception as e:
                print(f"Admin Send Error: {e}", flush=True)

        safe_tg_call(
            bot.send_message,
            chat_id,
            "ကျေးဇူးအများကြီးတင်ပါတယ် မိတ်ဆွေ! Feedback လေး ရရှိသွားပါပြီ။ ❤️",
            reply_markup=get_main_menu()
        )
        return

    # တခြား သီးသန့် Mode ထဲမှာ မဟုတ်ပါက AI မှ တိုက်ရိုက် စကားပြန်ပြောမည်
    reply_text = generate_ai_response(user_text)
    safe_tg_call(bot.send_message, chat_id, reply_text, reply_markup=get_main_menu())


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

import logging
import os
import threading

from dotenv import load_dotenv
from flask import Flask
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from db import add_task, delete_task, get_tasks
from transcriber import transcribe_audio

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ALLOWED_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
PORT = int(os.getenv("PORT", 8080))

# ── Flask keep-alive ───────────────────────────────────────────────────────────
flask_app = Flask(__name__)

@flask_app.route("/")
def health():
    return "Task bot is running", 200

def run_flask():
    flask_app.run(host="0.0.0.0", port=PORT)


# ── Helpers ───────────────────────────────────────────────────────────────────

def is_allowed(update: Update) -> bool:
    return str(update.effective_chat.id) == ALLOWED_CHAT_ID


def build_task_list_message(tasks: list):
    lines = ["📋 *Your Tasks:*\n"]
    keyboard = []
    for i, task in enumerate(tasks, 1):
        label = task["task"]
        lines.append(f"{i}. {label}")
        btn_label = f"✅ {label[:35]}…" if len(label) > 35 else f"✅ {label}"
        keyboard.append([InlineKeyboardButton(btn_label, callback_data=f"done_{task['id']}")])
    return "\n".join(lines), InlineKeyboardMarkup(keyboard)


# ── Handlers ──────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return
    await update.message.reply_text(
        "👋 *Task Bot is ready!*\n\n"
        "• Send any text → added as a task\n"
        "• Send a voice message → transcribed & added\n"
        "• /list → view all pending tasks\n"
        "• Tap ✅ on a task to mark it done & remove it",
        parse_mode="Markdown",
    )


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return
    tasks = get_tasks(ALLOWED_CHAT_ID)
    if not tasks:
        await update.message.reply_text("🎉 No pending tasks — you're all caught up!")
        return
    text, markup = build_task_list_message(tasks)
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=markup)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return
    task_text = update.message.text.strip()
    if not task_text:
        return
    add_task(ALLOWED_CHAT_ID, task_text)
    await update.message.reply_text(f"✅ Added: *{task_text}*", parse_mode="Markdown")


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update):
        return

    status_msg = await update.message.reply_text("🎙️ Transcribing your voice note…")

    voice = update.message.voice
    tg_file = await context.bot.get_file(voice.file_id)
    audio_path = f"/tmp/{voice.file_id}.ogg"
    await tg_file.download_to_drive(audio_path)

    task_text = transcribe_audio(audio_path)

    try:
        os.remove(audio_path)
    except OSError:
        pass

    if task_text:
        add_task(ALLOWED_CHAT_ID, task_text)
        await status_msg.edit_text(f"✅ Added: *{task_text}*", parse_mode="Markdown")
    else:
        await status_msg.edit_text("❌ Could not transcribe. Please try again or send as text.")


async def handle_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    task_id = int(query.data.split("_", 1)[1])
    delete_task(task_id)

    tasks = get_tasks(ALLOWED_CHAT_ID)
    if not tasks:
        await query.edit_message_text("🎉 All tasks done — great work!")
        return

    text, markup = build_task_list_message(tasks)
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=markup)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    # Run Flask in a background thread so Render sees an open port
    threading.Thread(target=run_flask, daemon=True).start()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    app.add_handler(CallbackQueryHandler(handle_done, pattern=r"^done_\d+$"))

    logger.info("Task bot started — polling…")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

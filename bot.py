
import asyncio
import os
import re
import sqlite3
import random
import logging
import html

from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode


# НАСТРОЙКИ

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 6228954860
CHANNEL = "@morzevkek"

logging.basicConfig(level=logging.INFO)

if not TOKEN:
    raise RuntimeError("BOT_TOKEN не найден!")


# БАЗА ДАННЫХ

db = sqlite3.connect("giveaways.db", timeout=30)
db.row_factory = sqlite3.Row

db.execute("""
CREATE TABLE IF NOT EXISTS giveaways (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prize TEXT NOT NULL,
    end_time TEXT NOT NULL,
    message_id INTEGER,
    finished INTEGER DEFAULT 0
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    UNIQUE(giveaway_id, user_id)
)
""")

# Добавляем недостающие столбцы в старую базу

for column, definition in [
    ("media_type", "TEXT DEFAULT 'text'"),
    ("photo_id", "TEXT"),
]:
    try:
        db.execute(
            f"ALTER TABLE giveaways ADD COLUMN {column} {definition}"
        )
        db.commit()
    except sqlite3.OperationalError:
        pass

try:
    db.execute(
        "ALTER TABLE entries ADD COLUMN user_name TEXT"
    )
    db.commit()
except sqlite3.OperationalError:
    pass

db.commit()


# ЗАПУСК БОТА

bot = Bot(
    TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher()


# КНОПКА УЧАСТИЯ

def keyboard(giveaway_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎉 Участвовать",
                    callback_data=f"join:{giveaway_id}"
                )
            ]
        ]
    )


# ПРИВЕТСТВИЕ

@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "🐘 <b>Добро пожаловать в МОРЖХАТУ!</b>\n\n"
        "Здесь проходят розыгрыши призов 🎁\n\n"
        "🍀 Участвуй в конкурсах и следи за новыми розыгрышами!\n\n"
        "📢 <b>Наш канал:</b>\n"
        "https://t.me/morzevkek\n\n"
        "━━━━━━━━━━━━━━\n\n"
        "🎁 <b>Создать розыгрыш:</b>\n\n"
        "Отправь команду:\n"
        "<code>/new 1h Название приза</code>\n\n"
        "📸 Можно отправить фотографию с такой подписью.\n\n"
        "⏰ Время указывается в минутах (m), часах (h) или днях (d).\n\n"
        "Удачи! 🍀"
    )


# ПОМОЩЬ

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "🎁 <b>Как участвовать?</b>\n\n"
        "1. Подпишись на канал МОРЖХАТА.\n"
        "2. Нажми кнопку «🎉 Участвовать» под розыгрышем.\n"
        "3. Дождись окончания розыгрыша.\n\n"
        "Победитель выбирается автоматически! 🍀"
    )


# СОЗДАНИЕ РОЗЫГРЫША

async def create_giveaway(message: Message):
    if not message.from_user or message.from_user.id != ADMIN_ID:
        return

    command_text = message.text or message.caption or ""

    match = re.match(
        r"^/new(?:@\w+)?\s+(\d+)([mhd])\s+(.+)$",
        command_text.strip(),
        re.IGNORECASE
    )

    if not match:
        await message.answer(
            "❌ Неверный формат!\n\n"
            "Используй:\n"
            "<code>/new 1h Название приза</code>\n\n"
            "m — минуты, h — часы, d — дни.\n"
            "Для розыгрыша с фото отправь фотографию "
            "с этой командой в подписи."
        )
        return

    amount = int(match.group(1))
    unit = match.group(2).lower()
    prize = match.group(3).strip()

    if amount <= 0:
        await message.answer("❌ Время должно быть больше нуля.")
        return

    if unit == "m":
        duration = timedelta(minutes=amount)
    elif unit == "h":
        duration = timedelta(hours=amount)
    else:
        duration = timedelta(days=amount)

    now = datetime.now(timezone.utc)
    end_time = now + duration
    moscow_time = end_time + timedelta(hours=3)

    end_text = moscow_time.strftime("%d.%m.%Y в %H:%M МСК")

    photo_id = (
        message.photo[-1].file_id
        if message.photo else None
    )

    media_type = "photo" if photo_id else "text"

    cursor = db.execute(
        """
        INSERT INTO giveaways
        (prize, end_time, finished, media_type, photo_id)
        VALUES (?, ?, 0, ?, ?)
        """,
        (
            prize,
            end_time.isoformat(),
            media_type,
            photo_id
        )
    )

    giveaway_id = cursor.lastrowid
    db.commit()

    caption = (
        "🎁 <b>НОВЫЙ РОЗЫГРЫШ!</b>\n\n"
        f"<b>Приз:</b> {html.escape(prize)}\n\n"
        "🍀 Нажимай кнопку и участвуй!\n\n"
        f"⏰ <b>Окончание:</b> {end_text}"
    )

    try:
        if photo_id:
            sent = await bot.send_photo(
                CHANNEL,
                photo=photo_id,
                caption=caption,
                reply_markup=keyboard(giveaway_id)
            )
        else:
            sent = await bot.send_message(
                CHANNEL,
                caption,
                reply_markup=keyboard(giveaway_id)
            )

        db.execute(
            "UPDATE giveaways SET message_id = ? WHERE id = ?",
            (sent.message_id, giveaway_id)
        )
        db.commit()

        await message.answer(
            f"✅ Розыгрыш №{giveaway_id} опубликован!"
        )

    except Exception:
        logging.exception("Ошибка публикации розыгрыша")

        db.execute(
            "DELETE FROM giveaways WHERE id = ?",
            (giveaway_id,)
        )
        db.commit()

        await message.answer(
            "❌ Не удалось опубликовать розыгрыш. "
            "Проверь права бота в канале."
        )


# РОЗЫГРЫШ БЕЗ ФОТО

@dp.message(Command("new"))
async def new_giveaway(message: Message):
    if message.photo:
        return

    await create_giveaway(message)


# РОЗЫГРЫШ С ФОТО

@dp.message(F.photo, F.caption)
async def photo_giveaway(message: Message):
    caption = message.caption or ""

    if re.match(
        r"^/new(?:@\w+)?(?:\s|$)",
        caption.strip()
    ):
        await create_giveaway(message)


# УЧАСТИЕ В РОЗЫГРЫШЕ

@dp.callback_query(F.data.startswith("join:"))
async def join_giveaway(callback: CallbackQuery):
    giveaway_id = int(callback.data.split(":")[1])

    giveaway = db.execute(
        "SELECT * FROM giveaways WHERE id = ?",
        (giveaway_id,)
    ).fetchone()

    if not giveaway or giveaway["finished"]:
        await callback.answer(
            "Этот розыгрыш уже завершён.",
            show_alert=True
        )
        return

    try:
        member = await bot.get_chat_member(
            CHANNEL,
            callback.from_user.id
        )

        subscribed = (
            member.status in ("member", "administrator", "creator")
            or getattr(member, "is_member", False)
        )

        if not subscribed:
            await callback.answer(
                "Сначала подпишись на канал!",
                show_alert=True
            )
            return

    except Exception:
        logging.exception("Ошибка проверки подписки")

        await callback.answer(
            "Не удалось проверить подписку. Попробуй позже.",
            show_alert=True
        )
        return

    user = callback.from_user

    cursor = db.execute(
        """
        INSERT OR IGNORE INTO entries
        (giveaway_id, user_id, user_name)
        VALUES (?, ?, ?)
        """,
        (
            giveaway_id,
            user.id,
            user.full_name
        )
    )

    db.commit()

    if cursor.rowcount == 0:
        await callback.answer(
            "Ты уже участвуешь! 🍀",
            show_alert=True
        )
    else:
        await callback.answer(
            "Ты участвуешь! Удачи 🍀",
            show_alert=True
        )


# КОЛИЧЕСТВО УЧАСТНИКОВ

@dp.message(Command("count"))
async def count_command(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    giveaways = db.execute(
        """
        SELECT id, prize, finished
        FROM giveaways
        ORDER BY id DESC
        LIMIT 10
        """
    ).fetchall()

    if not giveaways:
        await message.answer("Пока розыгрышей нет.")
        return

    result = "<b>📊 Последние розыгрыши:</b>\n\n"

    for giveaway in giveaways:
        count = db.execute(
            """
            SELECT COUNT(*)
            FROM entries
            WHERE giveaway_id = ?
            """,
            (giveaway["id"],)
        ).fetchone()[0]

        status = (
            "Завершён"
            if giveaway["finished"]
            else "Активен"
        )

        result += (
            f"🎁 <b>№{giveaway['id']}</b> — "
            f"{html.escape(giveaway['prize'])}\n"
            f"👥 Участников: {count}\n"
            f"Статус: {status}\n\n"
        )

    await message.answer(result)


# АВТОМАТИЧЕСКОЕ ЗАВЕРШЕНИЕ РОЗЫГРЫШЕЙ

async def finish_giveaways():
    while True:
        await asyncio.sleep(10)

        now = datetime.now(timezone.utc)

        giveaways = db.execute(
            """
            SELECT id, prize, message_id, media_type
            FROM giveaways
            WHERE finished = 0 AND end_time <= ?
            """,
            (now.isoformat(),)
        ).fetchall()

        for giveaway in giveaways:
            giveaway_id = giveaway["id"]

            if not giveaway["message_id"]:
                continue

            participants = db.execute(
                """
                SELECT user_id, user_name
                FROM entries
                WHERE giveaway_id = ?
                """,
                (giveaway_id,)
            ).fetchall()

            winner_id = None

            if participants:
                winner = random.choice(participants)

                winner_id = winner["user_id"]
                winner_name = winner["user_name"] or "Победитель"

                winner_text = (
                    f'<a href="tg://user?id={winner_id}">'
                    f'{html.escape(winner_name)}</a>'
                )

                result_text = (
                    "🏆 <b>РОЗЫГРЫШ ЗАВЕРШЁН!</b>\n\n"
                    f"<b>Приз:</b> {html.escape(giveaway['prize'])}\n\n"
                    f"🎉 <b>Победитель:</b> {winner_text}\n\n"
                    "Поздравляем! 🥳"
                )

            else:
                result_text = (
                    "🏁 <b>РОЗЫГРЫШ ЗАВЕРШЁН!</b>\n\n"
                    f"<b>Приз:</b> {html.escape(giveaway['prize'])}\n\n"
                    "😔 Участников нет."
                )

            try:
                if giveaway["media_type"] == "photo":
                    await bot.edit_message_caption(
                        chat_id=CHANNEL,
                        message_id=giveaway["message_id"],
                        caption=result_text
                    )
                else:
                    await bot.edit_message_text(
                        chat_id=CHANNEL,
                        message_id=giveaway["message_id"],
                        text=result_text
                    )

                db.execute(
                    "UPDATE giveaways SET finished = 1 WHERE id = ?",
                    (giveaway_id,)
                )
                db.commit()

                if winner_id:
                    try:
                        await bot.send_message(
                            winner_id,
                            (
                                "🎉 Поздравляем! Ты выиграл в розыгрыше "
                                f"«{html.escape(giveaway['prize'])}»!"
                            )
                        )
                    except Exception:
                        logging.info(
                            "Не удалось отправить сообщение победителю"
                        )

                logging.info(
                    "Розыгрыш №%s завершён",
                    giveaway_id
                )

            except Exception:
                logging.exception(
                    "Ошибка завершения розыгрыша №%s",
                    giveaway_id
                )


# ЗАПУСК

async def main():
    logging.info("Бот МОРЖХАТА запущен")

    await asyncio.gather(
        dp.start_polling(bot),
        finish_giveaways()
    )


if __name__ == "__main__":
    asyncio.run(main())

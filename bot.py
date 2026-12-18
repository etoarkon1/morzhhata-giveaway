
import asyncio
import os
import re
import sqlite3
import random
import logging
import html

from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 6228954860
CHANNEL = "@morzevkek"

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в Railway Variables")

bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher()

db = sqlite3.connect("giveaways.db")
db.execute("PRAGMA journal_mode=WAL")

db.execute("""
CREATE TABLE IF NOT EXISTS giveaways (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prize TEXT,
    end_time TEXT,
    message_id INTEGER,
    finished INTEGER DEFAULT 0
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS entries (
    giveaway_id INTEGER,
    user_id INTEGER,
    UNIQUE(giveaway_id, user_id)
)
""")

# Миграция старой базы данных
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
    db.execute("ALTER TABLE entries ADD COLUMN user_name TEXT")
    db.commit()
except sqlite3.OperationalError:
    pass

db.commit()


def is_admin(user_id):
    return user_id == ADMIN_ID


def duration_seconds(value):
    match = re.fullmatch(r"(\d+)(m|h|d)", value.lower())

    if not match:
        return None

    number = int(match.group(1))

    if number <= 0:
        return None

    return number * {"m": 60, "h": 3600, "d": 86400}[match.group(2)]


def keyboard(giveaway_id):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🎉 Участвовать",
            callback_data=f"join:{giveaway_id}"
        )
    ]])


@dp.message(Command("start"))
async def start(message: Message):
    if is_admin(message.from_user.id):
        await message.answer(
            "🐘 <b>МОРЖХАТА — бот розыгрышей!</b>\n\n"
            "Создать розыгрыш:\n"
            "<code>/new 1h Название приза</code>\n\n"
            "Можно отправить фотографию с такой подписью.\n\n"
            "/help — помощь"
        )
    else:
        await message.answer(
            "Привет! Я бот розыгрышей канала МОРЖХАТА 🐘"
        )


@dp.message(Command("help"))
async def help_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    await message.answer(
        "<b>Создание розыгрыша:</b>\n"
        "<code>/new 30m 500 рублей</code>\n\n"
        "Или отправь фотографию с подписью:\n"
        "<code>/new 1h Игровая клавиатура</code>\n\n"
        "30m — 30 минут\n"
        "2h — 2 часа\n"
        "1d — 1 день\n\n"
        "/count — количество участников"
    )


@dp.message(Command("new"))
async def new_giveaway(message: Message):
    if not is_admin(message.from_user.id):
        return

    command_text = message.text or message.caption or ""
    parts = command_text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "Формат: /new 1h Название приза"
        )
        return

    seconds = duration_seconds(parts[1])
    prize = parts[2].strip()

    if seconds is None or not prize:
        await message.answer(
            "Неверный формат. Пример: /new 30m Приз"
        )
        return

    end_time = datetime.now(timezone.utc) + timedelta(seconds=seconds)
    moscow_time = end_time + timedelta(hours=3)

    cursor = db.execute(
        """
        INSERT INTO giveaways (prize, end_time, message_id)
        VALUES (?, ?, ?)
        """,
        (prize, end_time.isoformat(), 0)
    )

    giveaway_id = cursor.lastrowid
    db.commit()

    safe_prize = html.escape(prize)

    caption = (
        "🎉 <b>РОЗЫГРЫШ В МОРЖХАТЕ!</b>\n\n"
        f"🎁 Приз: {safe_prize}\n\n"
        "👇 Нажимай кнопку и участвуй!\n"
        f"⏳ Итоги: {moscow_time.strftime('%d.%m.%Y %H:%M')} МСК"
    )

    try:
        if message.photo:
            photo_id = message.photo[-1].file_id

            post = await bot.send_photo(
                CHANNEL,
                photo=photo_id,
                caption=caption,
                reply_markup=keyboard(giveaway_id)
            )

            db.execute(
                """
                UPDATE giveaways
                SET media_type = 'photo', photo_id = ?
                WHERE id = ?
                """,
                (photo_id, giveaway_id)
            )

        else:
            post = await bot.send_message(
                CHANNEL,
                caption,
                reply_markup=keyboard(giveaway_id)
            )

        db.execute(
            "UPDATE giveaways SET message_id = ? WHERE id = ?",
            (post.message_id, giveaway_id)
        )
        db.commit()

        await message.answer(
            "✅ Розыгрыш опубликован!\n"
            f"🎁 {safe_prize}\n"
            f"🆔 Номер: {giveaway_id}"
        )

    except Exception as error:
        log.exception("Ошибка публикации розыгрыша")

        db.execute(
            "DELETE FROM giveaways WHERE id = ?",
            (giveaway_id,)
        )
        db.commit()

        await message.answer(
            f"Ошибка публикации: {html.escape(str(error))}"
        )


@dp.message(Command("count"))
async def count_command(message: Message):
    if not is_admin(message.from_user.id):
        return

    giveaway = db.execute(
        """
        SELECT id, prize, finished
        FROM giveaways
        ORDER BY id DESC LIMIT 1
        """
    ).fetchone()

    if not giveaway:
        await message.answer("Розыгрышей пока нет.")
        return

    count = db.execute(
        "SELECT COUNT(*) FROM entries WHERE giveaway_id = ?",
        (giveaway[0],)
    ).fetchone()[0]

    status = "завершён" if giveaway[2] else "активен"

    await message.answer(
        f"🎁 {html.escape(giveaway[1])}\n"
        f"🆔 Номер: {giveaway[0]}\n"
        f"Статус: {status}\n"
        f"👥 Участников: {count}"
    )


@dp.callback_query(F.data.startswith("join:"))
async def join_giveaway(callback: CallbackQuery):
    try:
        giveaway_id = int(callback.data.split(":")[1])

        giveaway = db.execute(
            """
            SELECT end_time, finished
            FROM giveaways
            WHERE id = ?
            """,
            (giveaway_id,)
        ).fetchone()

        if not giveaway or giveaway[1]:
            await callback.answer(
                "Розыгрыш уже завершён.",
                show_alert=True
            )
            return

        if datetime.now(timezone.utc) >= datetime.fromisoformat(giveaway[0]):
            await callback.answer(
                "Время участия закончилось.",
                show_alert=True
            )
            return

        member = await bot.get_chat_member(
            CHANNEL,
            callback.from_user.id
        )

        if member.status in ("left", "kicked"):
            await callback.answer(
                "Сначала подпишись на канал МОРЖХАТА!",
                show_alert=True
            )
            return

        if member.status == "restricted" and not member.is_member:
            await callback.answer(
                "Сначала подпишись на канал!",
                show_alert=True
            )
            return

        cursor = db.execute(
            """
            INSERT OR IGNORE INTO entries
            (giveaway_id, user_id, user_name)
            VALUES (?, ?, ?)
            """,
            (
                giveaway_id,
                callback.from_user.id,
                callback.from_user.full_name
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

    except Exception:
        log.exception("Ошибка обработки участия")

        await callback.answer(
            "Не удалось записать участие. Попробуй позже.",
            show_alert=True
        )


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

        for giveaway_id, prize, message_id, media_type in giveaways:
            try:
                participants = db.execute(
                    """
                    SELECT user_id, user_name
                    FROM entries
                    WHERE giveaway_id = ?
                    """,
                    (giveaway_id,)
                ).fetchall()

                winner = random.choice(participants) if participants else None

                if winner:
                    winner_id = winner[0]
                    winner_name = winner[1] or "Победитель"

                    result = (
                        "🏆 <b>РОЗЫГРЫШ ЗАВЕРШЁН!</b>\n\n"
                        f"🎁 Приз: {html.escape(prize)}\n"
                        f"👤 Победитель: "
                        f"<a href=\"tg://user?id={winner_id}\">"
                        f"{html.escape(winner_name)}</a>\n"
                        "🎉 Поздравляем!"
                    )

                else:
                    winner_id = None

                    result = (
                        "🏁 <b>РОЗЫГРЫШ ЗАВЕРШЁН!</b>\n\n"
                        f"🎁 Приз: {html.escape(prize)}\n"
                        "К сожалению, участников нет."
                    )

                if media_type == "photo":
                    await bot.edit_message_caption(
                        chat_id=CHANNEL,
                        message_id=message_id,
                        caption=result,
                        reply_markup=None
                    )
                else:
                    await bot.edit_message_text(
                        chat_id=CHANNEL,
                        message_id=message_id,
                        text=result,
                        reply_markup=None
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
                            f"🎉 Поздравляем! Ты выиграл: {html.escape(prize)}\n"
                            "В канале @morzevkek опубликованы итоги."
                        )
                    except Exception:
                        log.info(
                            "Не удалось отправить сообщение победителю"
                        )

                log.info(
                    "Розыгрыш %s завершён. Участников: %s",
                    giveaway_id,
                    len(participants)
                )

            except Exception:
                log.exception(
                    "Ошибка завершения розыгрыша %s",
                    giveaway_id
                )


async def main():
    asyncio.create_task(finish_giveaways())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

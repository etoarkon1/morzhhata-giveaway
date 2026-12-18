
import asyncio
import os
import re
import sqlite3
import random
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 6228954860
CHANNEL = "@morzevkek"

bot = Bot(token=TOKEN)
dp = Dispatcher()

db = sqlite3.connect("giveaways.db")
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
db.commit()


def is_admin(user_id):
    return user_id == ADMIN_ID


def duration_seconds(value):
    match = re.fullmatch(r"(\d+)(m|h|d)", value.lower())
    if not match:
        return None

    number = int(match.group(1))
    unit = match.group(2)

    if number <= 0:
        return None

    return number * {"m": 60, "h": 3600, "d": 86400}[unit]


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
            "🐘 МОРЖХАТА — бот розыгрышей!\n\n"
            "Создать розыгрыш:\n"
            "/new 1h Название приза\n\n"
            "Примеры времени:\n"
            "30m — 30 минут\n"
            "2h — 2 часа\n"
            "1d — 1 день\n\n"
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
        "Создание розыгрыша:\n"
        "/new 30m 500 рублей\n\n"
        "Время указывается в минутах (m), "
        "часах (h) или днях (d).\n\n"
        "Пример:\n"
        "/new 2h Игровая клавиатура"
    )


@dp.message(Command("new"))
async def new_giveaway(message: Message):
    if not is_admin(message.from_user.id):
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "Формат:\n/new 1h Название приза"
        )
        return

    seconds = duration_seconds(parts[1])
    prize = parts[2].strip()

    if seconds is None or not prize:
        await message.answer(
            "Неправильный формат времени.\n"
            "Пример: /new 30m 500 рублей"
        )
        return

    end_time = datetime.now(timezone.utc) + timedelta(seconds=seconds)

    try:
        post = await bot.send_message(
            CHANNEL,
            f"🎉 РОЗЫГРЫШ В МОРЖХАТЕ!\n\n"
            f"🎁 Приз: {prize}\n\n"
            f"👇 Нажимай кнопку и участвуй!\n"
            f"⏳ Итоги: {end_time.strftime('%d.%m.%Y %H:%M')} UTC",
            reply_markup=keyboard(0)
        )

        cursor = db.execute(
            "INSERT INTO giveaways (prize, end_time, message_id) "
            "VALUES (?, ?, ?)",
            (prize, end_time.isoformat(), post.message_id)
        )
        giveaway_id = cursor.lastrowid
        db.commit()

        await bot.edit_message_reply_markup(
            chat_id=CHANNEL,
            message_id=post.message_id,
            reply_markup=keyboard(giveaway_id)
        )

        await message.answer(
            f"✅ Розыгрыш опубликован!\n"
            f"🎁 {prize}\n"
            f"🆔 Номер: {giveaway_id}"
        )

    except Exception as error:
        await message.answer(
            f"Не получилось опубликовать розыгрыш.\n"
            f"Проверь права бота в канале.\n\n{error}"
        )


@dp.callback_query(F.data.startswith("join:"))
async def join_giveaway(callback: CallbackQuery):
    giveaway_id = int(callback.data.split(":")[1])

    giveaway = db.execute(
        "SELECT end_time, finished FROM giveaways WHERE id = ?",
        (giveaway_id,)
    ).fetchone()

    if not giveaway or giveaway[1]:
        await callback.answer("Розыгрыш уже завершён.", show_alert=True)
        return

    if datetime.now(timezone.utc) >= datetime.fromisoformat(giveaway[0]):
        await callback.answer("Время участия закончилось.", show_alert=True)
        return

    try:
        member = await bot.get_chat_member(
            CHANNEL, callback.from_user.id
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

    except Exception:
        await callback.answer(
            "Не удалось проверить подписку. Попробуй позже.",
            show_alert=True
        )
        return

    try:
        db.execute(
            "INSERT INTO entries (giveaway_id, user_id) VALUES (?, ?)",
            (giveaway_id, callback.from_user.id)
        )
        db.commit()
        await callback.answer("Ты участвуешь! Удачи 🍀")

    except sqlite3.IntegrityError:
        await callback.answer("Ты уже участвуешь!", show_alert=True)


async def finish_giveaways():
    while True:
        await asyncio.sleep(15)

        now = datetime.now(timezone.utc)

        giveaways = db.execute(
            "SELECT id, prize, message_id FROM giveaways "
            "WHERE finished = 0 AND end_time <= ?",
            (now.isoformat(),)
        ).fetchall()

        for giveaway_id, prize, message_id in giveaways:
            participants = db.execute(
                "SELECT user_id FROM entries WHERE giveaway_id = ?",
                (giveaway_id,)
            ).fetchall()

            winner = random.choice(participants)[0] if participants else None

            db.execute(
                "UPDATE giveaways SET finished = 1 WHERE id = ?",
                (giveaway_id,)
            )
            db.commit()

            if winner:
                text = (
                    f"🏆 РОЗЫГРЫШ ЗАВЕРШЁН!\n\n"
                    f"🎁 Приз: {prize}\n"
                    f"👤 Победитель: <a href='tg://user?id={winner}'>победитель</a>\n"
                    f"🎉 Поздравляем!"
                )
            else:
                text = (
                    f"🏁 РОЗЫГРЫШ ЗАВЕРШЁН!\n\n"
                    f"🎁 Приз: {prize}\n"
                    f"К сожалению, участников нет."
                )

            try:
                await bot.edit_message_text(
                    text,
                    chat_id=CHANNEL,
                    message_id=message_id
                )
            except Exception:
                await bot.send_message(CHANNEL, text)

            if winner:
                try:
                    await bot.send_message(
                        winner,
                        f"🎉 Поздравляем! Ты выиграл: {prize}\n"
                        f"В канале @morzevkek опубликованы итоги."
                    )
                except Exception:
                    pass


async def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в Railway Variables")

    asyncio.create_task(finish_giveaways())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

"""Telegram bot: python main.py"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from app.bot import Desk, build_dispatcher
from app.config import Settings
from app.journal import Journal
from app.runner import Runner


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings()
    if not settings.bot_token:
        sys.exit(".env faylda BOT_TOKEN to'ldirilishi kerak (.env.example'ga qarang)")
    if not settings.allowed:
        logging.warning("ALLOWED_IDS bo'sh: bot hech kimga ishlamaydi, yozgan odamga faqat ID'sini aytadi")
    journal = Journal(settings.data_dir / "journal.db")
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(settings, Desk(bot, settings, journal, Runner(settings, journal)))
    await bot.set_my_commands([
        BotCommand(command="login", description="Boshqa login bilan ishlash"),
        BotCommand(command="status", description="Hozirgi holat"),
        BotCommand(command="stop", description="To'xtatish"),
        BotCommand(command="help", description="Yordam"),
    ])
    # Birga forward qilingan login, parol va fayl kelgan tartibida, bittalab o'qilsin
    await dp.start_polling(bot, handle_as_tasks=False)


if __name__ == "__main__":
    asyncio.run(main())

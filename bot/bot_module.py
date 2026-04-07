from aiogram.client.default import DefaultBotProperties
from aiogram.client.bot import Bot
from aiogram.enums import ParseMode

from bot.config.config import settings
from bot.exceptions.exceptions import SettingsException


if settings.bot.BOT_TOKEN:
    bot = Bot(
        token=settings.bot.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
else:
    raise SettingsException("Токен не найден в .env")

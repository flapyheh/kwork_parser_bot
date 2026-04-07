import asyncio
import logging

from bot.bot import main as run_bot
from bot.config.config import settings
from bot.exceptions.exceptions import SettingsException


async def main() -> None:
    if settings.log.log_format and settings.log.log_level:
        logging.basicConfig(
            format=settings.log.log_format,
            level=settings.log.log_level,
        )
    else:
        raise SettingsException("Не указаны формат или уровень логгинга")

    await run_bot()


asyncio.run(main())
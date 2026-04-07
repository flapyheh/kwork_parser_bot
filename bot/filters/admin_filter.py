from aiogram.filters import BaseFilter
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message

from bot.config.config import settings


class AdminFilter(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return bool(event.from_user and event.from_user.id in settings.bot.ADMIN_IDS)

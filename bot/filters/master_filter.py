from aiogram.filters import BaseFilter
from aiogram.types.callback_query import CallbackQuery

from bot.db.query.orm import select_master

class MasterFilter(BaseFilter):
    async def __call__(self, call : CallbackQuery):
        _, id = call.message.text.split("_")
        master = await select_master(int(id))
        if master is None:
            return False
        else:
            return True

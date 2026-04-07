from aiogram.types.inline_keyboard_markup import InlineKeyboardMarkup

from bot.keyboard.keyboard import reply_actions_keyboard


class KeyboardsBuilder:
    async def reply_keyboard_builder(self, order_id: int, reply_id: int) -> InlineKeyboardMarkup:
        return reply_actions_keyboard(order_id, reply_id)

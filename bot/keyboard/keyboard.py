from aiogram.types.inline_keyboard_button import InlineKeyboardButton
from aiogram.types.inline_keyboard_markup import InlineKeyboardMarkup

from bot.lexicon.lexicon import KEYBOARD

main_menu_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text=KEYBOARD["status"], callback_data="status")],
        [InlineKeyboardButton(text=KEYBOARD["settings"], callback_data="settings")],
        [InlineKeyboardButton(text=KEYBOARD["auth"], callback_data="auth")],
        [InlineKeyboardButton(text=KEYBOARD["turn_on"], callback_data="monitor_on")],
        [InlineKeyboardButton(text=KEYBOARD["turn_off"], callback_data="monitor_off")],
    ]
)

auth_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text=KEYBOARD["cookies"], callback_data="auth_cookies")],
        [InlineKeyboardButton(text=KEYBOARD["login_password"], callback_data="auth_credentials")],
    ]
)

settings_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text=KEYBOARD["threshold"], callback_data="settings_threshold")],
        [InlineKeyboardButton(text=KEYBOARD["categories"], callback_data="settings_categories")],
        [InlineKeyboardButton(text=KEYBOARD["keywords"], callback_data="settings_keywords")],
        [InlineKeyboardButton(text=KEYBOARD["stop_words"], callback_data="settings_stop_words")],
    ]
)


def reply_actions_keyboard(order_id: int, reply_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=KEYBOARD["send"], callback_data=f"reply_send_{order_id}_{reply_id}")],
            [InlineKeyboardButton(text=KEYBOARD["skip"], callback_data=f"reply_skip_{order_id}_{reply_id}")],
            [InlineKeyboardButton(text=KEYBOARD["edit"], callback_data=f"reply_edit_{order_id}_{reply_id}")],
        ]
    )

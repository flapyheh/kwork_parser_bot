from aiogram.dispatcher.router import Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message
from aiogram.utils.magic_filter import MagicFilter

from bot.config.config import settings
from bot.db.query.orm import select_latest_kwork_session, select_settings_by_user, select_user_by_telegram_id, upsert_user
from bot.keyboard.keyboard import main_menu_keyboard
from bot.lexicon.lexicon import COMMON
from bot.services.formatters import format_status_text

common_router = Router()
F = MagicFilter()


@common_router.message(CommandStart())
async def start_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = await upsert_user(message.from_user.id, message.from_user.username)
    await message.answer(COMMON["start"], reply_markup=main_menu_keyboard)
    if message.from_user.id in settings.bot.ADMIN_IDS:
        settings_row = await select_settings_by_user(user.id)
        session_row = await select_latest_kwork_session(user.id)
        await message.answer(
            format_status_text(
                bool(settings_row and settings_row.auto_mode),
                settings_row,
                bool(session_row and session_row.is_valid),
            )
        )


@common_router.message(Command("status"))
async def status_command(message: Message) -> None:
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)
    settings_row = await select_settings_by_user(user.id)
    session_row = await select_latest_kwork_session(user.id)
    await message.answer(
        format_status_text(
            bool(settings_row and settings_row.auto_mode),
            settings_row,
            bool(session_row and session_row.is_valid),
        )
    )


@common_router.callback_query(F.data == "status")
async def status_callback(call: CallbackQuery) -> None:
    user = await select_user_by_telegram_id(call.from_user.id)
    if user is None:
        user = await upsert_user(call.from_user.id, call.from_user.username)
    settings_row = await select_settings_by_user(user.id)
    session_row = await select_latest_kwork_session(user.id)
    await call.message.edit_text(
        format_status_text(
            bool(settings_row and settings_row.auto_mode),
            settings_row,
            bool(session_row and session_row.is_valid),
        ),
        reply_markup=main_menu_keyboard,
    )
    await call.answer()

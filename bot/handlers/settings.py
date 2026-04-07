from aiogram.dispatcher.router import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message
from aiogram.utils.magic_filter import MagicFilter

from bot.db.query.orm import select_settings_by_user, select_user_by_telegram_id, update_user_setting, upsert_user
from bot.filters.admin_filter import AdminFilter
from bot.keyboard.keyboard import settings_keyboard
from bot.lexicon.lexicon import SETTINGS
from bot.services.formatters import format_settings_text
from bot.states.states import SettingsFSM

settings_router = Router()
F = MagicFilter()
settings_router.message.filter(AdminFilter())
settings_router.callback_query.filter(AdminFilter())


@settings_router.message(Command("settings"))
async def settings_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)
    settings_row = await select_settings_by_user(user.id)
    await message.answer(f"{SETTINGS['title']}\n\n{format_settings_text(settings_row)}", reply_markup=settings_keyboard)


@settings_router.callback_query(F.data == "settings")
async def settings_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    user = await select_user_by_telegram_id(call.from_user.id)
    if user is None:
        user = await upsert_user(call.from_user.id, call.from_user.username)
    settings_row = await select_settings_by_user(user.id)
    await call.message.edit_text(f"{SETTINGS['title']}\n\n{format_settings_text(settings_row)}", reply_markup=settings_keyboard)
    await call.answer()


@settings_router.callback_query(F.data == "settings_threshold")
async def threshold_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.threshold)
    await call.message.edit_text(SETTINGS["threshold"])
    await call.answer()


@settings_router.callback_query(F.data == "settings_categories")
async def categories_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.categories)
    await call.message.edit_text(SETTINGS["categories"])
    await call.answer()


@settings_router.callback_query(F.data == "settings_keywords")
async def keywords_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.keywords)
    await call.message.edit_text(SETTINGS["keywords"])
    await call.answer()


@settings_router.callback_query(F.data == "settings_stop_words")
async def stop_words_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SettingsFSM.stop_words)
    await call.message.edit_text(SETTINGS["stop_words"])
    await call.answer()
@settings_router.message(SettingsFSM.threshold)
async def save_threshold(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if not value.isdigit() or not 0 <= int(value) <= 100:
        await message.answer(SETTINGS["invalid_threshold"])
        return

    user = await select_user_by_telegram_id(message.from_user.id)
    if user is not None:
        await update_user_setting(user.id, "relevance_threshold", int(value))
    await state.clear()
    await message.answer(SETTINGS["saved"])


@settings_router.message(SettingsFSM.categories)
async def save_categories(message: Message, state: FSMContext) -> None:
    payload = [item.strip() for item in (message.text or "").split(",") if item.strip()]
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is not None:
        await update_user_setting(user.id, "categories", payload)
    await state.clear()
    await message.answer(SETTINGS["saved"])


@settings_router.message(SettingsFSM.keywords)
async def save_keywords(message: Message, state: FSMContext) -> None:
    payload = [item.strip() for item in (message.text or "").split(",") if item.strip()]
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is not None:
        await update_user_setting(user.id, "keywords", payload)
    await state.clear()
    await message.answer(SETTINGS["saved"])


@settings_router.message(SettingsFSM.stop_words)
async def save_stop_words(message: Message, state: FSMContext) -> None:
    payload = [item.strip() for item in (message.text or "").split(",") if item.strip()]
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is not None:
        await update_user_setting(user.id, "stop_words", payload)
    await state.clear()
    await message.answer(SETTINGS["saved"])

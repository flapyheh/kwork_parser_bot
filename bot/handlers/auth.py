import asyncio
import json

from aiogram.dispatcher.router import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message
from aiogram.utils.magic_filter import MagicFilter

from bot.db.query.orm import save_kwork_cookies, save_kwork_credentials, select_user_by_telegram_id, upsert_user
from bot.filters.admin_filter import AdminFilter
from bot.keyboard.keyboard import auth_keyboard
from bot.lexicon.lexicon import AUTH
from bot.services.notifier import process_orders_once
from bot.states.states import AuthFSM
from core.kwork_client.client import KworkClient

auth_router = Router()
F = MagicFilter()
auth_router.message.filter(AdminFilter())
auth_router.callback_query.filter(AdminFilter())


def _run_initial_relevance_check(message: Message, user_id: int) -> None:
    asyncio.create_task(
        process_orders_once(
            message.bot,
            user_id,
            admin_ids=[message.from_user.id],
            require_auto_mode=False,
        )
    )


@auth_router.message(Command("auth"))
async def auth_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    await upsert_user(message.from_user.id, message.from_user.username)
    await message.answer(AUTH["choose_mode"], reply_markup=auth_keyboard)


@auth_router.callback_query(F.data == "auth")
async def auth_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await upsert_user(call.from_user.id, call.from_user.username)
    await call.message.edit_text(AUTH["choose_mode"], reply_markup=auth_keyboard)
    await call.answer()


@auth_router.callback_query(F.data == "auth_cookies")
async def auth_cookies_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AuthFSM.cookies)
    await call.message.edit_text(AUTH["send_cookies"])
    await call.answer()


@auth_router.callback_query(F.data == "auth_credentials")
async def auth_credentials_callback(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AuthFSM.login)
    await call.message.edit_text(AUTH["send_login"])
    await call.answer()


@auth_router.message(AuthFSM.cookies)
async def save_cookies(message: Message, state: FSMContext) -> None:
    try:
        payload = json.loads(message.text)
    except Exception:
        await message.answer(AUTH["invalid_json"])
        return

    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)

    client = KworkClient()
    result = await client.validate_cookies(payload)
    await save_kwork_cookies(user.id, result.cookies_json or payload, is_valid=result.success)
    await state.clear()

    if result.success:
        _run_initial_relevance_check(message, user.id)
        await message.answer("Cookies сохранены. Kwork-сессия валидна.")
        return

    await message.answer(
        "Cookies сохранены, но Kwork не подтвердил сессию.\n"
        f"Причина: {result.message}"
    )


@auth_router.message(AuthFSM.login)
async def get_login(message: Message, state: FSMContext) -> None:
    await state.update_data(login=(message.text or "").strip())
    await state.set_state(AuthFSM.password)
    await message.answer(AUTH["send_password"])


@auth_router.message(AuthFSM.password)
async def get_password(message: Message, state: FSMContext) -> None:
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)

    data = await state.get_data()
    login = data["login"]
    password = (message.text or "").strip()
    client = KworkClient()
    result = await client.authorize_with_credentials(login, password)

    if result.success:
        await save_kwork_credentials(
            user.id,
            login,
            password,
            is_valid=True,
            cookies_json=result.cookies_json or {},
        )
        await state.clear()
        _run_initial_relevance_check(message, user.id)
        await message.answer("Логин и пароль сохранены. Kwork-сессия валидна.")
        return

    if result.requires_two_factor and result.login_payload and result.two_factor_channel:
        await state.update_data(
            login=login,
            password=password,
            login_payload=result.login_payload,
            two_factor_channel=result.two_factor_channel,
        )
        await state.set_state(AuthFSM.two_factor_code)
        destination = result.two_factor_mask or ("email" if result.two_factor_channel == "email" else "телефон")
        await message.answer(
            f"Нужен код подтверждения Kwork. Отправьте 4-значный код, который пришёл на {destination}."
        )
        return

    await save_kwork_credentials(user.id, login, password, is_valid=False)
    await state.clear()
    await message.answer(
        "Не удалось авторизоваться в Kwork по логину/паролю.\n"
        f"Причина: {result.message}"
    )


@auth_router.message(AuthFSM.two_factor_code)
async def get_two_factor_code(message: Message, state: FSMContext) -> None:
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)

    data = await state.get_data()
    client = KworkClient()
    result = await client.complete_two_factor_auth(
        login_payload=data.get("login_payload") or {},
        channel=data.get("two_factor_channel") or "email",
        code=(message.text or "").strip(),
    )

    if result.success:
        await save_kwork_credentials(
            user.id,
            data.get("login", ""),
            data.get("password", ""),
            is_valid=True,
            cookies_json=result.cookies_json or {},
        )
        await state.clear()
        _run_initial_relevance_check(message, user.id)
        await message.answer("Kwork-сессия подтверждена и сохранена.")
        return

    await message.answer(
        "Код не подошёл или Kwork не завершил авторизацию.\n"
        f"Причина: {result.message}\n"
        "Можно отправить код ещё раз."
    )

from aiogram.dispatcher.router import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types.callback_query import CallbackQuery
from aiogram.types.message import Message
from aiogram.utils.magic_filter import MagicFilter

from bot.config.config import settings
from bot.db.query.orm import (
    count_sent_replies_for_last_day,
    mark_reply_status,
    select_latest_reply_by_order,
    select_order,
    select_recent_orders,
    select_reply,
    select_user_by_telegram_id,
    update_reply_text,
    update_user_setting,
    upsert_user,
)
from bot.filters.admin_filter import AdminFilter
from bot.keyboard.keyboard import main_menu_keyboard
from bot.lexicon.lexicon import ORDERS
from bot.services.formatters import format_sent_reply_card
from bot.states.states import ReplyEditFSM
from core.kwork_client.responder import send_reply_to_kwork

orders_router = Router()
F = MagicFilter()
orders_router.message.filter(AdminFilter())
orders_router.callback_query.filter(AdminFilter())


@orders_router.message(Command("on"))
async def on_command(message: Message) -> None:
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)
    await update_user_setting(user.id, "auto_mode", True)
    await message.answer("Автообработка включена.", reply_markup=main_menu_keyboard)


@orders_router.message(Command("off"))
async def off_command(message: Message) -> None:
    user = await select_user_by_telegram_id(message.from_user.id)
    if user is None:
        user = await upsert_user(message.from_user.id, message.from_user.username)
    await update_user_setting(user.id, "auto_mode", False)
    await message.answer("Автообработка выключена.", reply_markup=main_menu_keyboard)


@orders_router.callback_query(F.data == "monitor_on")
async def on_callback(call: CallbackQuery) -> None:
    user = await select_user_by_telegram_id(call.from_user.id)
    if user is None:
        user = await upsert_user(call.from_user.id, call.from_user.username)
    await update_user_setting(user.id, "auto_mode", True)
    await call.answer("Автообработка включена")


@orders_router.callback_query(F.data == "monitor_off")
async def off_callback(call: CallbackQuery) -> None:
    user = await select_user_by_telegram_id(call.from_user.id)
    if user is None:
        user = await upsert_user(call.from_user.id, call.from_user.username)
    await update_user_setting(user.id, "auto_mode", False)
    await call.answer("Автообработка выключена")


@orders_router.message(Command("orders"))
async def orders_command(message: Message) -> None:
    orders = await select_recent_orders()
    if not orders:
        await message.answer(ORDERS["no_orders"])
        return
    lines = [f"{item.id}. {item.title} | score={item.ai_score}" for item in orders]
    await message.answer("\n".join(lines))


@orders_router.callback_query(F.data.startswith("reply_send_"))
async def send_reply_callback(call: CallbackQuery) -> None:
    _, _, order_id, reply_id = call.data.split("_")
    user = await select_user_by_telegram_id(call.from_user.id)
    if user is None:
        user = await upsert_user(call.from_user.id, call.from_user.username)
    order = await select_order(int(order_id))
    reply = await select_reply(int(reply_id))
    if order is None or reply is None:
        await call.answer("Заказ или отклик не найден", show_alert=True)
        return
    if not (reply.text or "").strip():
        await call.answer(ORDERS["reply_write_first"], show_alert=True)
        return

    if not settings.kwork.auto_send_replies:
        sent_today = await count_sent_replies_for_last_day()
        if sent_today >= settings.kwork.max_replies_per_day:
            await call.answer("Достигнут дневной лимит откликов", show_alert=True)
            return

    sent = await send_reply_to_kwork(order, reply, user.id)
    if not sent:
        await call.answer("Не удалось отправить отклик в Kwork", show_alert=True)
        return

    await mark_reply_status(reply.id, "sent")
    await call.message.edit_reply_markup(reply_markup=None)
    if call.message is not None:
        await call.message.answer(format_sent_reply_card(order, reply), disable_web_page_preview=True)
    await call.answer(ORDERS["reply_sent"])


@orders_router.callback_query(F.data.startswith("reply_skip_"))
async def skip_reply_callback(call: CallbackQuery) -> None:
    _, _, _, reply_id = call.data.split("_")
    reply = await select_reply(int(reply_id))
    if reply is not None:
        await mark_reply_status(reply.id, "skipped")
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer(ORDERS["reply_skipped"])


@orders_router.callback_query(F.data.startswith("reply_edit_"))
async def edit_reply_callback(call: CallbackQuery, state: FSMContext) -> None:
    _, _, order_id, reply_id = call.data.split("_")
    await state.set_state(ReplyEditFSM.text)
    await state.update_data(order_id=int(order_id), reply_id=int(reply_id))
    await call.message.answer(ORDERS["reply_edit_prompt"])
    await call.answer()


@orders_router.message(ReplyEditFSM.text)
async def save_reply_edit(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    reply = await update_reply_text(data["reply_id"], message.text or "")
    await state.clear()
    if reply is None:
        await message.answer("Отклик не найден.")
        return
    latest_order = await select_order(data["order_id"])
    latest_reply = await select_latest_reply_by_order(data["order_id"])
    if latest_order is None or latest_reply is None:
        await message.answer(ORDERS["reply_updated"])
        return
    await message.answer(ORDERS["reply_updated"])

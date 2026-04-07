import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.db.query.orm import (
    insert_day_off,
    insert_master,
    insert_service,
    select_all_masters,
    select_all_services,
    select_master,
    select_master_by_telegram_id,
    select_upcoming_bookings,
)
from bot.filters.admin_filter import AdminFilter
from bot.keyboard.keyboard import admin_keyboard
from bot.keyboard.keyboard_builder import KeyboardsBuilder
from bot.lexicon.lexicon import ADMIN
from bot.services.services import format_booking_report_line, format_date_payload, parse_iso_date
from bot.states.states import AdminAddMasterFSM, AdminAddServiceFSM, AdminDaysOffFSM

logger = logging.getLogger(__name__)
admin_router = Router()
admin_router.message.filter(AdminFilter())
admin_router.callback_query.filter(AdminFilter())

kb_builder = KeyboardsBuilder()


@admin_router.message(Command("admin"))
async def admin_panel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(ADMIN["panel"], reply_markup=admin_keyboard)


@admin_router.message(Command("bookings"))
async def admin_bookings_command(message: Message) -> None:
    await message.answer(await build_admin_bookings_text())


@admin_router.callback_query(F.data == "admin_show_bookings")
async def show_admin_bookings(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.edit_text(await build_admin_bookings_text(), reply_markup=admin_keyboard)
    await call.answer()


@admin_router.callback_query(F.data == "admin_add_master")
async def start_add_master_flow(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AdminAddMasterFSM.telegram_id)
    await call.message.edit_text(ADMIN["add_master_id"])
    await call.answer()


@admin_router.message(AdminAddMasterFSM.telegram_id)
async def get_master_telegram_id(message: Message, state: FSMContext) -> None:
    raw_value = (message.text or "").strip()
    if not raw_value.lstrip("-").isdigit():
        await message.answer(ADMIN["wrong_tg_id"])
        return

    await state.update_data(telegram_id=int(raw_value))
    await state.set_state(AdminAddMasterFSM.name)
    await message.answer(ADMIN["add_master_name"])


@admin_router.message(AdminAddMasterFSM.name)
async def get_master_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name:
        await message.answer(ADMIN["wrong_name"])
        return

    data = await state.get_data()
    await insert_master(telegram_id=data["telegram_id"], name=name)
    await state.clear()
    await message.answer(
        f"{ADMIN['master_created']}\nTelegram ID: {data['telegram_id']}\nИмя: {name}",
        reply_markup=admin_keyboard,
    )


@admin_router.callback_query(F.data == "admin_add_service")
async def start_add_service_flow(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AdminAddServiceFSM.master_telegram_id)
    await call.message.edit_text(ADMIN["add_service_master_id"])
    await call.answer()


@admin_router.message(AdminAddServiceFSM.master_telegram_id)
async def get_service_master_tg_id(message: Message, state: FSMContext) -> None:
    raw_value = (message.text or "").strip()
    if not raw_value.lstrip("-").isdigit():
        await message.answer(ADMIN["wrong_master_id"])
        return

    telegram_id = int(raw_value)
    master = await select_master_by_telegram_id(telegram_id)
    if master is None:
        await message.answer(ADMIN["wrong_master_id"])
        return

    await state.update_data(master_id=master.id, master_telegram_id=telegram_id)
    await state.set_state(AdminAddServiceFSM.name)
    await message.answer(f"{ADMIN['add_service_name']}\nМастер: {master.name}")


@admin_router.message(AdminAddServiceFSM.name)
async def get_service_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not name:
        await message.answer(ADMIN["wrong_service_name"])
        return

    await state.update_data(service_name=name)
    await state.set_state(AdminAddServiceFSM.price)
    await message.answer(ADMIN["add_service_price"])


@admin_router.message(AdminAddServiceFSM.price)
async def get_service_price(message: Message, state: FSMContext) -> None:
    raw_value = (message.text or "").strip()
    if not raw_value.isdigit() or int(raw_value) <= 0:
        await message.answer(ADMIN["wrong_price"])
        return

    data = await state.get_data()
    await insert_service(
        name=data["service_name"],
        price=int(raw_value),
        master_id=data["master_id"],
    )
    master = await select_master(data["master_id"])
    await state.clear()
    await message.answer(
        f"{ADMIN['service_created']}\n"
        f"Мастер: {master.name if master else data['master_id']}\n"
        f"Услуга: {data['service_name']}\n"
        f"Цена: {int(raw_value)}",
        reply_markup=admin_keyboard,
    )


@admin_router.callback_query(F.data == "admin_dayoff")
async def start_day_off_flow(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AdminDaysOffFSM.master)
    await call.message.edit_text(
        ADMIN["choose_master"],
        reply_markup=await kb_builder.masters_keyboard_builder(prefix="adminmaster"),
    )
    await call.answer()


@admin_router.callback_query(AdminDaysOffFSM.master, F.data.startswith("adminmaster_"))
async def choose_master_for_day_off(call: CallbackQuery, state: FSMContext) -> None:
    master_id = int(call.data.split("_")[1])
    await state.update_data(master_id=master_id)
    await state.set_state(AdminDaysOffFSM.date)
    await call.message.edit_text(
        ADMIN["choose_day"],
        reply_markup=await kb_builder.date_keyboard_builder(master_id, prefix="admindate"),
    )
    await call.answer()


@admin_router.callback_query(AdminDaysOffFSM.date, F.data.startswith("admindate_"))
async def save_day_off(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    master_id = data["master_id"]
    payload = parse_iso_date(call.data.split("_", 1)[1])
    await insert_day_off(master_id, payload)
    master = await select_master(master_id)
    await state.clear()
    await call.message.edit_text(
        f"{ADMIN['saved']}\nМастер: {master.name if master else master_id}\nДата: {format_date_payload(payload)}",
        reply_markup=admin_keyboard,
    )
    await call.answer()


async def build_admin_bookings_text() -> str:
    bookings = await select_upcoming_bookings()
    if not bookings:
        return ADMIN["no_bookings"]

    masters = {master.id: master for master in await select_all_masters() or []}
    services = {service.id: service for service in await select_all_services()}

    lines = [ADMIN["bookings_header_admin"]]
    for booking in bookings:
        master_name = masters.get(booking.master_id).name if masters.get(booking.master_id) else str(booking.master_id)
        service_name = services.get(booking.service_id).name if services.get(booking.service_id) else str(booking.service_id)
        lines.append(format_booking_report_line(booking, master_name, service_name))

    return "\n\n".join(lines)

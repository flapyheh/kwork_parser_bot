import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config.config import settings
from bot.db.query.orm import (
    cleanup_expired_bookings,
    confirm_booking,
    delete_booking,
    insert_booking,
    select_all_masters,
    select_all_services,
    select_booking,
    select_client_upcoming_bookings,
    select_master,
    select_master_by_telegram_id,
    select_service,
    select_services_by_master,
    select_upcoming_bookings,
    update_booking_details,
)
from bot.keyboard.keyboard import confirm_keyboard, master_menu_keyboard, menu_keyboard, portfolio_keyboard
from bot.keyboard.keyboard_builder import KeyboardsBuilder
from bot.lexicon.lexicon import ADMIN, USER
from bot.services.services import (
    format_client_contact,
    format_booking_payload,
    format_booking_report_line,
    format_date_payload,
    is_admin,
    parse_iso_date,
)
from bot.states.states import AddBookingFSM, ChangeBookingFSM

logger = logging.getLogger(__name__)
user_router = Router()

kb_builder = KeyboardsBuilder()


@user_router.message(CommandStart())
async def command_start_process(message: Message, state: FSMContext) -> None:
    await state.clear()
    await cleanup_expired_bookings()
    master = await select_master_by_telegram_id(message.from_user.id)
    if master is not None:
        await message.answer(USER["master_menu"], reply_markup=master_menu_keyboard)
    else:
        await message.answer(USER["start"])
    logger.info("Пользователь %s", message.from_user.id)


@user_router.message(Command("menu"))
async def command_menu_process(message: Message, state: FSMContext) -> None:
    await state.clear()
    await cleanup_expired_bookings()
    master = await select_master_by_telegram_id(message.from_user.id)
    if master is not None:
        await message.answer(USER["master_menu"], reply_markup=master_menu_keyboard)
    else:
        await message.answer(USER["menu"], reply_markup=menu_keyboard)


@user_router.message(Command("bookings"))
async def command_bookings_process(message: Message) -> None:
    if is_admin(message.from_user.id):
        await message.answer(await build_bookings_text_for_admin())
        return

    master = await select_master_by_telegram_id(message.from_user.id)
    if master is None:
        await message.answer(USER["bookings_unavailable"])
        return

    await message.answer(await build_bookings_text_for_master(master.id))


@user_router.callback_query(F.data == "master_show_bookings")
async def show_master_bookings_from_button(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    master = await select_master_by_telegram_id(call.from_user.id)
    if master is None:
        await call.answer(USER["bookings_unavailable"], show_alert=True)
        return

    await call.message.edit_text(await build_bookings_text_for_master(master.id), reply_markup=master_menu_keyboard)
    await call.answer()


@user_router.callback_query(F.data == "ignore")
async def ignore_button(call: CallbackQuery) -> None:
    await call.answer()


@user_router.callback_query(F.data == "portfolio")
async def portfolio_placeholder(call: CallbackQuery) -> None:
    markup = portfolio_keyboard()
    if markup is None:
        await call.answer(USER["portfolio_missing"], show_alert=True)
        return

    await call.message.edit_text(USER["portfolio_text"], reply_markup=markup)
    await call.answer()


@user_router.callback_query(F.data == "change")
async def start_change_booking(call: CallbackQuery, state: FSMContext) -> None:
    if await select_master_by_telegram_id(call.from_user.id) is not None:
        await call.answer(USER["masters_cannot_book"], show_alert=True)
        return

    bookings = await select_client_upcoming_bookings(call.from_user.id)
    if not bookings:
        await call.answer(USER["no_client_bookings"], show_alert=True)
        return

    masters = {master.id: master for master in await select_all_masters() or []}
    services = {service.id: service for service in await select_all_services()}

    await state.clear()
    await state.set_state(ChangeBookingFSM.booking)
    await call.message.edit_text(
        USER["choose_change_booking"],
        reply_markup=await kb_builder.client_bookings_keyboard_builder(bookings, "change_booking", masters, services),
    )
    await call.answer()


@user_router.callback_query(ChangeBookingFSM.booking, F.data.startswith("change_booking_"))
async def choose_booking_to_change(call: CallbackQuery, state: FSMContext) -> None:
    booking_id = int(call.data.split("_")[2])
    booking = await select_booking(booking_id)
    if booking is None or booking.client_telegram_id != call.from_user.id:
        await call.answer(USER["no_client_bookings"], show_alert=True)
        return
    await state.update_data(
        booking_id=booking.id,
        old_master_id=booking.master_id,
        old_service_id=booking.service_id,
        old_date=dict(booking.date),
    )
    await state.set_state(ChangeBookingFSM.master)
    await call.message.edit_text(
        USER["choose_new_master"],
        reply_markup=await kb_builder.masters_keyboard_builder(prefix="change_master"),
    )
    await call.answer()


@user_router.callback_query(ChangeBookingFSM.master, F.data.startswith("change_master_"))
async def choose_new_master(call: CallbackQuery, state: FSMContext) -> None:
    master_id = int(call.data.split("_")[2])
    services = await select_services_by_master(master_id)
    if not services:
        await call.answer(USER["no_services"], show_alert=True)
        return

    await state.update_data(master_id=master_id)
    await state.set_state(ChangeBookingFSM.service)
    await call.message.edit_text(
        USER["choose_new_service"],
        reply_markup=await kb_builder.services_keyboard_builder(master_id),
    )
    await call.answer()


@user_router.callback_query(ChangeBookingFSM.service, F.data.startswith("service_"))
async def choose_new_service(call: CallbackQuery, state: FSMContext) -> None:
    service_id = int(call.data.split("_")[1])
    data = await state.get_data()
    await state.update_data(service_id=service_id)
    await state.set_state(ChangeBookingFSM.date)
    await call.message.edit_text(
        USER["date"],
        reply_markup=await kb_builder.date_keyboard_builder(data["master_id"], prefix="change_date"),
    )
    await call.answer()


@user_router.callback_query(ChangeBookingFSM.date, F.data.startswith("change_date_"))
async def choose_new_date(call: CallbackQuery, state: FSMContext) -> None:
    payload = parse_iso_date(call.data.split("_", 2)[2])
    data = await state.get_data()
    time_markup, available_slots = await kb_builder.time_keyboard_builder_with_prefix(
        data["master_id"],
        payload,
        prefix="change_time",
    )

    if available_slots == 0:
        await call.answer(USER["no_times"], show_alert=True)
        return

    await state.update_data(date=payload)
    await state.set_state(ChangeBookingFSM.time)
    await call.message.edit_text(
        f"{USER['time']}\nДата: {format_date_payload(payload)}",
        reply_markup=time_markup,
    )
    await call.answer()


@user_router.callback_query(ChangeBookingFSM.time, F.data.startswith("change_time_"))
async def choose_new_time(call: CallbackQuery, state: FSMContext) -> None:
    selected_time = call.data.split("_", 2)[2]
    data = await state.get_data()
    old_master = await select_master(data["old_master_id"])
    old_service = await select_service(data["old_service_id"])
    new_master = await select_master(data["master_id"])
    new_service = await select_service(data["service_id"])
    booking = await update_booking_details(
        data["booking_id"],
        master_id=data["master_id"],
        service_id=data["service_id"],
        payload={
            **data["date"],
            "time": selected_time,
        },
    )
    if booking is not None:
        await notify_booking_changed(
            bot=call.message.bot,
            booking=booking,
            old_master=old_master,
            new_master=new_master,
            old_service=old_service,
            new_service=new_service,
            old_date=data["old_date"],
        )
    await state.clear()
    await call.message.edit_text(
        f"{USER['booking_changed']}\nКогда: {format_booking_payload(booking.date if booking else {**data['date'], 'time': selected_time})}"
    )
    await call.answer()


@user_router.callback_query(F.data == "delete")
async def start_delete_booking(call: CallbackQuery, state: FSMContext) -> None:
    if await select_master_by_telegram_id(call.from_user.id) is not None:
        await call.answer(USER["masters_cannot_book"], show_alert=True)
        return

    bookings = await select_client_upcoming_bookings(call.from_user.id)
    if not bookings:
        await call.answer(USER["no_client_bookings"], show_alert=True)
        return

    masters = {master.id: master for master in await select_all_masters() or []}
    services = {service.id: service for service in await select_all_services()}

    await state.clear()
    await call.message.edit_text(
        USER["choose_delete_booking"],
        reply_markup=await kb_builder.client_bookings_keyboard_builder(bookings, "delete_booking", masters, services),
    )
    await call.answer()


@user_router.callback_query(F.data.startswith("delete_booking_"))
async def confirm_delete_booking(call: CallbackQuery, state: FSMContext) -> None:
    booking_id = int(call.data.split("_")[2])
    booking = await select_booking(booking_id)
    if booking is None or booking.client_telegram_id != call.from_user.id:
        await call.answer(USER["no_client_bookings"], show_alert=True)
        return

    deleted_booking = await delete_booking(booking_id)
    master = await select_master(booking.master_id)
    service = await select_service(booking.service_id)
    if deleted_booking is not None:
        await notify_booking_deleted(
            bot=call.message.bot,
            booking=deleted_booking,
            master_name=master.name if master else str(booking.master_id),
            master_telegram_id=master.telegram_id if master else None,
            service_name=service.name if service else str(booking.service_id),
        )
    await state.clear()
    await call.message.edit_text(USER["booking_deleted"])
    await call.answer()


@user_router.callback_query(F.data == "master")
async def button_master_process(call: CallbackQuery, state: FSMContext) -> None:
    if await select_master_by_telegram_id(call.from_user.id) is not None:
        await call.answer(USER["masters_cannot_book"], show_alert=True)
        return

    masters_markup = await kb_builder.masters_keyboard_builder()
    if not masters_markup.inline_keyboard:
        await call.answer(USER["no_masters"], show_alert=True)
        return

    await call.message.edit_text(text=USER["master"], reply_markup=masters_markup)
    await state.set_state(AddBookingFSM.master)
    await call.answer()


@user_router.callback_query(AddBookingFSM.master, F.data.startswith("master_"))
async def button_choose_master_process(call: CallbackQuery, state: FSMContext) -> None:
    master_id = int(call.data.split("_")[1])
    services = await select_services_by_master(master_id)
    if not services:
        await call.answer(USER["no_services"], show_alert=True)
        return

    await state.update_data(master_id=master_id)
    await state.set_state(AddBookingFSM.service)
    await call.message.edit_text(
        text=USER["service"],
        reply_markup=await kb_builder.services_keyboard_builder(master_id),
    )
    await call.answer()


@user_router.callback_query(AddBookingFSM.service, F.data.startswith("service_"))
async def button_choose_service_process(call: CallbackQuery, state: FSMContext) -> None:
    service_id = int(call.data.split("_")[1])
    data = await state.get_data()
    master_id = data["master_id"]

    await state.update_data(service_id=service_id)
    await state.set_state(AddBookingFSM.date)
    await call.message.edit_text(
        text=USER["date"],
        reply_markup=await kb_builder.date_keyboard_builder(master_id),
    )
    await call.answer()


@user_router.callback_query(AddBookingFSM.date, F.data.startswith("date_"))
async def button_choose_date_process(call: CallbackQuery, state: FSMContext) -> None:
    payload = parse_iso_date(call.data.split("_", 1)[1])
    data = await state.get_data()
    master_id = data["master_id"]
    time_markup, available_slots = await kb_builder.time_keyboard_builder(master_id, payload)

    if available_slots == 0:
        await call.answer(USER["no_times"], show_alert=True)
        return

    await state.update_data(date=payload)
    await state.set_state(AddBookingFSM.time)
    await call.message.edit_text(
        text=f"{USER['time']}\nДата: {format_date_payload(payload)}",
        reply_markup=time_markup,
    )
    await call.answer()


@user_router.callback_query(AddBookingFSM.time, F.data.startswith("time_"))
async def button_choose_time_process(call: CallbackQuery, state: FSMContext) -> None:
    selected_time = call.data.split("_", 1)[1]
    await state.update_data(time=selected_time)
    await state.set_state(AddBookingFSM.phone)
    await call.message.edit_text(text=USER["phone"])
    await call.answer()


@user_router.message(AddBookingFSM.phone)
async def get_phone_process(message: Message, state: FSMContext) -> None:
    phone = (message.text or "").strip()
    if len(phone) < 6:
        await message.answer("Похоже, номер слишком короткий. Отправьте номер еще раз.")
        return

    await state.update_data(phone=phone)
    data = await state.get_data()
    master = await select_master(data["master_id"])
    service = await select_service(data["service_id"])

    summary = (
        f"{USER['confirm']}\n"
        f"Мастер: {master.name if master else data['master_id']}\n"
        f"Услуга: {service.name if service else data['service_id']}\n"
        f"Дата: {format_date_payload(data['date'])}\n"
        f"Время: {data['time']}\n"
        f"Телефон: {data['phone']}"
    )
    await state.set_state(AddBookingFSM.confirm)
    await message.answer(summary, reply_markup=confirm_keyboard)


@user_router.callback_query(AddBookingFSM.confirm, F.data == "confirm_booking")
async def confirm_booking_process(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    booking = await insert_booking(
        client_telegram_id=call.from_user.id,
        phone=data["phone"],
        master_id=data["master_id"],
        service_id=data["service_id"],
        booking_date={
            **data["date"],
            "time": data["time"],
            "client_username": call.from_user.username or "",
        },
    )
    await confirm_booking(booking.id)
    saved_booking = await select_booking(booking.id)
    master = await select_master(data["master_id"])
    service = await select_service(data["service_id"])

    await notify_new_booking(
        call.message.bot,
        saved_booking or booking,
        master_name=master.name if master else str(data["master_id"]),
        master_telegram_id=master.telegram_id if master else None,
        service_name=service.name if service else str(data["service_id"]),
    )

    await state.clear()
    await call.message.edit_text(
        f"{USER['saved']}\n"
        f"Номер записи: {saved_booking.id if saved_booking else booking.id}"
    )
    await call.answer()


@user_router.callback_query(AddBookingFSM.confirm, F.data == "cancel_booking")
async def cancel_booking_process(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.message.edit_text(USER["cancelled"])
    await call.answer()


async def notify_new_booking(bot, booking, master_name: str, master_telegram_id: int | None, service_name: str) -> None:
    text = (
        "Новая запись\n"
        f"Мастер: {master_name}\n"
        f"Услуга: {service_name}\n"
        f"Когда: {format_booking_payload(booking.date)}\n"
        f"Телефон: {booking.phone}\n"
        f"Юзер клиента: {format_client_contact(booking)}\n"
        f"Клиент TG ID: {booking.client_telegram_id}"
    )

    for admin_id in settings.bot.ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            logger.exception("Не удалось отправить уведомление админу %s", admin_id)

    if master_telegram_id:
        try:
            await bot.send_message(master_telegram_id, text)
        except Exception:
            logger.exception("Не удалось отправить уведомление мастеру %s", master_telegram_id)


async def notify_booking_changed(bot, booking, old_master, new_master, old_service, new_service, old_date: dict) -> None:
    old_master_name = old_master.name if old_master else str(booking.master_id)
    new_master_name = new_master.name if new_master else str(booking.master_id)
    old_service_name = old_service.name if old_service else str(booking.service_id)
    new_service_name = new_service.name if new_service else str(booking.service_id)

    admin_text = (
        "Запись изменена\n"
        f"Было: {old_master_name} / {old_service_name} / {format_booking_payload(old_date)}\n"
        f"Стало: {new_master_name} / {new_service_name} / {format_booking_payload(booking.date)}\n"
        f"Телефон: {booking.phone}\n"
        f"Юзер клиента: {format_client_contact(booking)}\n"
        f"Клиент TG ID: {booking.client_telegram_id}"
    )

    for admin_id in settings.bot.ADMIN_IDS:
        try:
            await bot.send_message(admin_id, admin_text)
        except Exception:
            logger.exception("Не удалось отправить уведомление админу %s", admin_id)

    if old_master and old_master.telegram_id == (new_master.telegram_id if new_master else None):
        try:
            await bot.send_message(old_master.telegram_id, admin_text)
        except Exception:
            logger.exception("Не удалось отправить уведомление мастеру %s", old_master.telegram_id)
    else:
        if old_master:
            try:
                await bot.send_message(
                    old_master.telegram_id,
                    (
                        "Запись перенесена к другому мастеру\n"
                        f"Было у вас: {old_service_name} / {format_booking_payload(old_date)}\n"
                        f"Теперь у мастера: {new_master_name}"
                    ),
                )
            except Exception:
                logger.exception("Не удалось отправить уведомление старому мастеру %s", old_master.telegram_id)
        if new_master:
            try:
                await bot.send_message(
                    new_master.telegram_id,
                    (
                        "Запись изменена и назначена вам\n"
                        f"Услуга: {new_service_name}\n"
                        f"Когда: {format_booking_payload(booking.date)}\n"
                        f"Телефон: {booking.phone}\n"
                        f"Юзер клиента: {format_client_contact(booking)}\n"
                        f"Клиент TG ID: {booking.client_telegram_id}"
                    ),
                )
            except Exception:
                logger.exception("Не удалось отправить уведомление новому мастеру %s", new_master.telegram_id)


async def notify_booking_deleted(bot, booking, master_name: str, master_telegram_id: int | None, service_name: str) -> None:
    text = (
        "Запись удалена\n"
        f"Мастер: {master_name}\n"
        f"Услуга: {service_name}\n"
        f"Когда: {format_booking_payload(booking.date)}\n"
        f"Телефон: {booking.phone}\n"
        f"Юзер клиента: {format_client_contact(booking)}\n"
        f"Клиент TG ID: {booking.client_telegram_id}"
    )

    for admin_id in settings.bot.ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            logger.exception("Не удалось отправить уведомление админу %s", admin_id)

    if master_telegram_id:
        try:
            await bot.send_message(master_telegram_id, text)
        except Exception:
            logger.exception("Не удалось отправить уведомление мастеру %s", master_telegram_id)


async def build_bookings_text_for_admin() -> str:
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


async def build_bookings_text_for_master(master_id: int) -> str:
    bookings = await select_upcoming_bookings(master_id=master_id)
    if not bookings:
        return ADMIN["no_bookings"]

    services = {service.id: service for service in await select_all_services()}
    master = await select_master(master_id)
    master_name = master.name if master else str(master_id)

    lines = [ADMIN["bookings_header_master"]]
    for booking in bookings:
        service_name = services.get(booking.service_id).name if services.get(booking.service_id) else str(booking.service_id)
        lines.append(format_booking_report_line(booking, master_name, service_name))

    return "\n\n".join(lines)

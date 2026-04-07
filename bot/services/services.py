from datetime import date, datetime, timedelta

from bot.config.config import settings


async def get_id_by_split(data: str) -> int | None:
    result = data.split("_")
    found_id: int | None = None

    for item in result:
        if item.isdigit():
            found_id = int(item)

    return found_id


def build_date_payload(value: date) -> dict:
    return {
        "year": value.year,
        "month": value.month,
        "day": value.day,
    }


def format_date_payload(payload: dict) -> str:
    return f"{payload['day']:02d}.{payload['month']:02d}.{payload['year']}"


def format_booking_payload(payload: dict) -> str:
    date_part = format_date_payload(payload)
    time_part = payload.get("time", "--:--")
    return f"{date_part} {time_part}"


def parse_iso_date(raw_value: str) -> dict:
    parsed = datetime.strptime(raw_value, "%Y-%m-%d").date()
    return build_date_payload(parsed)


def booking_datetime_from_payload(payload: dict) -> datetime:
    time_value = payload.get("time", "00:00")
    return datetime(
        payload["year"],
        payload["month"],
        payload["day"],
        int(time_value.split(":")[0]),
        int(time_value.split(":")[1]),
    )


def is_admin(user_id: int) -> bool:
    return user_id in settings.bot.ADMIN_IDS


def booking_reminder_windows() -> tuple[timedelta, timedelta]:
    return timedelta(hours=24), timedelta(hours=1)


def format_booking_report_line(booking, master_name: str, service_name: str) -> str:
    return (
        f"Запись #{booking.id}\n"
        f"Мастер: {master_name}\n"
        f"Услуга: {service_name}\n"
        f"Когда: {format_booking_payload(booking.date)}\n"
        f"Телефон: {booking.phone}\n"
        f"Клиент TG ID: {booking.client_telegram_id}"
    )


def format_client_contact(booking) -> str:
    username = booking.date.get("client_username")
    if username:
        if not username.startswith("@"):
            username = f"@{username}"
        return username

    return f"tg://user?id={booking.client_telegram_id}"

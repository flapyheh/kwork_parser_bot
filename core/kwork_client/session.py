from bot.db.query.orm import select_latest_kwork_session


async def get_session_payload(user_id: int) -> dict | None:
    row = await select_latest_kwork_session(user_id)
    if row is None or not row.is_valid:
        return None
    return row.cookies_json or None

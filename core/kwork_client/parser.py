from datetime import datetime

from bot.db.query.orm import insert_order_if_new, select_latest_valid_kwork_session
from core.kwork_client.client import KworkClient


async def parse_new_orders(user_id: int | None = None) -> list:
    client = KworkClient()
    cookies_json = None
    if not client.use_mock_source:
        if user_id is None:
            return []
        session_row = await select_latest_valid_kwork_session(user_id)
        if session_row is None:
            return []
        cookies_json = session_row.cookies_json

    raw_orders = await client.fetch_orders(cookies_json)
    saved_orders = []
    seen_external_ids: set[str] = set()
    for item in raw_orders:
        external_id = str(item.get("external_id") or "").strip()
        if not external_id or external_id in seen_external_ids:
            continue
        seen_external_ids.add(external_id)

        published_at = None
        if item.get("published_at"):
            try:
                published_at = datetime.fromisoformat(item["published_at"])
            except Exception:
                published_at = None
        order = await insert_order_if_new(
            external_id=external_id,
            title=item.get("title", ""),
            description=item.get("description", ""),
            budget=item.get("budget", ""),
            category=item.get("category", ""),
            url=item.get("url", ""),
            published_at=published_at,
            raw_payload=item,
        )
        if order is not None:
            saved_orders.append(order)
    return saved_orders

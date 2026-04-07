import logging
import re

from bot.db.models import OrdersORM, RepliesORM
from bot.db.query.orm import select_latest_valid_kwork_session
from core.kwork_client.client import KworkClient

logger = logging.getLogger(__name__)


async def send_reply_to_kwork(order: OrdersORM, reply: RepliesORM, user_id: int | None = None) -> bool:
    session_row = await select_latest_valid_kwork_session(user_id)
    if session_row is None or not session_row.cookies_json:
        logger.warning("Cannot send Kwork reply: no valid Kwork session")
        return False

    client = KworkClient()
    offer_context = await client.fetch_offer_context(order.external_id, session_row.cookies_json)
    if offer_context is None:
        logger.warning("Cannot fetch Kwork offer context for project %s", order.external_id)
        return False

    result = await client.create_custom_offer(
        order.external_id,
        session_row.cookies_json,
        _prepare_reply_text(reply.text, offer_context),
        offer_name=_build_offer_name(order.title),
        price=_resolve_preferred_price(order, reply, offer_context),
        duration_days=_resolve_preferred_duration(order, reply, offer_context),
    )
    if not result.success:
        logger.warning("Kwork rejected reply for project %s: %s", order.external_id, result.message)
        return False
    return True


def _trim_to_boundary(text: str, max_length: int) -> str:
    if len(text) <= max_length:
        return text.strip()

    candidate = text[:max_length].rstrip()
    split_points = [
        candidate.rfind("\n\n"),
        candidate.rfind(". "),
        candidate.rfind("! "),
        candidate.rfind("? "),
        candidate.rfind("\n"),
        candidate.rfind("; "),
        candidate.rfind(", "),
        candidate.rfind(" "),
    ]
    best = max(split_points)
    if best >= int(max_length * 0.7):
        candidate = candidate[:best]
    return candidate.rstrip(" .,;:-").strip()


def _prepare_reply_text(text: str, context: dict) -> str:
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    cleaned = re.sub(r"`([^`]*)`", r"\1", cleaned)
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__([^_]+)__", r"\1", cleaned)
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*\*\s+", "- ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = "\n".join(line.rstrip() for line in cleaned.split("\n")).strip()

    if len(cleaned) < 150:
        fallback_tail = (
            "\n\nЕсли удобно, могу сразу предложить рабочую схему реализации, "
            "разбить задачу на этапы и быстро собрать первый вариант, чтобы проверить основную механику без лишней затяжки."
        )
        cleaned = f"{cleaned}{fallback_tail}".strip()

    max_length = int(context.get("comment_max_length") or 2000)
    return _trim_to_boundary(cleaned, max_length)


def _build_offer_name(order_title: str) -> str:
    cleaned = re.sub(r"\s+", " ", (order_title or "").strip())
    if not cleaned:
        cleaned = "Индивидуальное решение по проекту"
    return cleaned[:70].strip()


def _resolve_preferred_price(order: OrdersORM, reply: RepliesORM, context: dict) -> int | None:
    proposed_price = _extract_number(getattr(reply, "proposed_price", None))
    min_price = _extract_number(context.get("min_price"))
    max_price = _extract_number(context.get("max_price")) or _extract_number(context.get("price_limit"))

    candidate = proposed_price or _cheap_price_from_order_budget(order.budget) or max_price or min_price
    if candidate is None or candidate <= 0:
        return None

    if min_price and candidate < min_price:
        candidate = min_price
    if max_price and candidate > max_price:
        candidate = max_price
    return candidate


def _resolve_preferred_duration(order: OrdersORM, reply: RepliesORM, context: dict) -> int | None:
    values = [
        _extract_number(getattr(reply, "proposed_days", None)),
        _extract_number(order.raw_payload.get("max_days") if isinstance(order.raw_payload, dict) else None),
        _extract_number(context.get("max_days")),
    ]
    for value in values:
        if value and value > 0:
            return value
    return None


def _cheap_price_from_order_budget(value) -> int | None:
    budget = _extract_number(value)
    if not budget or budget <= 0:
        return None
    return max(500, int(budget * 0.25))


def _extract_number(value) -> int | None:
    if value in (None, "", False):
        return None
    match = re.search(r"\d+(?:[.,]\d+)?", str(value))
    if not match:
        return None
    return int(float(match.group(0).replace(",", ".")))

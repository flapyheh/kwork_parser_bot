import re

from core.ai.common import AITermCatalog, OrderTextTools
from core.ai.schemas import ReplyGenerationResult


class ReplyPricePolicy:
    @staticmethod
    def extract_number(value) -> int | None:
        if value in (None, "", False):
            return None
        match = re.search(r"\d+(?:[.,]\d+)?", str(value))
        if not match:
            return None
        return int(float(match.group(0).replace(",", ".")))

    @classmethod
    def cheap_price_from_budget(cls, order_payload: dict) -> int | None:
        budget = cls.extract_number(order_payload.get("budget"))
        if not budget or budget <= 0:
            return 700
        return max(700, int(budget * 0.2))


class ReplyDurationPolicy:
    @staticmethod
    def _extract_explicit_days(text: str) -> int | None:
        patterns = [
            r"(\d+)\s*(?:дн|дней|дня)",
            r"срок\s*[—:-]?\s*(\d+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return max(1, int(match.group(1)))
        return None

    @classmethod
    def slightly_shorter_days(cls, order_payload: dict) -> int:
        raw_payload = order_payload.get("raw_payload") if isinstance(order_payload.get("raw_payload"), dict) else {}
        explicit_max_days = ReplyPricePolicy.extract_number(raw_payload.get("max_days")) if isinstance(raw_payload, dict) else None
        order_text = OrderTextTools.order_text(order_payload, include_category=True, lower=True)
        explicit_in_text = cls._extract_explicit_days(order_text)
        source_days = explicit_max_days or explicit_in_text
        if source_days and source_days > 1:
            return max(1, source_days - 1)
        if source_days == 1:
            return 1

        complexity_score = 0
        if OrderTextTools.contains_any(order_text, AITermCatalog.TELEGRAM_TERMS):
            complexity_score += 1
        if OrderTextTools.contains_any(order_text, AITermCatalog.PARSER_TERMS):
            complexity_score += 2
        if OrderTextTools.contains_any(order_text, AITermCatalog.CRM_TERMS):
            complexity_score += 2
        if OrderTextTools.contains_any(order_text, AITermCatalog.AI_TERMS):
            complexity_score += 2
        if OrderTextTools.contains_any(order_text, AITermCatalog.PAYMENT_TERMS):
            complexity_score += 1
        if OrderTextTools.contains_any(order_text, AITermCatalog.DB_TERMS):
            complexity_score += 1

        budget = ReplyPricePolicy.extract_number(order_payload.get("budget")) or 0
        if budget >= 30000:
            complexity_score += 2
        elif budget >= 12000:
            complexity_score += 1

        if complexity_score <= 1:
            return 2
        if complexity_score <= 3:
            return 3
        if complexity_score <= 5:
            return 4
        if complexity_score <= 7:
            return 5
        return 7


async def generate_reply(order_payload: dict, style: str) -> ReplyGenerationResult:
    del style
    return ReplyGenerationResult(
        text="",
        proposed_price=ReplyPricePolicy.cheap_price_from_budget(order_payload),
        proposed_days=ReplyDurationPolicy.slightly_shorter_days(order_payload),
    )

import asyncio
import logging
import re

from bot.config.config import settings
from core.ai.common import AIProviderFactory, AITermCatalog, OrderTextTools
from core.ai.groq_client import GroqClient, GroqError, GroqRateLimitError
from core.ai.ollama import OllamaError
from core.ai.openai_client import OpenAIError
from core.ai.schemas import AIReviewResult

logger = logging.getLogger(__name__)


class FallbackOrderAnalyzer:
    TELEGRAM_MARKERS = AITermCatalog.TELEGRAM_TERMS
    MESSENGER_BOT_MARKERS = ["max", "макс", "discord", "slack", "whatsapp", "viber"]
    PYTHON_MARKERS = AITermCatalog.PYTHON_TERMS
    BACKEND_MARKERS = AITermCatalog.BACKEND_TERMS
    AUTOMATION_MARKERS = AITermCatalog.AUTOMATION_TERMS
    PARSER_MARKERS = AITermCatalog.PARSER_TERMS
    CRM_MARKERS = AITermCatalog.CRM_TERMS
    AI_MARKERS = AITermCatalog.AI_TERMS
    TARGET_MARKERS = AITermCatalog.TARGET_TERMS
    HARD_NEGATIVE_MARKERS = AITermCatalog.HARD_NEGATIVE_TERMS
    SOFT_NEGATIVE_MARKERS = AITermCatalog.SOFT_NEGATIVE_TERMS

    def analyze(self, order_payload: dict, settings_payload: dict) -> AIReviewResult:
        text = OrderTextTools.order_text(order_payload, include_category=True, lower=True)
        threshold = int(settings_payload.get("relevance_threshold", 70))

        reject_reason = self._hard_reject_reason(text)
        if reject_reason:
            return AIReviewResult(relevant=False, score=5, reason=reject_reason)

        score = 0

        if OrderTextTools.contains_any(text, ["telegram", "телеграм", "tg"]):
            score += 25
        if OrderTextTools.contains_any(text, ["bot", "бот", "aiogram", "telethon"]):
            score += 30
        if OrderTextTools.contains_any(text, ["max", "макс"]) and OrderTextTools.contains_any(text, ["bot", "бот"]):
            score += 15
        if OrderTextTools.contains_any(text, self.PYTHON_MARKERS):
            score += 20
        if OrderTextTools.contains_any(text, self.BACKEND_MARKERS):
            score += 18
        if OrderTextTools.contains_any(text, self.AUTOMATION_MARKERS):
            score += 14
        if OrderTextTools.contains_any(text, self.PARSER_MARKERS):
            score += 34
            if OrderTextTools.contains_any(text, self.PYTHON_MARKERS + self.BACKEND_MARKERS + ["csv", "excel", "таблиц", "файл", "выгруз"]):
                score += 14
        if OrderTextTools.contains_any(text, self.CRM_MARKERS):
            score += 18
        if OrderTextTools.contains_any(text, self.AI_MARKERS):
            score += 20
            if OrderTextTools.contains_any(text, self.PYTHON_MARKERS + self.BACKEND_MARKERS + self.TELEGRAM_MARKERS + ["api", "интеграц"]):
                score += 10

        if OrderTextTools.contains_any(text, self.HARD_NEGATIVE_MARKERS):
            score -= 50
        if OrderTextTools.contains_any(text, self.SOFT_NEGATIVE_MARKERS) and not OrderTextTools.contains_any(
            text,
            self.TELEGRAM_MARKERS + self.PARSER_MARKERS + self.PYTHON_MARKERS,
        ):
            score -= 25

        marker_groups = self._count_marker_groups(text)
        if marker_groups >= 3:
            score += 10
        elif marker_groups == 2:
            score += 6
        elif marker_groups == 0:
            score = 0

        score = max(0, min(score, 100))
        relevant = score >= threshold
        reason = (
            "Заказ похож на твой профиль: есть признаки Telegram, Python, backend, API, автоматизации, CRM, AI или парсинга."
            if relevant
            else "Заказ недостаточно похож на твой профиль по жёсткой технической эвристике."
        )
        return AIReviewResult(relevant=relevant, score=score, reason=reason)

    def _count_marker_groups(self, text: str) -> int:
        groups = [
            self.TELEGRAM_MARKERS + self.MESSENGER_BOT_MARKERS,
            self.PYTHON_MARKERS,
            self.BACKEND_MARKERS,
            self.AUTOMATION_MARKERS,
            self.PARSER_MARKERS,
        ]
        return sum(1 for group in groups if OrderTextTools.contains_any(text, group))

    def _hard_reject_reason(self, text: str) -> str | None:
        strong_context = OrderTextTools.contains_any(
            text,
            self.TELEGRAM_MARKERS + self.PYTHON_MARKERS + self.BACKEND_MARKERS + self.PARSER_MARKERS,
        )

        if OrderTextTools.contains_any(text, self.HARD_NEGATIVE_MARKERS) and not strong_context:
            return "Заказ относится к видео, монтажу, дизайну или маркетингу, а не к твоему техническому профилю."

        if OrderTextTools.contains_any(text, self.SOFT_NEGATIVE_MARKERS) and self._count_marker_groups(text) == 0:
            return "Заказ больше похож на сайт, верстку или no-code задачу, а не на твой основной профиль."

        if not OrderTextTools.contains_any(text, self.TARGET_MARKERS):
            return "В заказе нет явных признаков Telegram, Python, backend, API, автоматизации, CRM, AI или парсеров."

        if OrderTextTools.contains_any(text, ["канал", "youtube", "рилс", "shorts"]) and not OrderTextTools.contains_any(
            text,
            self.PYTHON_MARKERS + self.BACKEND_MARKERS + self.PARSER_MARKERS + ["бот", "bot", "telegram", "телеграм"],
        ):
            return "Заказ связан с контентом или продвижением, а не с разработкой."

        return None


class AnalyzerPromptBuilder:
    @staticmethod
    def build_main(order_payload: dict, settings_payload: dict) -> list[dict[str, str]]:
        payload = OrderTextTools.prepare_prompt_payload(
            order_payload,
            description_limit=1600,
            title_limit=200,
            budget_limit=50,
            category_limit=100,
            strip_urls=True,
        )
        threshold = int(settings_payload.get("relevance_threshold", settings.ai.relevance_threshold))
        content = (
            "Оцени релевантность заказа для Python-разработчика, который делает Telegram-ботов, backend, "
            "API-интеграции, автоматизацию, CRM-решения, AI-интеграции и парсеры. "
            f"Порог релевантности: {threshold}/100. "
            "Если задача относится к видео, монтажу, дизайну, маркетингу, SMM, копирайтингу или другому нетехническому профилю, "
            "она должна получить низкий score. "
            "Верни только JSON формата "
            '{"relevant": true, "score": 0, "reason": "краткая причина"}. '
            f"Заказ: {payload}"
        )
        return [
            {
                "role": "system",
                "content": (
                    "Отвечай только валидным JSON. Будь строгим и консервативным. "
                    "Отклоняй заказы, не связанные с Python, Telegram-ботами, backend, API, автоматизацией, CRM, AI или парсерами."
                ),
            },
            {"role": "user", "content": content},
        ]

    @staticmethod
    def build_compact(order_payload: dict, settings_payload: dict) -> list[dict[str, str]]:
        payload = OrderTextTools.prepare_prompt_payload(
            order_payload,
            description_limit=1600,
            title_limit=200,
            budget_limit=50,
            category_limit=100,
            strip_urls=True,
        )
        threshold = int(settings_payload.get("relevance_threshold", settings.ai.relevance_threshold))
        return [
            {
                "role": "system",
                "content": (
                    "Верни только JSON с ключами relevant, score, reason. "
                    "Будь строгим. Отклоняй видео, дизайн, маркетинг и нетехнические заказы."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Порог: {threshold}. "
                    "Целевые навыки: Python, Telegram-боты, backend, API, автоматизация, CRM, AI, парсеры. "
                    f"Заголовок: {payload.get('title', '')}. "
                    f"Описание: {payload.get('description', '')}. "
                    f"Бюджет: {payload.get('budget', '')}. "
                    f"Категория: {payload.get('category', '')}."
                ),
            },
        ]

    @staticmethod
    def build_minimal(order_payload: dict, settings_payload: dict) -> list[dict[str, str]]:
        payload = OrderTextTools.prepare_prompt_payload(
            order_payload,
            description_limit=280,
            title_limit=200,
            budget_limit=50,
            category_limit=100,
            strip_urls=True,
        )
        threshold = int(settings_payload.get("relevance_threshold", settings.ai.relevance_threshold))
        return [
            {
                "role": "system",
                "content": (
                    "Верни только JSON с ключами relevant, score, reason. "
                    "Целевые темы: Python, Telegram-боты, backend, API, автоматизация, CRM, AI, парсеры. "
                    "Отклоняй видео, дизайн, маркетинг и нерелевантные заказы."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Порог={threshold}. "
                    f"Заголовок={payload.get('title', '')}. "
                    f"Описание={payload.get('description', '')}."
                ),
            },
        ]

    @staticmethod
    def build_safe(order_payload: dict, settings_payload: dict) -> list[dict[str, str]]:
        payload = OrderTextTools.prepare_prompt_payload(
            order_payload,
            description_limit=180,
            title_limit=120,
            budget_limit=50,
            category_limit=100,
            strip_urls=True,
        )
        threshold = int(settings_payload.get("relevance_threshold", settings.ai.relevance_threshold))
        return [
            {
                "role": "system",
                "content": "Верни только JSON: relevant, score, reason.",
            },
            {
                "role": "user",
                "content": (
                    f"Порог={threshold}. "
                    "Релевантно только для Python, Telegram-ботов, backend, API, автоматизации, CRM, AI, парсеров. "
                    "Отклоняй видео, дизайн и маркетинг. "
                    f"Заголовок={payload.get('title', '')}. "
                    f"Описание={payload.get('description', '')}."
                ),
            },
        ]


class AIReviewPayloadNormalizer:
    @staticmethod
    def normalize(payload: dict, threshold: int) -> dict:
        normalized = dict(payload or {})
        relevant_value = normalized.get("relevant")
        score_value = normalized.get("score")

        if isinstance(relevant_value, bool):
            pass
        elif isinstance(relevant_value, (int, float)) and score_value in (None, "", False):
            normalized["score"] = int(relevant_value)
            normalized["relevant"] = int(relevant_value) >= threshold
        elif isinstance(relevant_value, str):
            lowered = relevant_value.strip().lower()
            if lowered in {"true", "yes", "1", "relevant", "релевантно"}:
                normalized["relevant"] = True
            elif lowered in {"false", "no", "0", "irrelevant", "нерелевантно"}:
                normalized["relevant"] = False
            elif re.fullmatch(r"\d+(?:\.\d+)?", lowered) and score_value in (None, "", False):
                numeric_score = int(float(lowered))
                normalized["score"] = numeric_score
                normalized["relevant"] = numeric_score >= threshold

        if normalized.get("score") in (None, "", False):
            if isinstance(normalized.get("relevant"), bool):
                normalized["score"] = 100 if normalized["relevant"] else 0
        else:
            try:
                normalized["score"] = int(float(normalized["score"]))
            except (TypeError, ValueError):
                normalized["score"] = 0

        if not isinstance(normalized.get("relevant"), bool):
            normalized["relevant"] = int(normalized.get("score") or 0) >= threshold

        reason = normalized.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            normalized["reason"] = "Модель не объяснила решение, итог рассчитан по нормализованной оценке."

        return normalized


class AIAnalyzerService:
    def __init__(self) -> None:
        self.fallback_analyzer = FallbackOrderAnalyzer()
        self.prompt_builder = AnalyzerPromptBuilder()
        self.payload_normalizer = AIReviewPayloadNormalizer()

    async def analyze_order(self, order_payload: dict, settings_payload: dict) -> AIReviewResult:
        threshold = int(settings_payload.get("relevance_threshold", settings.ai.relevance_threshold))
        precheck = self.fallback_analyzer.analyze(order_payload, settings_payload)

        if precheck.score < threshold:
            return precheck

        try:
            client = AIProviderFactory.create()
            if isinstance(client, GroqClient):
                review = await self._analyze_with_groq_wait(client, order_payload, settings_payload, threshold)
            else:
                review = await self._analyze_with_ai(
                    client,
                    self.prompt_builder.build_main(order_payload, settings_payload),
                    threshold,
                )

            if not review.relevant and precheck.score >= threshold + 10:
                return AIReviewResult(
                    relevant=True,
                    score=precheck.score,
                    reason="Жёсткий технический фильтр считает заказ релевантным, несмотря на сомнение модели.",
                )

            return review
        except ValueError as exc:
            logger.warning("%s. Using fallback analysis.", exc)
            return precheck
        except GroqError as exc:
            logger.warning("AI provider unavailable during analysis, using fallback: %s", exc)
            return precheck
        except GroqRateLimitError as exc:
            logger.info(
                "Groq is cooling down for %.2fs, waiting did not recover analysis, using fallback.",
                exc.retry_after_seconds or 0,
            )
            return precheck
        except (OllamaError, OpenAIError) as exc:
            logger.warning("AI provider unavailable during analysis, using fallback: %s", exc)
            return precheck
        except Exception:
            logger.exception("Failed to analyze order with AI provider '%s'", settings.ai.provider)
            return precheck

    async def _analyze_with_ai(self, client, messages: list[dict[str, str]], threshold: int) -> AIReviewResult:
        payload = await client.chat_json(
            messages,
            model=settings.ai.analysis_model_name or settings.ai.model_name,
            temperature=min(settings.ai.analysis_temperature, 0.1),
        )
        review = AIReviewResult.model_validate(self.payload_normalizer.normalize(payload, threshold))
        review.score = max(0, min(int(review.score), 100))
        review.relevant = review.score >= threshold
        if not review.reason.strip():
            review.reason = "Модель не объяснила решение, итог рассчитан по оценке релевантности."
        return review

    async def _analyze_with_groq_wait(
        self,
        client: GroqClient,
        order_payload: dict,
        settings_payload: dict,
        threshold: int,
    ) -> AIReviewResult:
        compact_messages = self.prompt_builder.build_compact(order_payload, settings_payload)
        minimal_messages = self.prompt_builder.build_minimal(order_payload, settings_payload)
        safe_messages = self.prompt_builder.build_safe(order_payload, settings_payload)
        current_messages = compact_messages

        while True:
            try:
                return await self._analyze_with_ai(client, current_messages, threshold)
            except GroqRateLimitError as exc:
                retry_after = max(1.0, float(exc.retry_after_seconds or 5.0))
                logger.info("Groq is cooling down for %.2fs, waiting before continuing analysis.", retry_after)
                await asyncio.sleep(retry_after)
                continue
            except GroqError as exc:
                message = str(exc)
                if ("HTTP 403" in message or "Forbidden" in message) and current_messages is compact_messages:
                    current_messages = minimal_messages
                    logger.info("Groq rejected the compact analysis prompt, retrying with a minimal prompt.")
                    continue
                if ("HTTP 403" in message or "Forbidden" in message) and current_messages is minimal_messages:
                    current_messages = safe_messages
                    logger.info("Groq rejected the minimal analysis prompt, retrying with a safe prompt.")
                    continue
                raise


async def analyze_order(order_payload: dict, settings_payload: dict) -> AIReviewResult:
    service = AIAnalyzerService()
    return await service.analyze_order(order_payload, settings_payload)

import re
from typing import Iterable

from bot.config.config import settings
from core.ai.groq_client import GroqClient
from core.ai.ollama import OllamaClient
from core.ai.openai_client import OpenAIClient


class AITermCatalog:
    OPENAI_PROVIDERS = {"openai", "chatgpt", "codex"}

    TELEGRAM_TERMS = ["telegram", "телеграм", "tg", "бот", "bot", "aiogram"]
    USERBOT_TERMS = ["telethon", "userbot", "юзербот", "клиентский api", "личк", "чат"]
    PARSER_TERMS = ["парсер", "parser", "scrap", "scraping", "selenium", "playwright", "beautifulsoup", "bs4"]
    API_TERMS = ["api", "интеграц", "webhook", "rest", "crm"]
    SHEETS_TERMS = ["таблиц", "google sheets", "spreadsheet", "sheet", "excel", "csv", "table", "яндекс"]
    CONTACT_TERMS = ["контакт", "контакты", "username", "телефон", "номер"]
    PAYMENT_TERMS = ["оплат", "payment", "invoice", "счет", "счёт", "касс", "эквайринг"]
    DOC_TERMS = ["документ", "pdf", "docx", "счет", "счёт", "шаблон", "акт", "договор"]
    DB_TERMS = ["база данных", "postgres", "mysql", "sqlite", "sql", "таблица", "хранилищ"]
    CRM_TERMS = ["crm", "amo", "amocrm", "битрикс", "bitrix", "hubspot", "salesforce", "лид", "воронк", "сделк"]
    AI_TERMS = ["ai", "ии", "llm", "gpt", "openai", "chatgpt", "gemini", "groq", "rag", "embeddings", "prompt", "нейросет", "модель"]
    PYTHON_TERMS = ["python", "fastapi", "django", "flask", "sqlalchemy", "asyncio"]
    BACKEND_TERMS = ["backend", "бекенд", "бэкенд", "api", "webhook", "json", "sql", "postgres", "mysql", "sqlite"]
    AUTOMATION_TERMS = ["автоматизац", "интеграц", "integration", "crm", "лид", "заяв", "payment", "invoice", "оплат", "счет", "счёт"]

    HARD_NEGATIVE_TERMS = [
        "игра",
        "игры",
        "game",
        "gamedev",
        "ue5",
        "unreal",
        "unreal engine",
        "unity",
        "локаци",
        "персонаж",
        "анимац",
        "арт",
        "арты",
        "текстур",
        "мультфильм",
        "meta rig",
        "мета риг",
        "metahuman",
        "видеомонтаж",
        "монтаж",
        "видео",
        "video",
        "shorts",
        "youtube",
        "ютуб",
        "tiktok",
        "тикток",
        "reels",
        "рилс",
        "сценарий для reels",
        "capcut",
        "premiere",
        "after effects",
        "моушн",
        "motion design",
        "дизайн",
        "designer",
        "figma",
        "photoshop",
        "illustrator",
        "баннер",
        "обложк",
        "логотип",
        "лого",
        "превью",
        "3d",
        "3д",
        "shader",
        "шейдер",
        "копирайтинг",
        "copywriting",
        "озвучк",
        "диктор",
        "smm",
        "seo",
        "таргет",
        "контекстная реклама",
    ]

    SOFT_NEGATIVE_TERMS = [
        "wordpress",
        "вордпресс",
        "figma to html",
        "лендинг",
        "landing page",
        "верстк",
        "tilda",
        "shopify",
    ]

    TARGET_TERMS = (
        TELEGRAM_TERMS
        + USERBOT_TERMS
        + PARSER_TERMS
        + API_TERMS
        + PAYMENT_TERMS
        + DOC_TERMS
        + DB_TERMS
        + CRM_TERMS
        + AI_TERMS
        + PYTHON_TERMS
        + BACKEND_TERMS
        + AUTOMATION_TERMS
    )


class OrderTextTools:
    @staticmethod
    def contains_any(text: str, variants: Iterable[str]) -> bool:
        return any(variant in text for variant in variants)

    @staticmethod
    def safe_text(value, *, limit: int = 3000, strip_urls: bool = False) -> str:
        text = "" if value is None else str(value)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if strip_urls:
            text = re.sub(r"https?://\S+", "", text)
        text = re.sub(r"[^\S\n]+", " ", text)
        text = re.sub(r"[\x00-\x08\x0B-\x1F\x7F]", "", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(text) > limit:
            text = text[:limit].rstrip() + "..."
        return text

    @classmethod
    def order_text(cls, order_payload: dict, *, include_category: bool = False, lower: bool = False) -> str:
        parts = [
            str(order_payload.get("title") or "").strip(),
            str(order_payload.get("description") or "").strip(),
        ]
        if include_category:
            parts.append(str(order_payload.get("category") or "").strip())
        text = "\n".join(part for part in parts if part).strip()
        return text.lower() if lower else text

    @classmethod
    def prepare_prompt_payload(
        cls,
        order_payload: dict,
        *,
        description_limit: int = 1600,
        title_limit: int = 300,
        budget_limit: int = 64,
        category_limit: int = 120,
        include_raw_summary: bool = False,
        include_extended_fields: bool = False,
        strip_urls: bool = False,
    ) -> dict:
        prepared = {
            "title": cls.safe_text(order_payload.get("title"), limit=title_limit, strip_urls=strip_urls),
            "description": cls.safe_text(order_payload.get("description"), limit=description_limit, strip_urls=strip_urls),
            "budget": cls.safe_text(order_payload.get("budget"), limit=budget_limit, strip_urls=strip_urls),
            "category": cls.safe_text(order_payload.get("category"), limit=category_limit, strip_urls=strip_urls),
        }

        if include_extended_fields:
            prepared.update(
                {
                    "external_id": cls.safe_text(order_payload.get("external_id"), limit=64, strip_urls=strip_urls),
                    "url": cls.safe_text(order_payload.get("url"), limit=300, strip_urls=strip_urls),
                    "published_at": cls.safe_text(order_payload.get("published_at"), limit=80, strip_urls=strip_urls),
                }
            )

        if include_raw_summary:
            raw_payload = order_payload.get("raw_payload")
            if isinstance(raw_payload, dict):
                raw_summary = {
                    "source": cls.safe_text(raw_payload.get("source"), limit=80, strip_urls=strip_urls),
                    "max_days": cls.safe_text(raw_payload.get("max_days"), limit=40, strip_urls=strip_urls),
                    "published_at": cls.safe_text(raw_payload.get("published_at"), limit=80, strip_urls=strip_urls),
                }
                raw_summary = {key: value for key, value in raw_summary.items() if value}
                if raw_summary:
                    prepared["raw_payload"] = raw_summary

        return {key: value for key, value in prepared.items() if value not in ("", None, {}, [])}


class AIProviderFactory:
    @staticmethod
    def create():
        provider = (settings.ai.provider or "").strip().lower()
        if provider == "ollama":
            return OllamaClient()
        if provider == "groq":
            return GroqClient()
        if provider in AITermCatalog.OPENAI_PROVIDERS:
            return OpenAIClient()
        raise ValueError(f"Unsupported AI provider: {settings.ai.provider}")

import asyncio
import logging

from aiogram.client.bot import Bot

from bot.config.config import settings
from bot.db.query.orm import (
    insert_ai_review,
    insert_reply,
    mark_order_processed,
    select_latest_valid_kwork_session,
    select_retryable_orders,
    select_settings_by_user,
    select_unprocessed_orders,
    select_user_by_telegram_id,
)
from bot.keyboard.keyboard_builder import KeyboardsBuilder
from bot.services.formatters import format_order_card
from core.ai.analyzer import analyze_order
from core.ai.generator import generate_reply
from core.kwork_client.parser import parse_new_orders

logger = logging.getLogger(__name__)
PROCESS_ORDERS_LOCK = asyncio.Lock()
MONITOR_HEARTBEAT_EVERY = 4


def _build_order_payload(order) -> dict:
    payload = dict(order.raw_payload or {})
    payload.setdefault("external_id", order.external_id)
    payload.setdefault("title", order.title)
    payload.setdefault("description", order.description)
    payload.setdefault("budget", order.budget)
    payload.setdefault("category", order.category)
    payload.setdefault("url", order.url)
    payload.setdefault("published_at", order.published_at.isoformat() if order.published_at else None)
    return payload


def _merge_pending_orders(*order_groups, allow_processed: bool = False) -> list:
    merged: dict[int, object] = {}
    for group in order_groups:
        for order in group or []:
            if getattr(order, "is_processed", False) and not allow_processed:
                continue
            merged[order.id] = order
    return list(merged.values())


async def process_orders_once(
    bot: Bot,
    source_user_id: int,
    *,
    admin_ids: list[int] | None = None,
    require_auto_mode: bool = False,
    retry_processed: bool = False,
) -> int:
    async with PROCESS_ORDERS_LOCK:
        kb_builder = KeyboardsBuilder()
        new_orders = await parse_new_orders(source_user_id)
        retryable_orders = []
        if retry_processed:
            retryable_orders = await select_retryable_orders(limit=settings.kwork.max_projects_per_poll * 3)
        pending_orders = _merge_pending_orders(
            new_orders,
            await select_unprocessed_orders(limit=settings.kwork.max_projects_per_poll * 5),
            retryable_orders,
            allow_processed=retry_processed,
        )
        max_ai_orders = max(1, int(settings.kwork.max_ai_orders_per_cycle))
        pending_orders = pending_orders[:max_ai_orders]
        logger.info(
            "Order pass prepared for user_id=%s: new_orders=%s, retryable_orders=%s, pending_orders=%s, max_ai_orders=%s",
            source_user_id,
            len(new_orders),
            len(retryable_orders),
            len(pending_orders),
            max_ai_orders,
        )

        processed_count = 0
        relevant_count = 0
        draft_count = 0
        for order in pending_orders:
            order_payload = _build_order_payload(order)
            for admin_id in admin_ids or settings.bot.ADMIN_IDS:
                try:
                    user = await select_user_by_telegram_id(admin_id)
                    if user is None:
                        continue

                    settings_row = await select_settings_by_user(user.id)
                    if settings_row is None:
                        continue
                    if require_auto_mode and not settings_row.auto_mode:
                        continue

                    review = await analyze_order(
                        order_payload,
                        {
                            "relevance_threshold": settings_row.relevance_threshold,
                            "categories": settings_row.categories,
                            "keywords": settings_row.keywords,
                            "stop_words": settings_row.stop_words,
                        },
                    )
                    await insert_ai_review(
                        order_id=order.id,
                        relevant=review.relevant,
                        score=review.score,
                        reason=review.reason,
                        model_name=settings.ai.analysis_model_name or settings.ai.model_name,
                    )
                    await mark_order_processed(order.id, review.relevant, review.score)
                    processed_count += 1

                    if not review.relevant:
                        continue

                    relevant_count += 1
                    reply = await generate_reply(order_payload, settings_row.reply_style)
                    reply_row = await insert_reply(
                        order.id,
                        "",
                        status="draft",
                        proposed_price=reply.proposed_price,
                        proposed_days=reply.proposed_days,
                    )
                    draft_count += 1
                    text = format_order_card(order, review.score, review.reason, reply_row)
                    markup = await kb_builder.reply_keyboard_builder(order.id, reply_row.id)
                    await bot.send_message(admin_id, text, reply_markup=markup)
                except Exception:
                    logger.exception("Failed to process order_id=%s for admin_id=%s", order.id, admin_id)

        logger.info(
            "Order pass finished for user_id=%s: processed=%s, relevant=%s, drafts_sent=%s",
            source_user_id,
            processed_count,
            relevant_count,
            draft_count,
        )
        return processed_count


async def run_startup_session_check(bot: Bot) -> None:
    for admin_id in settings.bot.ADMIN_IDS:
        try:
            user = await select_user_by_telegram_id(admin_id)
            if user is None:
                continue

            session_row = await select_latest_valid_kwork_session(user.id)
            if session_row is None:
                logger.info("Startup account check: no valid Kwork session for admin_id=%s", admin_id)
                continue

            processed = await process_orders_once(
                bot,
                user.id,
                admin_ids=[admin_id],
                require_auto_mode=False,
                retry_processed=True,
            )
            logger.info(
                "Startup account check completed for admin_id=%s, processed_orders=%s",
                admin_id,
                processed,
            )
        except Exception:
            logger.exception("Startup account check failed for admin_id=%s", admin_id)


async def monitor_orders_loop(bot: Bot) -> None:
    idle_cycles = 0
    while True:
        try:
            source_user_id = None
            idle_reason = "no eligible admin user"
            for admin_id in settings.bot.ADMIN_IDS:
                user = await select_user_by_telegram_id(admin_id)
                if user is None:
                    idle_reason = f"admin_id={admin_id} not found in users"
                    continue

                settings_row = await select_settings_by_user(user.id)
                if settings_row is None:
                    idle_reason = f"settings missing for admin_id={admin_id}"
                    continue
                if not settings_row.auto_mode:
                    idle_reason = f"auto_mode is disabled for admin_id={admin_id}"
                    continue

                session_row = await select_latest_valid_kwork_session(user.id)
                if session_row is None:
                    idle_reason = f"no valid Kwork session for admin_id={admin_id}"
                    continue

                source_user_id = user.id
                break

            if source_user_id is not None:
                idle_cycles = 0
                await process_orders_once(bot, source_user_id, require_auto_mode=True)
            else:
                idle_cycles += 1
                if idle_cycles == 1 or idle_cycles % MONITOR_HEARTBEAT_EVERY == 0:
                    logger.info("Monitor loop idle: %s", idle_reason)
        except Exception:
            logger.exception("Order monitoring loop failed")

        await asyncio.sleep(settings.kwork.poll_interval_seconds)

import asyncio
import logging

from aiogram.dispatcher.dispatcher import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from redis.asyncio import Redis

from bot.bot_module import bot
from bot.config.config import settings
from bot.db.query.orm import create_tables
from bot.handlers.auth import auth_router
from bot.handlers.common import common_router
from bot.handlers.orders import orders_router
from bot.handlers.settings import settings_router
from bot.services.notifier import monitor_orders_loop, run_startup_session_check

logger = logging.getLogger(__name__)


async def main() -> None:
    logger.info("Starting bot...")

    if settings.redis.redis_host and settings.redis.redis_port:
        redis = Redis(host=settings.redis.redis_host, port=settings.redis.redis_port)
        try:
            await redis.ping()
            storage = RedisStorage(redis=redis)
            logger.info("Using Redis storage")
        except Exception:
            logger.warning("Redis is unavailable, using MemoryStorage instead")
            storage = MemoryStorage()
    else:
        storage = MemoryStorage()

    dp = Dispatcher(storage=storage)
    await create_tables()

    dp.include_routers(common_router, auth_router, settings_router, orders_router)

    startup_check_task = asyncio.create_task(run_startup_session_check(bot))
    monitor_task = asyncio.create_task(monitor_orders_loop(bot))

    try:
        await dp.start_polling(bot, admin_ids=settings.bot.ADMIN_IDS)
    finally:
        startup_check_task.cancel()
        monitor_task.cancel()

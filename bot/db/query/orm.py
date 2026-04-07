from datetime import datetime, timedelta

from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from bot.db.database import Base, async_engine, session_factory
from bot.db.models import AiReviewsORM, KworkSessionORM, OrdersORM, RepliesORM, SettingsORM, UsersORM


def _column_ddl(column_sqlite: str, column_postgres: str, dialect: str) -> str:
    return column_postgres if dialect == "postgresql" else column_sqlite


SCHEMA_PATCHES: dict[str, dict[str, tuple[str, str]]] = {
    "users": {
        "telegram_id": (
            "INTEGER",
            "BIGINT",
        ),
        "username": (
            "VARCHAR",
            "VARCHAR",
        ),
        "is_active": (
            "BOOLEAN NOT NULL DEFAULT 1",
            "BOOLEAN NOT NULL DEFAULT TRUE",
        ),
        "created_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
    "settings": {
        "user_id": (
            "INTEGER",
            "INTEGER",
        ),
        "relevance_threshold": (
            "INTEGER NOT NULL DEFAULT 70",
            "INTEGER NOT NULL DEFAULT 70",
        ),
        "categories": (
            "JSON NOT NULL DEFAULT '[]'",
            "JSON NOT NULL DEFAULT '[]'::json",
        ),
        "keywords": (
            "JSON NOT NULL DEFAULT '[]'",
            "JSON NOT NULL DEFAULT '[]'::json",
        ),
        "stop_words": (
            "JSON NOT NULL DEFAULT '[]'",
            "JSON NOT NULL DEFAULT '[]'::json",
        ),
        "reply_style": (
            "VARCHAR NOT NULL DEFAULT 'informal'",
            "VARCHAR NOT NULL DEFAULT 'informal'",
        ),
        "auto_mode": (
            "BOOLEAN NOT NULL DEFAULT 0",
            "BOOLEAN NOT NULL DEFAULT FALSE",
        ),
        "created_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
    "kwork_sessions": {
        "user_id": (
            "INTEGER",
            "INTEGER",
        ),
        "cookies_json": (
            "JSON NOT NULL DEFAULT '{}'",
            "JSON NOT NULL DEFAULT '{}'::json",
        ),
        "login": (
            "VARCHAR",
            "VARCHAR",
        ),
        "password": (
            "VARCHAR",
            "VARCHAR",
        ),
        "is_valid": (
            "BOOLEAN NOT NULL DEFAULT 0",
            "BOOLEAN NOT NULL DEFAULT FALSE",
        ),
        "updated_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
    "orders": {
        "external_id": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "title": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "description": (
            "TEXT NOT NULL DEFAULT ''",
            "TEXT NOT NULL DEFAULT ''",
        ),
        "budget": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "category": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "url": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "published_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
        "raw_payload": (
            "JSON NOT NULL DEFAULT '{}'",
            "JSON NOT NULL DEFAULT '{}'::json",
        ),
        "is_processed": (
            "BOOLEAN NOT NULL DEFAULT 0",
            "BOOLEAN NOT NULL DEFAULT FALSE",
        ),
        "is_relevant": (
            "BOOLEAN",
            "BOOLEAN",
        ),
        "ai_score": (
            "INTEGER",
            "INTEGER",
        ),
        "created_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
    "ai_reviews": {
        "order_id": (
            "INTEGER",
            "INTEGER",
        ),
        "relevant": (
            "BOOLEAN NOT NULL DEFAULT 0",
            "BOOLEAN NOT NULL DEFAULT FALSE",
        ),
        "score": (
            "INTEGER NOT NULL DEFAULT 0",
            "INTEGER NOT NULL DEFAULT 0",
        ),
        "reason": (
            "TEXT NOT NULL DEFAULT ''",
            "TEXT NOT NULL DEFAULT ''",
        ),
        "model_name": (
            "VARCHAR NOT NULL DEFAULT ''",
            "VARCHAR NOT NULL DEFAULT ''",
        ),
        "created_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
    "replies": {
        "order_id": (
            "INTEGER",
            "INTEGER",
        ),
        "text": (
            "TEXT NOT NULL DEFAULT ''",
            "TEXT NOT NULL DEFAULT ''",
        ),
        "proposed_price": (
            "INTEGER",
            "INTEGER",
        ),
        "proposed_days": (
            "INTEGER",
            "INTEGER",
        ),
        "status": (
            "VARCHAR NOT NULL DEFAULT 'draft'",
            "VARCHAR NOT NULL DEFAULT 'draft'",
        ),
        "sent_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
        "created_at": (
            "DATETIME",
            "TIMESTAMP",
        ),
    },
}


async def _apply_schema_patches() -> None:
    async with async_engine.begin() as conn:
        if conn.dialect.name == "mysql":
            # For a fresh MySQL deployment, SQLAlchemy models create the schema correctly.
            # Legacy SQLite/Postgres patch DDL is intentionally skipped here to avoid dialect-specific
            # JSON/default syntax issues on shared MySQL hosting.
            return

        def get_existing_columns(sync_conn) -> dict[str, set[str]]:
            inspector = inspect(sync_conn)
            result: dict[str, set[str]] = {}
            for table_name in inspector.get_table_names():
                result[table_name] = {column["name"] for column in inspector.get_columns(table_name)}
            return result

        existing_columns = await conn.run_sync(get_existing_columns)
        dialect = conn.dialect.name

        for table_name, columns in SCHEMA_PATCHES.items():
            if table_name not in existing_columns:
                continue
            for column_name, ddl in columns.items():
                if column_name in existing_columns[table_name]:
                    continue
                sql_type = _column_ddl(ddl[0], ddl[1], dialect)
                await conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {sql_type}"))


async def create_tables() -> None:
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _apply_schema_patches()


async def upsert_user(telegram_id: int, username: str | None) -> UsersORM:
    async with session_factory() as session:
        result = await session.execute(select(UsersORM).where(UsersORM.telegram_id == telegram_id))
        user = result.scalars().first()
        if user is None:
            user = UsersORM(telegram_id=telegram_id, username=username)
            session.add(user)
            await session.flush()
            session.add(SettingsORM(user_id=user.id))
        else:
            user.username = username

        await session.commit()
        await session.refresh(user)
        return user


async def select_user_by_telegram_id(telegram_id: int) -> UsersORM | None:
    async with session_factory() as session:
        result = await session.execute(select(UsersORM).where(UsersORM.telegram_id == telegram_id))
        return result.scalars().first()


async def select_settings_by_user(user_id: int) -> SettingsORM | None:
    async with session_factory() as session:
        result = await session.execute(select(SettingsORM).where(SettingsORM.user_id == user_id))
        return result.scalars().first()


async def update_user_setting(user_id: int, field_name: str, value) -> None:
    async with session_factory() as session:
        await session.execute(
            update(SettingsORM)
            .where(SettingsORM.user_id == user_id)
            .values({field_name: value})
        )
        await session.commit()


async def save_kwork_cookies(
    user_id: int,
    cookies_json: dict | list,
    *,
    is_valid: bool = True,
) -> KworkSessionORM:
    async with session_factory() as session:
        result = await session.execute(select(KworkSessionORM).where(KworkSessionORM.user_id == user_id))
        session_row = result.scalars().first()
        if session_row is None:
            session_row = KworkSessionORM(user_id=user_id, cookies_json=cookies_json, is_valid=is_valid)
            session.add(session_row)
        else:
            session_row.cookies_json = cookies_json
            session_row.is_valid = is_valid
            session_row.updated_at = datetime.utcnow()

        await session.commit()
        await session.refresh(session_row)
        return session_row


async def save_kwork_credentials(
    user_id: int,
    login: str,
    password: str,
    *,
    is_valid: bool = False,
    cookies_json: dict | list | None = None,
) -> KworkSessionORM:
    async with session_factory() as session:
        result = await session.execute(select(KworkSessionORM).where(KworkSessionORM.user_id == user_id))
        session_row = result.scalars().first()
        if session_row is None:
            session_row = KworkSessionORM(
                user_id=user_id,
                cookies_json=cookies_json or {},
                login=login,
                password=password,
                is_valid=is_valid,
            )
            session.add(session_row)
        else:
            session_row.login = login
            session_row.password = password
            if cookies_json is not None:
                session_row.cookies_json = cookies_json
            session_row.is_valid = is_valid
            session_row.updated_at = datetime.utcnow()

        await session.commit()
        await session.refresh(session_row)
        return session_row


async def select_latest_kwork_session(user_id: int) -> KworkSessionORM | None:
    async with session_factory() as session:
        result = await session.execute(select(KworkSessionORM).where(KworkSessionORM.user_id == user_id))
        return result.scalars().first()


async def select_latest_valid_kwork_session(user_id: int | None = None) -> KworkSessionORM | None:
    async with session_factory() as session:
        query = select(KworkSessionORM).where(KworkSessionORM.is_valid.is_(True))
        if user_id is not None:
            query = query.where(KworkSessionORM.user_id == user_id)
        query = query.order_by(KworkSessionORM.updated_at.desc(), KworkSessionORM.id.desc())
        result = await session.execute(query)
        return result.scalars().first()


async def insert_order_if_new(
    external_id: str,
    title: str,
    description: str,
    budget: str,
    category: str,
    url: str,
    published_at: datetime | None,
    raw_payload: dict,
) -> OrdersORM | None:
    async with session_factory() as session:
        exists = await session.execute(select(OrdersORM).where(OrdersORM.external_id == external_id))
        existing_order = exists.scalars().first()
        if existing_order is not None:
            return None

        order = OrdersORM(
            external_id=external_id,
            title=title,
            description=description,
            budget=budget,
            category=category,
            url=url,
            published_at=published_at,
            raw_payload=raw_payload,
        )
        session.add(order)
        try:
            await session.commit()
            await session.refresh(order)
            return order
        except IntegrityError:
            await session.rollback()
            exists = await session.execute(select(OrdersORM).where(OrdersORM.external_id == external_id))
            if exists.scalars().first() is not None:
                return None
            raise


async def select_order(order_id: int) -> OrdersORM | None:
    async with session_factory() as session:
        return await session.get(OrdersORM, order_id)


async def select_recent_orders(limit: int = 20) -> list[OrdersORM]:
    async with session_factory() as session:
        result = await session.execute(select(OrdersORM).order_by(OrdersORM.created_at.desc()).limit(limit))
        return list(result.scalars().all())


async def select_unprocessed_orders(limit: int = 100) -> list[OrdersORM]:
    async with session_factory() as session:
        result = await session.execute(
            select(OrdersORM)
            .where(OrdersORM.is_processed.is_(False))
            .order_by(OrdersORM.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def select_retryable_orders(limit: int = 50) -> list[OrdersORM]:
    async with session_factory() as session:
        result = await session.execute(
            select(OrdersORM)
            .where(OrdersORM.is_processed.is_(True))
            .where(OrdersORM.is_relevant.is_(False))
            .where(~OrdersORM.replies.any())
            .order_by(OrdersORM.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def mark_order_processed(order_id: int, is_relevant: bool, ai_score: int) -> None:
    async with session_factory() as session:
        order = await session.get(OrdersORM, order_id)
        if order is None:
            return
        order.is_processed = True
        order.is_relevant = is_relevant
        order.ai_score = ai_score
        await session.commit()


async def insert_ai_review(order_id: int, relevant: bool, score: int, reason: str, model_name: str) -> AiReviewsORM:
    async with session_factory() as session:
        row = AiReviewsORM(
            order_id=order_id,
            relevant=relevant,
            score=score,
            reason=reason,
            model_name=model_name,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def insert_reply(
    order_id: int,
    text: str,
    status: str = "draft",
    proposed_price: int | None = None,
    proposed_days: int | None = None,
) -> RepliesORM:
    async with session_factory() as session:
        row = RepliesORM(
            order_id=order_id,
            text=text,
            status=status,
            proposed_price=proposed_price,
            proposed_days=proposed_days,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def select_reply(reply_id: int) -> RepliesORM | None:
    async with session_factory() as session:
        return await session.get(RepliesORM, reply_id)


async def select_latest_reply_by_order(order_id: int) -> RepliesORM | None:
    async with session_factory() as session:
        result = await session.execute(
            select(RepliesORM).where(RepliesORM.order_id == order_id).order_by(RepliesORM.created_at.desc())
        )
        return result.scalars().first()


async def update_reply_text(reply_id: int, text: str) -> RepliesORM | None:
    async with session_factory() as session:
        reply = await session.get(RepliesORM, reply_id)
        if reply is None:
            return None
        reply.text = text
        await session.commit()
        await session.refresh(reply)
        return reply


async def mark_reply_status(reply_id: int, status: str) -> RepliesORM | None:
    async with session_factory() as session:
        reply = await session.get(RepliesORM, reply_id)
        if reply is None:
            return None
        reply.status = status
        if status == "sent":
            reply.sent_at = datetime.utcnow()
        await session.commit()
        await session.refresh(reply)
        return reply


async def count_sent_replies_for_last_day() -> int:
    day_ago = datetime.utcnow() - timedelta(days=1)
    async with session_factory() as session:
        result = await session.execute(select(RepliesORM).where(RepliesORM.status == "sent", RepliesORM.created_at >= day_ago))
        return len(list(result.scalars().all()))

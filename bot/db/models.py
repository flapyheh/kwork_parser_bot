from datetime import datetime
from typing import Annotated

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bot.db.database import Base

intpk = Annotated[int, mapped_column(primary_key=True)]
created_at = Annotated[datetime, mapped_column(DateTime, default=datetime.utcnow)]


class UsersORM(Base):
    __tablename__ = "users"

    id: Mapped[intpk]
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[created_at]

    settings: Mapped["SettingsORM | None"] = relationship(back_populates="user", uselist=False)
    sessions: Mapped[list["KworkSessionORM"]] = relationship(back_populates="user")


class SettingsORM(Base):
    __tablename__ = "settings"

    id: Mapped[intpk]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    relevance_threshold: Mapped[int] = mapped_column(Integer, default=70)
    categories: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    stop_words: Mapped[list] = mapped_column(JSON, default=list)
    reply_style: Mapped[str] = mapped_column(String(32), default="informal")
    auto_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[created_at]

    user: Mapped[UsersORM] = relationship(back_populates="settings")


class KworkSessionORM(Base):
    __tablename__ = "kwork_sessions"

    id: Mapped[intpk]
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    cookies_json: Mapped[dict] = mapped_column(JSON, default=dict)
    login: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[created_at]

    user: Mapped[UsersORM] = relationship(back_populates="sessions")


class OrdersORM(Base):
    __tablename__ = "orders"

    id: Mapped[intpk]
    external_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    budget: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(255), default="")
    url: Mapped[str] = mapped_column(String(1024), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    raw_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    is_processed: Mapped[bool] = mapped_column(Boolean, default=False)
    is_relevant: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    ai_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[created_at]

    ai_reviews: Mapped[list["AiReviewsORM"]] = relationship(back_populates="order")
    replies: Mapped[list["RepliesORM"]] = relationship(back_populates="order")


class AiReviewsORM(Base):
    __tablename__ = "ai_reviews"

    id: Mapped[intpk]
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    relevant: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(Text, default="")
    model_name: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[created_at]

    order: Mapped[OrdersORM] = relationship(back_populates="ai_reviews")


class RepliesORM(Base):
    __tablename__ = "replies"

    id: Mapped[intpk]
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text, default="")
    proposed_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proposed_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[created_at]

    order: Mapped[OrdersORM] = relationship(back_populates="replies")

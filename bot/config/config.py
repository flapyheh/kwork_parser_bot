from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BotSettings(BaseSettings):
    BOT_TOKEN: Optional[str] = None
    ADMIN_IDS: List[int] = Field(default_factory=list)
    PORTFOLIO_URL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class RedisSettings(BaseSettings):
    redis_host: Optional[str] = None
    redis_port: Optional[int] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class DatabaseSettings(BaseSettings):
    db_driver: str = "sqlite"
    db_host: Optional[str] = None
    db_port: Optional[int] = None
    db_user: Optional[str] = None
    db_pass: Optional[str] = None
    db_name: str = "kwork_bot.db"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class LogSettings(BaseSettings):
    log_level: Optional[str] = "INFO"
    log_format: Optional[str] = "[%(asctime)s] %(levelname)s [%(name)s.%(funcName)s:%(lineno)d] %(message)s"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class AiSettings(BaseSettings):
    provider: str = "groq"
    api_key: Optional[str] = None
    model_name: str = "llama-3.1-8b-instant"
    analysis_model_name: Optional[str] = None
    reply_model_name: Optional[str] = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_base_url: str = "http://127.0.0.1:11434"
    request_timeout_seconds: int = 120
    groq_min_interval_seconds: float = 4.0
    analysis_temperature: float = 0.1
    reply_temperature: float = 0.1
    relevance_threshold: int = 70

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class KworkSettings(BaseSettings):
    base_url: str = "https://kwork.ru"
    login_path: str = "/login"
    projects_path: str = "/projects"
    poll_interval_seconds: int = 15
    use_mock_source: bool = False
    mock_orders_path: str = "data/mock_orders.json"
    max_projects_per_poll: int = 20
    max_ai_orders_per_cycle: int = 3
    max_replies_per_day: int = 20
    auto_send_replies: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="allow",
    )


class AppSettings(BaseSettings):
    bot: BotSettings = Field(default_factory=BotSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    ai: AiSettings = Field(default_factory=AiSettings)
    kwork: KworkSettings = Field(default_factory=KworkSettings)

    @property
    def database_url(self) -> str:
        driver = (self.db.db_driver or "sqlite").strip().lower()
        if (
            driver == "sqlite"
            and self.db.db_host
            and self.db.db_port
            and self.db.db_user
        ):
            driver = "postgres"

        if driver == "postgres":
            return (
                f"postgresql+asyncpg://{self.db.db_user}:{self.db.db_pass}"
                f"@{self.db.db_host}:{self.db.db_port}/{self.db.db_name}"
            )
        if driver == "mysql":
            return (
                f"mysql+aiomysql://{self.db.db_user}:{self.db.db_pass}"
                f"@{self.db.db_host}:{self.db.db_port}/{self.db.db_name}"
                "?charset=utf8mb4"
            )
        return f"sqlite+aiosqlite:///./{self.db.db_name}"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_nested_delimiter="__",
        env_ignore_empty=True,
        extra="ignore",
    )


settings = AppSettings()

"""Application configuration."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "postgresql+asyncpg://transly:transly@localhost:5432/transly"
    database_sync_url: str = "postgresql://transly:transly@localhost:5432/transly"

    valkey_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    storage_type: str = "local"
    storage_path: str = "./storage"

    secret_key: str = "change-me"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    log_level: str = "INFO"
    max_upload_size_mb: int = 100

    openrouter_api_key: str | None = None
    deepl_api_key: str | None = None


settings = Settings()

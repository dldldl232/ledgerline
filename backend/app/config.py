from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://crypto:crypto@localhost:5432/crypto"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    coingecko_base_url: str = "https://api.coingecko.com/api/v3"
    asset_id: str = "bitcoin"
    asset_symbol: str = "BTC-USD"
    cors_origins: str = "http://localhost:3000"
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 300
    import_max_attempts: int = 3
    import_queue_key: str = "ledgerline:import:queue"
    enable_scheduled_import: bool = True
    scheduled_import_hour_utc: int = 6
    scheduled_import_days: int = 365



@lru_cache
def get_settings() -> Settings:
    return Settings()

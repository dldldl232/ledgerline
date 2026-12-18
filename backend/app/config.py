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

    # Application rate limits (per client IP). Set any limit to 0 to disable that bucket.
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = 60
    rate_limit_explain_per_minute: int = 6
    rate_limit_import_per_minute: int = 3

    # OpenAI request budgets (app-level; separate from OpenAI dashboard $ limits).
    # Set to 0 to disable that window. Exhausted budget → deterministic fallback.
    openai_max_requests_per_day: int = 50
    openai_max_requests_per_month: int = 400


@lru_cache
def get_settings() -> Settings:
    return Settings()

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


@lru_cache
def get_settings() -> Settings:
    return Settings()

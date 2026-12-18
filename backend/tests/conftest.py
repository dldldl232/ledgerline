from __future__ import annotations

import os
from collections.abc import Generator
from datetime import date
from unittest.mock import patch

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Use in-memory SQLite for tests before app imports engine
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["REDIS_URL"] = "redis://localhost:6379/15"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import PricePoint  # noqa: E402


@pytest.fixture()
def fake_redis() -> Generator[fakeredis.FakeRedis, None, None]:
    client = fakeredis.FakeRedis(decode_responses=True)
    from app.services.limits import reset_memory_limits_for_tests

    reset_memory_limits_for_tests()
    with (
        patch("app.services.cache.redis_from_settings", return_value=client),
        patch("app.services.jobs.redis_from_settings", return_value=client),
        patch("app.services.limits.redis_from_settings", return_value=client),
        patch("app.services.redis_client.redis_from_settings", return_value=client),
        patch("app.services.redis_client.get_redis", return_value=client),
    ):
        yield client
    client.flushdb()
    reset_memory_limits_for_tests()


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(
    db_session: Session, fake_redis: fakeredis.FakeRedis
) -> Generator[TestClient, None, None]:
    del fake_redis  # ensure fixture is active for API tests
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def seed_prices(db_session: Session) -> list[PricePoint]:
    rows = [
        PricePoint(symbol="BTC-USD", price_date=date(2024, 1, 1), close_price=42000.0),
        PricePoint(symbol="BTC-USD", price_date=date(2024, 1, 2), close_price=43000.0),
        PricePoint(symbol="BTC-USD", price_date=date(2024, 1, 3), close_price=41000.0),
        PricePoint(symbol="BTC-USD", price_date=date(2024, 1, 10), close_price=45000.0),
    ]
    db_session.add_all(rows)
    db_session.commit()
    return rows

from __future__ import annotations

import os
from collections.abc import Generator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Use in-memory SQLite for tests before app imports engine
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import PricePoint  # noqa: E402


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
def client(db_session: Session) -> Generator[TestClient, None, None]:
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

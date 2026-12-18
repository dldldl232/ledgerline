from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.models import PricePoint
from app.services.limits import (
    check_api_rate_limit,
    consume_openai_request,
    reset_memory_limits_for_tests,
)


def test_api_rate_limit_blocks_excess_requests(fake_redis) -> None:
    reset_memory_limits_for_tests()
    settings = Settings(
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=2,
        rate_limit_explain_per_minute=10,
        rate_limit_import_per_minute=10,
    )
    assert check_api_rate_limit(ip="1.2.3.4", path="/api/prices", settings=settings) is None
    assert check_api_rate_limit(ip="1.2.3.4", path="/api/prices", settings=settings) is None
    limited = check_api_rate_limit(ip="1.2.3.4", path="/api/prices", settings=settings)
    assert limited is not None
    assert limited.allowed is False
    assert limited.limit == 2


def test_explain_rate_limit_is_stricter(fake_redis) -> None:
    reset_memory_limits_for_tests()
    settings = Settings(
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=100,
        rate_limit_explain_per_minute=1,
        rate_limit_import_per_minute=10,
    )
    assert (
        check_api_rate_limit(ip="9.9.9.9", path="/api/explain/stream", settings=settings)
        is None
    )
    limited = check_api_rate_limit(
        ip="9.9.9.9", path="/api/explain/stream", settings=settings
    )
    assert limited is not None
    assert limited.limit == 1


def test_openai_budget_blocks_after_limit(fake_redis) -> None:
    reset_memory_limits_for_tests()
    settings = Settings(
        openai_max_requests_per_day=2,
        openai_max_requests_per_month=100,
    )
    assert consume_openai_request(settings=settings).allowed is True
    assert consume_openai_request(settings=settings).allowed is True
    denied = consume_openai_request(settings=settings)
    assert denied.allowed is False


def test_explain_uses_fallback_when_budget_exhausted(
    client: TestClient, seed_prices: list[PricePoint], fake_redis
) -> None:
    settings = MagicMock()
    settings.openai_api_key = "sk-test"
    settings.openai_model = "gpt-4o-mini"
    settings.openai_max_requests_per_day = 1
    settings.openai_max_requests_per_month = 1

    # First consume() inside stream will succeed once; second request should fallback
    # without calling OpenAI. Force budget deny by patching consume.
    with (
        patch("app.services.explain.get_settings", return_value=settings),
        patch("app.main.explanation_source", return_value="openai"),
        patch(
            "app.services.explain.consume_openai_request",
            return_value=MagicMock(
                allowed=False, retry_after=3600, limit=1, remaining=0, reset_at=0
            ),
        ),
        patch("app.services.explain.httpx.AsyncClient") as http_client,
    ):
        with client.stream(
            "POST",
            "/api/explain/stream",
            json={"start": "2024-01-01", "end": "2024-01-10", "symbol": "BTC-USD"},
        ) as response:
            assert response.status_code == 200
            text = "".join(response.iter_text())

    assert "data:" in text
    assert "[DONE]" in text
    assert "BTC-USD" in text
    http_client.assert_not_called()


def test_http_429_when_rate_limited(client: TestClient, fake_redis) -> None:
    reset_memory_limits_for_tests()
    with patch(
        "app.main.check_api_rate_limit",
        return_value=MagicMock(
            allowed=False,
            limit=3,
            remaining=0,
            reset_at=1_700_000_000,
            retry_after=42,
        ),
    ):
        response = client.get("/api/prices")
    assert response.status_code == 429
    assert response.headers.get("retry-after") == "42"
    assert "Rate limit" in response.json()["detail"]

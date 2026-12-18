from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.models import PricePoint
from app.schemas import ImportResult


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_get_prices_date_filter(
    client: TestClient, seed_prices: list[PricePoint]
) -> None:
    response = client.get(
        "/api/prices",
        params={"start": "2024-01-02", "end": "2024-01-03", "symbol": "BTC-USD"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert body["points"][0]["date"] == "2024-01-02"
    assert body["points"][1]["price"] == 41000.0


def test_get_prices_rejects_inverted_range(
    client: TestClient, seed_prices: list[PricePoint]
) -> None:
    response = client.get(
        "/api/prices",
        params={"start": "2024-01-10", "end": "2024-01-01"},
    )
    assert response.status_code == 400


def test_get_price_stats(client: TestClient, seed_prices: list[PricePoint]) -> None:
    response = client.get("/api/prices/stats", params={"symbol": "BTC-USD"})
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 4
    assert body["min_price"] == 41000.0
    assert body["max_price"] == 45000.0
    assert body["first_price"] == 42000.0
    assert body["last_price"] == 45000.0


def test_import_endpoint_sync(client: TestClient) -> None:
    fake = ImportResult(
        symbol="BTC-USD",
        fetched=2,
        upserted=2,
        start=date(2024, 1, 1),
        end=date(2024, 1, 2),
    )
    with patch(
        "app.main.import_historical_prices", return_value=fake
    ) as mocked:
        response = client.post("/api/import?days=30&sync=true")
    assert response.status_code == 200
    assert response.json()["upserted"] == 2
    mocked.assert_called_once()


def test_import_endpoint_enqueues_job(client: TestClient, fake_redis) -> None:
    response = client.post("/api/import?days=30")
    assert response.status_code == 200
    body = response.json()
    assert "job_id" in body
    assert body["status"] == "pending"
    assert body["days"] == 30
    # Job id should be on the Redis queue
    queued = fake_redis.lrange("ledgerline:import:queue", 0, -1)
    assert body["job_id"] in queued

    status = client.get(f"/api/import/jobs/{body['job_id']}")
    assert status.status_code == 200
    assert status.json()["status"] == "pending"


def test_explain_stream_fallback(
    client: TestClient, seed_prices: list[PricePoint]
) -> None:
    with patch("app.services.explain.get_settings") as settings_mock:
        settings = MagicMock()
        settings.openai_api_key = None
        settings.openai_model = "gpt-4o-mini"
        settings_mock.return_value = settings

        with patch("app.main.explanation_source", return_value="fallback"):
            with client.stream(
                "POST",
                "/api/explain/stream",
                json={"start": "2024-01-01", "end": "2024-01-10", "symbol": "BTC-USD"},
            ) as response:
                assert response.status_code == 200
                assert response.headers.get("x-explanation-source") == "fallback"
                text = "".join(response.iter_text())

    assert "data:" in text
    assert "[DONE]" in text
    assert "BTC-USD" in text
    assert "trading advice" in text.lower() or "descriptive" in text.lower()

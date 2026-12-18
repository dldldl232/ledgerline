from __future__ import annotations

import json
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.models import PricePoint
from app.schemas import PricePointOut, SeriesStats
from app.services.explain import (
    SYSTEM_PROMPT,
    OpenAIUnavailableError,
    build_openai_payload,
    build_user_prompt,
    explanation_source,
    sample_points,
    stream_openai_explanation,
)


def _sample_stats() -> SeriesStats:
    return SeriesStats(
        symbol="BTC-USD",
        count=4,
        start=date(2024, 1, 1),
        end=date(2024, 1, 10),
        first_price=42000.0,
        last_price=45000.0,
        min_price=41000.0,
        max_price=45000.0,
        change_abs=3000.0,
        change_pct=7.142857,
    )


def _sample_points() -> list[PricePointOut]:
    return [
        PricePointOut(date=date(2024, 1, 1), price=42000.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 1, 2), price=43000.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 1, 3), price=41000.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 1, 10), price=45000.0, symbol="BTC-USD"),
    ]


def test_system_prompt_is_descriptive_only() -> None:
    lower = SYSTEM_PROMPT.lower()
    assert "trading recommendations" in lower or "buy/sell" in lower
    assert "descriptive" in lower
    assert "do not" in lower or "don't" in lower or "Do NOT" in SYSTEM_PROMPT


def test_build_openai_payload_uses_descriptive_system_prompt() -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key="sk-test",
        openai_model="gpt-4o-mini",
    )
    payload = build_openai_payload(
        stats=_sample_stats(), points=_sample_points(), settings=settings
    )
    assert payload["stream"] is True
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][0]["content"] == SYSTEM_PROMPT
    assert "trading" in SYSTEM_PROMPT.lower()
    user = payload["messages"][1]["content"]
    assert "2024-01-01" in user
    assert "BTC-USD" in user
    assert "descriptive" in user.lower()


def test_explanation_source_reflects_api_key() -> None:
    with_key = Settings(database_url="sqlite+pysqlite:///:memory:", openai_api_key="sk-x")
    without = Settings(database_url="sqlite+pysqlite:///:memory:", openai_api_key=None)
    assert explanation_source(with_key) == "openai"
    assert explanation_source(without) == "fallback"


@pytest.mark.asyncio
async def test_stream_openai_explanation_parses_sse_deltas() -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key="sk-test",
        openai_model="gpt-4o-mini",
    )
    sse_lines = [
        'data: {"choices":[{"delta":{"content":"Over the window "}}]}',
        'data: {"choices":[{"delta":{"content":"BTC-USD rose descriptively."}}]}',
        "data: [DONE]",
    ]

    class FakeResponse:
        status_code = 200

        async def aiter_lines(self):
            for line in sse_lines:
                yield line

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            return FakeResponse()

    source_out: list[str] = []
    with patch("app.services.explain.httpx.AsyncClient", FakeClient):
        chunks: list[str] = []
        async for chunk in stream_openai_explanation(
            stats=_sample_stats(),
            points=_sample_points(),
            settings=settings,
            require_openai=True,
            source_out=source_out,
        ):
            chunks.append(chunk)

    text = "".join(chunks)
    assert source_out == ["openai"]
    assert "Over the window " in text
    assert "BTC-USD rose descriptively." in text


@pytest.mark.asyncio
async def test_require_openai_fails_without_key() -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key=None,
    )
    with pytest.raises(OpenAIUnavailableError, match="OPENAI_API_KEY"):
        async for _ in stream_openai_explanation(
            stats=_sample_stats(),
            points=_sample_points(),
            settings=settings,
            require_openai=True,
        ):
            pass


@pytest.mark.asyncio
async def test_require_openai_fails_on_http_error_fallback() -> None:
    """Successful verify must not accept deterministic fallback after upstream errors."""
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key="sk-test",
        openai_model="gpt-4o-mini",
    )

    class FakeResponse:
        status_code = 500

        async def aread(self):
            return b"internal error"

        async def aiter_lines(self):
            if False:
                yield ""

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            return FakeResponse()

    with patch("app.services.explain.httpx.AsyncClient", FakeClient):
        with pytest.raises(OpenAIUnavailableError, match="HTTP 500"):
            async for _ in stream_openai_explanation(
                stats=_sample_stats(),
                points=_sample_points(),
                settings=settings,
                require_openai=True,
            ):
                pass


@pytest.mark.asyncio
async def test_http_error_without_require_uses_fallback() -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        openai_api_key="sk-test",
        openai_model="gpt-4o-mini",
    )

    class FakeResponse:
        status_code = 503

        async def aread(self):
            return b"unavailable"

        async def aiter_lines(self):
            if False:
                yield ""

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            return FakeResponse()

    source_out: list[str] = []
    with patch("app.services.explain.httpx.AsyncClient", FakeClient):
        chunks: list[str] = []
        async for chunk in stream_openai_explanation(
            stats=_sample_stats(),
            points=_sample_points(),
            settings=settings,
            source_out=source_out,
        ):
            chunks.append(chunk)

    assert source_out == ["fallback"]
    assert "BTC-USD" in "".join(chunks)


def test_explain_stream_sets_openai_source_header(
    client: TestClient, seed_prices: list[PricePoint]
) -> None:
    with patch("app.main.explanation_source", return_value="openai"):
        with patch(
            "app.main.stream_openai_explanation",
            return_value=_async_chunks(["Window open. ", "Descriptive only."]),
        ):
            with client.stream(
                "POST",
                "/api/explain/stream",
                json={"start": "2024-01-01", "end": "2024-01-10", "symbol": "BTC-USD"},
            ) as response:
                assert response.status_code == 200
                assert response.headers.get("x-explanation-source") == "openai"
                text = "".join(response.iter_text())

    assert "Window open." in text
    assert "[DONE]" in text


async def _async_chunks(parts: list[str]):
    for part in parts:
        yield part


def test_user_prompt_includes_date_window() -> None:
    prompt = build_user_prompt(_sample_stats(), sample_points(_sample_points()))
    assert "2024-01-01" in prompt
    assert "2024-01-10" in prompt
    assert "Write 2–4 short paragraphs of descriptive narration only." in prompt

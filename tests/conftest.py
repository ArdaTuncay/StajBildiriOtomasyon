from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from stajbot.collectors import base
from stajbot.collectors.http import HttpClient
from stajbot.config import HttpSettings
from stajbot.db import Database
from stajbot.models import Item, ItemType, RawItem


class FakeClock:
    """Gerçekten beklemeden zamanı ilerleten sahte saat + sleep."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def http(fake_clock: FakeClock) -> AsyncIterator[HttpClient]:
    client = HttpClient(
        HttpSettings(min_interval_seconds=2, max_attempts=3, backoff_base_seconds=1),
        sleep=fake_clock.sleep,
        clock=fake_clock,
    )
    yield client
    await client.aclose()


@pytest.fixture
async def db() -> AsyncIterator[Database]:
    database = Database("sqlite+aiosqlite:///:memory:")
    await database.create_all()
    yield database
    await database.dispose()


@pytest.fixture
def clean_registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Testlerde kaydedilen toplayıcılar gerçek kayıt defterini kirletmesin."""
    registry: dict[str, Any] = {}
    monkeypatch.setattr(base, "_REGISTRY", registry)
    return registry


@pytest.fixture
def make_item() -> Callable[..., Item]:
    counter = iter(range(1, 10_000))

    def _make(**overrides: Any) -> Item:
        n = next(counter)
        fields: dict[str, Any] = {
            "source": "test",
            "url": f"https://example.com/ilan/{n}",
            "title": f"Yazılım Stajyeri {n}",
            "company": "Örnek A.Ş.",
            "type": ItemType.INTERNSHIP,
            "fingerprint": f"fp-{n}",
            "cities": ["İstanbul"],
            "first_seen_at": datetime(2026, 11, 17, 9, 0, tzinfo=UTC),
            "last_seen_at": datetime(2026, 11, 17, 9, 0, tzinfo=UTC),
        }
        fields.update(overrides)
        return Item(**fields)

    return _make


@pytest.fixture
def make_raw() -> Callable[..., RawItem]:
    def _make(**overrides: Any) -> RawItem:
        fields: dict[str, Any] = {
            "source": "test",
            "url": "https://example.com/ilan/1",
            "title": "Yazılım Stajyeri",
        }
        fields.update(overrides)
        return RawItem(**fields)

    return _make

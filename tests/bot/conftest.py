from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from stajbot.config import AppConfig, CollectorSettings, EnvSettings, Settings
from stajbot.db import Database, repo
from stajbot.models import Item, UserPrefs

ADMIN_ID = 1


class FakeBot:
    """send_message çağrılarını kaydeder; `errors` kuyruğundaki istisnaları sırayla fırlatır."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.errors: list[Exception | None] = []
        self._next_id = 100

    async def send_message(self, **kwargs: Any) -> SimpleNamespace:
        if self.errors:
            exc = self.errors.pop(0)
            if exc is not None:
                raise exc
        self.sent.append(kwargs)
        self._next_id += 1
        return SimpleNamespace(message_id=self._next_id)


@pytest.fixture
def fake_bot() -> FakeBot:
    return FakeBot()


@pytest.fixture
def settings() -> Settings:
    env = EnvSettings(_env_file=None, admin_chat_id=ADMIN_ID, allowed_chat_ids="2,3")  # type: ignore[call-arg]
    app = AppConfig(
        default_cities=["İstanbul", "Ankara"],
        score_threshold=50,
        collectors={
            "lever": CollectorSettings(enabled=True),
            "greenhouse": CollectorSettings(enabled=True),
            "youthall": CollectorSettings(enabled=False),
        },
    )
    return Settings(env=env, app=app)


@pytest.fixture
def add_user(db: Database) -> Callable[..., Any]:
    async def _add(chat_id: int, **prefs: Any) -> UserPrefs:
        async with db.session() as s:
            return await repo.upsert_user(s, UserPrefs(chat_id=chat_id, **prefs))

    return _add


@pytest.fixture
def add_pending(db: Database, make_item: Callable[..., Item]) -> Callable[..., Any]:
    """Bir item kaydeder ve verilen kullanıcı için bekleyen gönderim oluşturur."""

    async def _add(chat_id: int, **item_fields: Any) -> Item:
        async with db.session() as s:
            item, _ = await repo.upsert_item(s, make_item(score=80, **item_fields))
            assert item.id is not None
            await repo.create_delivery(s, chat_id, item.id)
        return item

    return _add

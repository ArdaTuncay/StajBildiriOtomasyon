"""BaseCollector ve kayıt defteri testleri.

`DummyCollector`, yeni bir toplayıcının nasıl yazılacağını gösteren örnektir.
"""

import pytest
import respx

from stajbot.collectors.base import (
    BaseCollector,
    get_enabled_collectors,
    load_collector_modules,
    register_collector,
    registered_collectors,
)
from stajbot.collectors.http import HttpClient
from stajbot.config import AppConfig, CollectorSettings, EnvSettings, Settings
from stajbot.models import ItemType, RawItem


def _settings(collectors: dict[str, CollectorSettings]) -> Settings:
    return Settings(env=EnvSettings(_env_file=None), app=AppConfig(collectors=collectors))  # type: ignore[call-arg]


def _make_dummy():
    class DummyCollector(BaseCollector):
        name = "dummy"
        default_interval_minutes = 60

        async def fetch(self) -> list[RawItem]:
            data = await self.http.get_json("https://dummy.example/api/jobs")
            return [
                RawItem(
                    source=self.name,
                    external_id=str(job["id"]),
                    url=job["url"],
                    title=job["title"],
                    company=job.get("company"),
                    location_text=job.get("location"),
                    hint_type=ItemType.INTERNSHIP,
                )
                for job in data["jobs"]
            ]

    return DummyCollector


def test_register_and_enable(clean_registry, http: HttpClient):
    dummy = register_collector(_make_dummy())
    assert registered_collectors() == {"dummy": dummy}

    assert get_enabled_collectors(_settings({}), http) == []
    assert (
        get_enabled_collectors(_settings({"dummy": CollectorSettings(enabled=False)}), http) == []
    )

    [collector] = get_enabled_collectors(
        _settings({"dummy": CollectorSettings(enabled=True, options={"sayfa": 2})}), http
    )
    assert isinstance(collector, dummy)
    assert collector.interval_minutes == 60
    assert collector.options == {"sayfa": 2}


def test_interval_override(clean_registry, http: HttpClient):
    register_collector(_make_dummy())
    [collector] = get_enabled_collectors(
        _settings({"dummy": CollectorSettings(enabled=True, interval_minutes=15)}), http
    )
    assert collector.interval_minutes == 15


def test_rejects_duplicate_name_and_bad_names(clean_registry):
    register_collector(_make_dummy())

    class Other(BaseCollector):
        name = "dummy"

        async def fetch(self) -> list[RawItem]:
            return []

    with pytest.raises(ValueError, match="zaten"):
        register_collector(Other)

    class BadName(BaseCollector):
        name = "Kariyer.Net"

        async def fetch(self) -> list[RawItem]:
            return []

    with pytest.raises(ValueError, match="geçersiz"):
        register_collector(BadName)

    with pytest.raises(TypeError):
        register_collector(object)  # type: ignore[type-var]


@respx.mock
async def test_dummy_fetch(clean_registry, http: HttpClient):
    respx.get("https://dummy.example/robots.txt").respond(404)
    respx.get("https://dummy.example/api/jobs").respond(
        json={
            "jobs": [
                {
                    "id": 1,
                    "url": "https://dummy.example/1",
                    "title": "Backend Stajyeri",
                    "company": "Dummy",
                    "location": "İstanbul",
                }
            ]
        }
    )
    collector = _make_dummy()(http, CollectorSettings(enabled=True))
    [item] = await collector.fetch()
    assert item.title == "Backend Stajyeri"
    assert item.external_id == "1"
    assert item.hint_type is ItemType.INTERNSHIP


def test_load_collector_modules_imports_without_error():
    load_collector_modules()

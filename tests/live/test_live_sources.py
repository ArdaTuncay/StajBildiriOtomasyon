"""Canlı duman testi: etkin toplayıcılar gerçek sitelerde hâlâ çalışıyor mu?

Varsayılan olarak ÇALIŞMAZ (pyproject: -m "not live"). Elle:
    .venv\\Scripts\\python -m pytest -m live -v
CI'da haftalık ve elle tetiklenen ayrı iş akışı: .github/workflows/live.yml

Ne doğrulanır: fetch() istisna fırlatmaz (StructureError = site yapısı değişmiş) ve dönen
kayıtlar işleme hattından geçebilir. Sonuç sayısı DOĞRULANMAZ: sezon dışında 0 normaldir.
gmail_alerts kimlik bilgisi gerektirdiği için atlanır.
"""

from __future__ import annotations

import pytest

from stajbot.collectors.base import load_collector_modules, registered_collectors
from stajbot.collectors.http import HttpClient
from stajbot.config import PROJECT_ROOT, load_settings
from stajbot.models import RawItem
from stajbot.pipeline.run import Pipeline

SKIP = {"gmail_alerts"}

load_collector_modules()
_SETTINGS = load_settings(PROJECT_ROOT / "config.yaml", env_file=None)
ENABLED = sorted(
    name
    for name, cfg in _SETTINGS.app.collectors.items()
    if cfg.enabled and name in registered_collectors() and name not in SKIP
)


@pytest.mark.live
@pytest.mark.parametrize("name", ENABLED)
async def test_collector_live(name: str):
    cls = registered_collectors()[name]
    async with HttpClient(_SETTINGS.app.http) as http:
        items = await cls(http, _SETTINGS.collector(name)).fetch()
    assert isinstance(items, list)
    assert all(isinstance(i, RawItem) for i in items)
    pipeline = Pipeline()
    for raw in items:
        pipeline.enrich(raw)  # geçersiz kayıt varsa burada patlar
    print(f"\n{name}: {len(items)} kayıt")

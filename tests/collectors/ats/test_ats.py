import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import respx

from stajbot.collectors.ats.common import (
    CollectorError,
    CompanyEntry,
    is_turkey_location,
    load_companies,
    looks_like_internship,
    with_default_location,
)
from stajbot.collectors.ats.greenhouse import GreenhouseCollector
from stajbot.collectors.ats.lever import LeverCollector
from stajbot.collectors.http import HttpClient
from stajbot.config import DATA_DIR, CollectorSettings
from stajbot.models import ItemType
from stajbot.pipeline.run import Pipeline

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "ats"


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _companies_file(tmp_path: Path, content: str) -> CollectorSettings:
    path = tmp_path / "companies.yaml"
    path.write_text(content, encoding="utf-8")
    return CollectorSettings(enabled=True, options={"companies_file": str(path)})


# ------------------------------------------------------------------- common


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Software Engineering Intern"], True),
        (["Yazılım Stajyeri"], True),
        (["Game Developer", "Internship Program"], True),
        (["Backend Developer", "Intern"], True),
        (["Senior Backend Engineer", "Full-time"], False),
        (["International Sales"], False),
        ([None, ""], False),
    ],
)
def test_looks_like_internship(texts, expected):
    assert looks_like_internship(*texts) is expected


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Istanbul / Maslak"], True),
        (["Remote, Turkey"], True),
        (["Türkiye"], True),
        (["London, United Kingdom", "Ankara"], True),
        (["Bucharest"], False),
        (["Remote"], False),
        ([None], False),
    ],
)
def test_is_turkey_location(texts, expected):
    assert is_turkey_location(*texts) is expected


def test_with_default_location():
    c = CompanyEntry(slug="x", name="X", default_location="İstanbul")
    assert with_default_location("Full-time", c) == "Full-time / İstanbul"
    assert with_default_location(None, c) == "İstanbul"
    assert with_default_location("Ankara", c) == "Ankara"
    assert with_default_location("Full-time", CompanyEntry(slug="x", name="X")) == "Full-time"


def test_project_companies_file_is_valid():
    for ats in ("greenhouse", "lever"):
        entries = load_companies(ats, DATA_DIR / "companies.yaml")
        assert entries, f"{ats} listesi boş"
        slugs = [e.slug for e in entries]
        assert len(slugs) == len(set(slugs)), f"{ats}: tekrar eden slug"


# --------------------------------------------------------------- greenhouse


@respx.mock
async def test_greenhouse_filters_and_parses(http: HttpClient, tmp_path: Path):
    respx.get("https://boards-api.greenhouse.io/robots.txt").respond(404)
    respx.get("https://boards-api.greenhouse.io/v1/boards/ornek/jobs").respond(
        json=_fixture("greenhouse_jobs.json")
    )
    settings = _companies_file(tmp_path, "greenhouse:\n  - {slug: ornek, name: Örnek Games}\n")
    items = await GreenhouseCollector(http, settings).fetch()

    # 1001: TR staj ✓ · 1002: tam zamanlı ✗ · 1003: Londra ✗
    # 1004: departman "Internship" ama konum yalnızca "Remote" (ülke belirsiz) ✗
    assert [i.external_id for i in items] == ["1001"]
    item = items[0]
    assert item.source == "greenhouse:ornek"
    assert item.company == "Örnek Games"
    assert item.description == "Zorunlu stajını yapacak Python bilen öğrenciler."
    assert item.deadline is not None and item.deadline.tzinfo is not None
    assert item.hint_type is ItemType.INTERNSHIP

    enriched = Pipeline().enrich(item, datetime(2026, 11, 18, tzinfo=UTC))
    assert enriched.type is ItemType.INTERNSHIP
    assert enriched.cities == ["İstanbul"]
    assert enriched.is_mandatory_internship is True


@respx.mock
async def test_greenhouse_tr_only_keeps_remote(http: HttpClient, tmp_path: Path):
    respx.get("https://boards-api.greenhouse.io/robots.txt").respond(404)
    respx.get("https://boards-api.greenhouse.io/v1/boards/ornek/jobs").respond(
        json=_fixture("greenhouse_jobs.json")
    )
    settings = _companies_file(
        tmp_path, "greenhouse:\n  - {slug: ornek, name: Örnek, tr_only: true}\n"
    )
    items = await GreenhouseCollector(http, settings).fetch()
    # tr_only: konum filtresi yok → Londra ilanı da gelir (şirket beyanına güveniliyor)
    assert {i.external_id for i in items} == {"1001", "1003", "1004"}


@respx.mock
async def test_one_company_failure_does_not_stop_others(http: HttpClient, tmp_path: Path):
    respx.get("https://boards-api.greenhouse.io/robots.txt").respond(404)
    respx.get("https://boards-api.greenhouse.io/v1/boards/bozuk/jobs").respond(404)
    respx.get("https://boards-api.greenhouse.io/v1/boards/ornek/jobs").respond(
        json=_fixture("greenhouse_jobs.json")
    )
    settings = _companies_file(
        tmp_path,
        "greenhouse:\n  - {slug: bozuk, name: Bozuk}\n  - {slug: ornek, name: Örnek}\n",
    )
    items = await GreenhouseCollector(http, settings).fetch()
    assert len(items) == 1


@respx.mock
async def test_all_companies_failing_raises(http: HttpClient, tmp_path: Path):
    respx.get("https://boards-api.greenhouse.io/robots.txt").respond(404)
    respx.get("https://boards-api.greenhouse.io/v1/boards/bozuk/jobs").respond(404)
    settings = _companies_file(tmp_path, "greenhouse:\n  - {slug: bozuk, name: Bozuk}\n")
    with pytest.raises(CollectorError):
        await GreenhouseCollector(http, settings).fetch()


async def test_slow_company_times_out_others_continue(http: HttpClient, tmp_path: Path):
    from stajbot.collectors.ats.common import ATSCollector
    from stajbot.models import RawItem

    class Fake(ATSCollector):
        name = "fake_ats"
        ats = "greenhouse"

        async def fetch_company(self, company: CompanyEntry) -> list[RawItem]:
            if company.slug == "yavas":
                await asyncio.sleep(5)
            return [RawItem(source=company.slug, url="https://x.com/1", title="Intern")]

    settings = _companies_file(
        tmp_path, "greenhouse:\n  - {slug: yavas, name: Y}\n  - {slug: hizli, name: H}\n"
    )
    settings.options["company_timeout_seconds"] = 0.05
    items = await Fake(http, settings).fetch()
    assert [i.source for i in items] == ["hizli"]


# -------------------------------------------------------------------- lever


@respx.mock
async def test_lever_filters_and_parses(http: HttpClient, tmp_path: Path):
    respx.get("https://api.lever.co/robots.txt").respond(404)
    respx.get("https://api.lever.co/v0/postings/ornek").respond(
        json=_fixture("lever_postings.json")
    )
    settings = _companies_file(tmp_path, "lever:\n  - {slug: ornek, name: Örnek}\n")
    items = await LeverCollector(http, settings).fetch()

    # aaaa-1 TR staj ✓ · aaaa-2 satış ✗ · aaaa-3 Romanya ✗ · aaaa-4 ülke yok + konum bozuk ✗
    # aaaa-5 ülke alanı yok ama konum Ankara ✓
    assert [i.external_id for i in items] == ["aaaa-1", "aaaa-5"]
    first, second = items
    assert first.location_text == "Istanbul / Maslak (Hibrit)"
    assert first.posted_at is not None and first.posted_at.tzinfo is not None
    assert first.description is not None
    assert "Java veya Go" in first.description and "Haftada 3 gün" in first.description
    assert second.location_text == "Ankara (Remote)"

    pipeline = Pipeline()
    now = datetime(2026, 11, 18, tzinfo=UTC)
    e1 = pipeline.enrich(first, now)
    assert e1.type is ItemType.INTERNSHIP
    assert e1.cities == ["İstanbul"]
    assert e1.is_long_term is True
    e2 = pipeline.enrich(second, now)
    assert e2.cities == ["Ankara"]
    assert e2.work_mode.value == "remote"


@respx.mock
async def test_lever_default_location_for_tr_only(http: HttpClient, tmp_path: Path):
    respx.get("https://api.lever.co/robots.txt").respond(404)
    respx.get("https://api.lever.co/v0/postings/peak").respond(json=_fixture("lever_postings.json"))
    settings = _companies_file(
        tmp_path,
        "lever:\n  - {slug: peak, name: Peak, tr_only: true, default_location: İstanbul}\n",
    )
    items = await LeverCollector(http, settings).fetch()
    new_grad = next(i for i in items if i.external_id == "aaaa-4")
    assert new_grad.location_text == "Full-time / İstanbul (Ofisten)"
    assert new_grad.tags == ["new grad"]


@respx.mock
async def test_lever_eu_region(http: HttpClient, tmp_path: Path):
    respx.get("https://api.eu.lever.co/robots.txt").respond(404)
    route = respx.get("https://api.eu.lever.co/v0/postings/euco").respond(json=[])
    settings = _companies_file(tmp_path, "lever:\n  - {slug: euco, name: EU, region: eu}\n")
    assert await LeverCollector(http, settings).fetch() == []
    assert route.called

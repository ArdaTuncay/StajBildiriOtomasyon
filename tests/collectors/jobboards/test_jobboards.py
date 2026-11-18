import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from stajbot.collectors.http import HttpClient
from stajbot.collectors.jobboards import toptalent
from stajbot.collectors.jobboards.anbean import AnbeanCollector
from stajbot.collectors.jobboards.common import (
    TZ,
    StructureError,
    parse_tr_date,
    trailing_id,
)
from stajbot.collectors.jobboards.techcareer import TechcareerJobsCollector
from stajbot.collectors.jobboards.toptalent import ToptalentCollector
from stajbot.config import CollectorSettings
from stajbot.models import ItemType, WorkMode, utcnow
from stajbot.pipeline.run import Pipeline
from stajbot.scheduler import alert_on_empty

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "jobboards"
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)  # İstanbul 12:00


def _html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _local_date(dt: datetime):
    return dt.astimezone(TZ).date()


def _today():
    return utcnow().astimezone(TZ).date()


# ------------------------------------------------------------- tarih ayrıştırma


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("16.12.2026", (2026, 12, 16)),
        ("Son başvuru: 02/01/2027", (2027, 1, 2)),
        ("13 Kasım 2025", (2025, 11, 13)),
        ("20 Kasım", (2026, 11, 20)),          # bu yıl, gelecekte
        ("13 Kasım", (2027, 11, 13)),          # geçmiş gün → gelecek yıl (son başvuru)
        ("02 ŞUBAT", (2027, 2, 2)),
        ("Bugün", (2026, 11, 18)),
        ("yarın son gün", (2026, 11, 19)),
        ("Dün", (2026, 11, 17)),
        ("Son 11 Gün", (2026, 11, 29)),
        ("Son 1 Gün", (2026, 11, 19)),
        ("2 gün önce", (2026, 11, 16)),
        ("3 hafta önce", (2026, 10, 28)),
        ("1 ay önce", (2026, 10, 19)),
    ],
)  # fmt: skip
def test_parse_tr_date(text, expected):
    result = parse_tr_date(text, NOW)
    assert result is not None and result.tzinfo is not None
    assert _local_date(result).timetuple()[:3] == expected
    assert (result.astimezone(TZ).hour, result.astimezone(TZ).minute) == (23, 59)


def test_parse_tr_date_past_mode_and_invalid():
    # Yayın tarihi: gelecekteki gün geçen yıla atanır
    assert _local_date(parse_tr_date("20 Aralık", NOW, future=False)).year == 2025
    assert _local_date(parse_tr_date("10 Kasım", NOW, future=False)).year == 2026
    for bad in (None, "", "yakında", "31 Şubat 2026", "45.13.2026", "12 Smarch"):
        assert parse_tr_date(bad, NOW) is None


def test_trailing_id():
    assert trailing_id("https://toptalent.co/ilan-adi-121847") == "121847"
    assert trailing_id("https://x.com/a/b-12/") is None


def test_jobboards_do_not_alert_on_empty():
    for cls in (ToptalentCollector, TechcareerJobsCollector, AnbeanCollector):
        assert alert_on_empty(cls(None, CollectorSettings())) is False  # type: ignore[arg-type]


# -------------------------------------------------------------------- toptalent


def _robots(*hosts: str) -> None:
    for host in hosts:
        respx.get(f"https://{host}/robots.txt").respond(404)


@respx.mock
async def test_toptalent_parses_first_page(http: HttpClient):
    _robots("toptalent.co")
    respx.get(toptalent.LIST_URL).respond(200, text=_html("toptalent_staj.html"))
    search = respx.post(toptalent.SEARCH_URL)
    items = await ToptalentCollector(http).fetch()

    assert not search.called  # 3 < sayfa boyutu (9) → sonraki sayfa istenmez
    assert [i.title for i in items] == [
        "Future Hub Programı 2027",
        "Backend Yazılım Stajyeri & Java",
        "Business Development (Intern)",
    ]
    first = items[0]
    assert first.url == "https://toptalent.co/turkiye-is-bankasi-future-hub-programi-2027-121847"
    assert first.external_id == "121847"
    assert first.company == "Türkiye İş Bankası"
    assert first.location_text == "İstanbul Avrupa"
    assert first.hint_type is ItemType.INTERNSHIP
    assert _local_date(first.deadline) == _today() + timedelta(days=11)
    assert items[2].deadline is None  # rozet yok
    assert all(i.description is None for i in items)  # gri site: açıklama alınmaz


@respx.mock
async def test_toptalent_paginates_with_level_ids(http: HttpClient, monkeypatch):
    monkeypatch.setattr(toptalent, "PAGE_SIZE", 3)
    _robots("toptalent.co")
    respx.get(toptalent.LIST_URL).respond(200, text=_html("toptalent_staj.html"))
    search = respx.post(toptalent.SEARCH_URL).mock(
        side_effect=[
            httpx.Response(200, text=_html("toptalent_search_p2.html")),
            httpx.Response(200, text=""),
        ]
    )
    items = await ToptalentCollector(http).fetch()
    assert len(items) == 4 and items[-1].title == "Frontend Intern"
    assert search.call_count == 1  # 2. sayfada 1 kart (< 3) → durdu
    body = json.loads(search.calls[0].request.content)
    assert body["PageNumber"] == 2 and body["PositionLevelIds"] == [3, 5, 6]


@respx.mock
async def test_toptalent_structure_error(http: HttpClient):
    _robots("toptalent.co")
    respx.get(toptalent.LIST_URL).respond(200, text="<html><body>Bakımdayız</body></html>")
    with pytest.raises(StructureError):
        await ToptalentCollector(http).fetch()


def test_toptalent_level_ids_fallback():
    assert toptalent.parse_level_ids("<script>var x = 1;</script>") == toptalent.DEFAULT_LEVEL_IDS


# ------------------------------------------------------------------- techcareer

TC_URL = "https://www.techcareer.net/jobs/stajyer"


@respx.mock
async def test_techcareer_parses_and_stops_at_page_count(http: HttpClient):
    _robots("www.techcareer.net")
    route = respx.get(TC_URL).mock(
        side_effect=[
            httpx.Response(200, text=_html("techcareer_stajyer_p1.html")),
            httpx.Response(200, text=_html("techcareer_stajyer_p2.html")),
            # site, pageCount aşılınca 1. sayfayı tekrar döndürür → bu istek yapılmamalı
            httpx.Response(200, text=_html("techcareer_stajyer_p1.html")),
        ]
    )
    items = await TechcareerJobsCollector(http).fetch()
    assert route.call_count == 2
    assert [c.request.url.params["page"] for c in route.calls] == ["1", "2"]

    by_title = {i.title: i for i in items}
    assert set(by_title) == {
        "Bilgi İşlem Stajyeri ( Uzun Dönem)",
        "Yazılım Stajyeri",
        "Mobile Developer Intern",
    }  # devre dışı ilan atlandı
    bi = by_title["Bilgi İşlem Stajyeri ( Uzun Dönem)"]
    assert bi.source == "techcareer:jobs"
    assert (
        bi.url == "https://www.techcareer.net/jobs/detail/bilgi-islem-stajyeri-uzun-donem-4587697"
    )
    assert bi.external_id == "10001"
    assert bi.company == "Alliance Healthcare Yatırım Holding A.Ş."
    assert bi.location_text == "Sakarya / Türkiye / İş Yerinde"
    assert bi.tags == ["Bilgi İşlem Uzmanı"]
    assert by_title["Yazılım Stajyeri"].company == "Gizli Teknoloji Şirketi"  # gizli firma


@respx.mock
async def test_techcareer_structure_errors(http: HttpClient):
    _robots("www.techcareer.net")
    respx.get(TC_URL).respond(200, text="<html><body>no next data</body></html>")
    with pytest.raises(StructureError):
        await TechcareerJobsCollector(http).fetch()

    respx.get(TC_URL).respond(
        200, text='<script id="__NEXT_DATA__" type="application/json">{"props":{}}</script>'
    )
    with pytest.raises(StructureError):
        await TechcareerJobsCollector(http).fetch()


# ----------------------------------------------------------------------- anbean

AB_URL = "https://anbeankampus.co/ilanlar/staj-ilanlari/"


@respx.mock
async def test_anbean_skips_closed_and_stops_on_closed_page(http: HttpClient):
    _robots("anbeankampus.co")
    route = respx.get(AB_URL).mock(
        side_effect=[
            httpx.Response(200, text=_html("anbean_staj_p1.html")),
            httpx.Response(200, text=_html("anbean_staj_p2_closed.html")),
        ]
    )
    items = await AnbeanCollector(http).fetch()
    assert route.call_count == 2  # 2. sayfada açık ilan yok → 3. sayfa istenmez
    assert [i.title for i in items] == [
        "Vodafone Long Term Internship Program 2026",
        "Yazılım & Veri Stajyeri — İzmir",
    ]
    vf, acme = items
    assert vf.url == "https://anbeankampus.co/vodafone/vodafone-long-term-internship-program-2/"
    assert vf.company == "Vodafone Türkiye"
    assert vf.tags == ["Uzun Dönem Staj"]
    assert vf.description == "Tür: Uzun Dönem Staj"  # yalnızca kategori; alt başlık alınmaz
    assert all("Tanıtım" not in (i.description or "") for i in items)
    assert acme.company == "ACME & Co"
    d = _local_date(vf.deadline)
    assert (d.month, d.day) == (12, 5) and d >= _today()


@respx.mock
async def test_anbean_empty_first_page_is_structure_error(http: HttpClient):
    _robots("anbeankampus.co")
    respx.get(AB_URL).respond(200, text=_html("anbean_empty.html"))
    with pytest.raises(StructureError):
        await AnbeanCollector(http).fetch()


@respx.mock
async def test_anbean_all_closed_returns_empty(http: HttpClient):
    _robots("anbeankampus.co")
    route = respx.get(AB_URL).respond(200, text=_html("anbean_staj_p2_closed.html"))
    assert await AnbeanCollector(http).fetch() == []
    assert route.call_count == 1


# ---------------------------------------------------------- pipeline entegrasyonu


@respx.mock
async def test_jobboard_items_flow_through_pipeline(http: HttpClient):
    _robots("toptalent.co", "www.techcareer.net", "anbeankampus.co")
    respx.get(toptalent.LIST_URL).respond(200, text=_html("toptalent_staj.html"))
    respx.get(TC_URL).mock(
        side_effect=[
            httpx.Response(200, text=_html("techcareer_stajyer_p1.html")),
            httpx.Response(200, text=_html("techcareer_stajyer_p2.html")),
        ]
    )
    respx.get(AB_URL).mock(
        side_effect=[
            httpx.Response(200, text=_html("anbean_staj_p1.html")),
            httpx.Response(200, text=_html("anbean_staj_p2_closed.html")),
        ]
    )
    raws = [
        *(await ToptalentCollector(http).fetch()),
        *(await TechcareerJobsCollector(http).fetch()),
        *(await AnbeanCollector(http).fetch()),
    ]
    pipeline = Pipeline()
    items = {i.title: i for i in (pipeline.enrich(r) for r in raws)}

    backend = items["Backend Yazılım Stajyeri & Java"]
    assert backend.type is ItemType.INTERNSHIP and backend.cities == ["Ankara"]
    assert items["Future Hub Programı 2027"].cities == ["İstanbul"]
    assert items["Mobile Developer Intern"].work_mode is WorkMode.REMOTE
    assert items["Yazılım Stajyeri"].work_mode is WorkMode.HYBRID
    assert items["Bilgi İşlem Stajyeri ( Uzun Dönem)"].cities == ["Sakarya"]
    assert items["Vodafone Long Term Internship Program 2026"].is_long_term
    assert items["Yazılım & Veri Stajyeri — İzmir"].cities == ["İzmir"]
    assert backend.score > items["Future Hub Programı 2027"].score  # yazılım sinyali puanı artırır

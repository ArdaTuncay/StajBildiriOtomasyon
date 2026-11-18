import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from stajbot.collectors.events.coderspace import CoderspaceCollector
from stajbot.collectors.events.common import (
    FAR_FUTURE_TAG,
    ONLINE,
    StructureError,
    event_tags,
    is_online_mode,
    parse_iso,
)
from stajbot.collectors.events.gdg import GDGCollector, turkish_chapters
from stajbot.collectors.events.kommunity import CITIES_URL, EVENTS_URL, KommunityCollector
from stajbot.collectors.events.mlh import MLHCollector, season_for
from stajbot.collectors.events.techcareer import TechcareerEventsCollector
from stajbot.collectors.http import HttpClient
from stajbot.config import CollectorSettings
from stajbot.models import ItemType, WorkMode
from stajbot.pipeline.run import Pipeline
from stajbot.scheduler import alert_on_empty

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "events"
IST = ZoneInfo("Europe/Istanbul")
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _json(name: str):
    return json.loads(_text(name))


def _robots(*hosts: str) -> None:
    for host in hosts:
        respx.get(f"https://{host}/robots.txt").respond(404)


# ------------------------------------------------------------------ ortak


@pytest.mark.parametrize(
    ("value", "expected_utc"),
    [
        ("2026-12-19T06:00:00Z", (2026, 12, 19, 6, 0)),
        ("2026-11-28T07:00+00:00", (2026, 11, 28, 7, 0)),
        ("2026-11-19T19:30:00+0300", (2026, 11, 19, 16, 30)),
        ("2026-11-19T16:00:00.000+00:00", (2026, 11, 19, 16, 0)),
    ],
)
def test_parse_iso(value, expected_utc):
    dt = parse_iso(value)
    assert dt is not None and dt.astimezone(UTC).timetuple()[:5] == expected_utc


def test_parse_iso_naive_requires_default_tz():
    assert parse_iso("2026-11-19 19:30:00") is None  # saat dilimi tahmin edilmez
    dt = parse_iso("2026-11-19 19:30:00", default_tz=IST)
    assert dt.astimezone(UTC).hour == 16
    for bad in (None, "", "yarın", 12345):
        assert parse_iso(bad) is None


def test_event_tags_far_future():
    assert event_tags(NOW + timedelta(days=61), NOW, "Bootcamp") == ["Bootcamp", FAR_FUTURE_TAG]
    assert event_tags(NOW + timedelta(days=10), NOW, None) == []
    assert event_tags(None, NOW, "x", "x") == ["x"]


def test_online_mode_and_season():
    assert is_online_mode("https://schema.org/OnlineEventAttendanceMode")
    assert not is_online_mode("https://schema.org/OfflineEventAttendanceMode")
    assert season_for(datetime(2026, 11, 18, tzinfo=UTC)) == 2027
    assert season_for(datetime(2027, 3, 1, tzinfo=UTC)) == 2027
    assert season_for(datetime(2027, 8, 1, tzinfo=UTC)) == 2028


def test_event_collectors_do_not_alert_on_empty():
    classes = (KommunityCollector, GDGCollector, CoderspaceCollector, TechcareerEventsCollector,
               MLHCollector)  # fmt: skip
    for cls in classes:
        assert alert_on_empty(cls(None, CollectorSettings())) is False  # type: ignore[arg-type]


# --------------------------------------------------------------- kommunity


def _kommunity_routes():
    _robots("api.kommunity.com")
    respx.get(CITIES_URL).respond(200, json=_json("kommunity_cities.json"))

    def events(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        assert p["personalized"] == "0" and p["limit"] == "50"
        if p.get("is_online") == "1":
            assert p["language"] == "tr"
            return httpx.Response(200, json=_json("kommunity_online_tr.json"))
        name = {
            ("3410", "1"): "kommunity_istanbul_p1.json",
            ("3410", "2"): "kommunity_istanbul_p2.json",
            ("3400", "1"): "kommunity_ankara.json",
        }[(p["city_id"], p["page"])]
        return httpx.Response(200, json=_json(name))

    return respx.get(EVENTS_URL).mock(side_effect=events)


@respx.mock
async def test_kommunity_turkish_cities_and_online(http: HttpClient):
    route = _kommunity_routes()
    items = await KommunityCollector(http).fetch()

    queried = {(c.request.url.params.get("city_id"), c.request.url.params.get("is_online"))
               for c in route.calls}  # fmt: skip
    assert ("4239", "0") not in queried  # Graz (AT) sorgulanmaz
    assert queried == {("3410", "0"), ("3400", "0"), (None, "1")}

    by_title = {i.title: i for i in items}
    assert set(by_title) == {
        "DevFest Istanbul 2026",
        "No-Code ile Startup MVP Atölyesi",  # 2. sayfa
        "ADC #5: Yapay Zeka Çağında Veri Profesyoneli",
        "Back Up or Back Off: pgBackRest at Scale",
    }  # geçmiş etkinlik elendi; online listede tekrar eden DevFest tek kayıt
    devfest = by_title["DevFest Istanbul 2026"]
    assert devfest.url == "https://kommunity.com/gdg-istanbul/events/devfest-istanbul-2026-55458e85"
    assert devfest.company == "GDG İstanbul"
    assert devfest.location_text == "Istanbul, Wyndham Grand Istanbul Levent"
    assert devfest.hint_type is ItemType.EVENT
    adc = by_title["ADC #5: Yapay Zeka Çağında Veri Profesyoneli"]
    assert adc.event_start.astimezone(UTC).timetuple()[:5] == (2099, 11, 19, 16, 30)  # 19:30 TR
    assert adc.event_start.astimezone(IST).hour == 19
    assert by_title["Back Up or Back Off: pgBackRest at Scale"].location_text == ONLINE
    assert FAR_FUTURE_TAG in devfest.tags


@respx.mock
async def test_kommunity_structure_error(http: HttpClient):
    _robots("api.kommunity.com")
    respx.get(CITIES_URL).respond(200, json={"error": "bakım"})
    with pytest.raises(StructureError):
        await KommunityCollector(http).fetch()


# --------------------------------------------------------------------- gdg


def test_turkish_chapters_from_escaped_json():
    html = _text("gdg_chapters.html")
    assert "T\\u00fcrkiye" in html  # gerçek sayfadaki gibi kaçışlı
    chapters = turkish_chapters(html)
    assert [c[1] for c in chapters] == ["Istanbul", "Ankara", "Hatay"]  # Torino yok
    assert len(turkish_chapters(html, include_campus=False)) == 2
    assert turkish_chapters("<html>yok</html>") == []


@respx.mock
async def test_gdg_collects_chapters_and_skips_broken(http: HttpClient):
    _robots("gdg.community.dev")
    respx.get("https://gdg.community.dev/chapters/").respond(200, text=_text("gdg_chapters.html"))
    respx.get("https://gdg.community.dev/gdg-istanbul/").respond(
        200, text=_text("gdg_chapter_istanbul.html")
    )
    respx.get(
        "https://gdg.community.dev/gdg-on-campus-middle-east-technical-university-ankara-turkiye/"
    ).respond(200, text=_text("gdg_chapter_metu.html"))
    respx.get("https://gdg.community.dev/gdg-hatay/").respond(200, text="<html>bozuk</html>")

    items = await GDGCollector(http).fetch()
    by_title = {i.title: i for i in items}
    assert set(by_title) == {
        "DevFest Istanbul 2026",
        "Build with AI: Online Study Jam",
        "Game Development Training",
    }  # 2020 etkinliği elendi, bozuk Hatay sayfası turu düşürmedi
    devfest = by_title["DevFest Istanbul 2026"]
    assert devfest.location_text == "Istanbul" and devfest.company == "GDG Istanbul"
    assert devfest.event_start == datetime(2099, 12, 19, 6, 0, tzinfo=UTC)
    assert "External registration" not in devfest.tags
    assert by_title["Build with AI: Online Study Jam"].location_text == ONLINE
    assert "Workshop / Study Group" in by_title["Game Development Training"].tags


@respx.mock
async def test_gdg_all_chapters_broken_is_error(http: HttpClient):
    _robots("gdg.community.dev")
    respx.get("https://gdg.community.dev/chapters/").respond(200, text="<html></html>")
    with pytest.raises(StructureError):
        await GDGCollector(http).fetch()

    gdg = GDGCollector(http, CollectorSettings(options={"chapters": ["gdg-hatay"]}))
    respx.get("https://gdg.community.dev/gdg-hatay/").respond(200, text="<html>bozuk</html>")
    with pytest.raises(StructureError):
        await gdg.fetch()


# -------------------------------------------------------------- coderspace


@respx.mock
async def test_coderspace_merges_json_ld_and_cards(http: HttpClient):
    _robots("coderspace.io")
    respx.get("https://coderspace.io/etkinlikler").respond(
        200, text=_text("coderspace_etkinlikler.html")
    )
    items = await CoderspaceCollector(http).fetch()
    by_title = {i.title: i for i in items}
    # kapalı (Başvurular Tamamlandı) ve geçmiş etkinlik elendi
    assert set(by_title) == {"Boğaziçi Teknoloji Zirvesi", "Fintech Hackathon"}
    zirve = by_title["Boğaziçi Teknoloji Zirvesi"]
    assert zirve.url == "https://coderspace.io/etkinlikler/bogazici-teknoloji-zirvesi/"
    assert zirve.event_start == datetime(2099, 11, 28, 7, 0, tzinfo=UTC)
    assert zirve.deadline.astimezone(IST).date().isoformat() == "2099-11-23"
    assert zirve.location_text is None  # JSON-LD'nin "online" işaretine güvenilmez
    assert zirve.description is None  # gri site: tanıtım metni alınmaz
    assert zirve.tags == ["Meet-up", FAR_FUTURE_TAG]
    # Son başvuru (20 Aralık) başlangıçtan (10 Ocak 2099) ÖNCEKİ yıla çözülür
    hack = by_title["Fintech Hackathon"]
    assert hack.deadline.astimezone(IST).date().isoformat() == "2098-12-20"


@respx.mock
async def test_coderspace_structure_error(http: HttpClient):
    _robots("coderspace.io")
    respx.get("https://coderspace.io/etkinlikler").respond(200, text="<html>Bakım</html>")
    with pytest.raises(StructureError):
        await CoderspaceCollector(http).fetch()


# ---------------------------------------------------------------- techcareer


@respx.mock
async def test_techcareer_events(http: HttpClient):
    _robots("www.techcareer.net")
    respx.get("https://www.techcareer.net/events").respond(
        200, text=_text("techcareer_events.html")
    )
    items = await TechcareerEventsCollector(http).fetch()
    by_title = {i.title: i for i in items}
    assert set(by_title) == {
        "Vodafone Şebeke Operasyonları Bootcamp",
        "Herkes İçin Yapay Zeka Kulübü",
    }
    vf = by_title["Vodafone Şebeke Operasyonları Bootcamp"]
    assert vf.source == "techcareer:events"
    assert vf.url == "https://www.techcareer.net/bootcamp/vodafone-sebeke-operasyonlari-bootcamp"
    assert vf.deadline.astimezone(IST).timetuple()[:5] == (2099, 11, 25, 23, 59)
    assert vf.event_start is None and "Bootcamp" in vf.tags
    assert by_title["Herkes İçin Yapay Zeka Kulübü"].url == "https://go.techcareer.net/wFlIh6"


@respx.mock
async def test_techcareer_events_structure_error(http: HttpClient):
    _robots("www.techcareer.net")
    respx.get("https://www.techcareer.net/events").respond(
        200,
        text='<script id="__NEXT_DATA__" type="application/json">'
        '{"props":{"pageProps":{}}}</script>',
    )
    with pytest.raises(StructureError):
        await TechcareerEventsCollector(http).fetch()


# ---------------------------------------------------------------------- mlh


@respx.mock
async def test_mlh_keeps_online_hybrid_and_turkey(http: HttpClient, monkeypatch):
    import stajbot.collectors.events.mlh as mlh_mod

    monkeypatch.setattr(mlh_mod, "now_utc", lambda: NOW)
    _robots("www.mlh.com")
    route = respx.get("https://www.mlh.com/seasons/2027/events").respond(
        200, text=_text("mlh_events.html")
    )
    items = await MLHCollector(http).fetch()
    assert route.called
    by_title = {i.title: i for i in items}
    assert set(by_title) == {"Global Hack Week: AI", "HackIstanbul", "Hybrid Hacks"}
    assert by_title["Global Hack Week: AI"].location_text == ONLINE
    assert by_title["HackIstanbul"].location_text == "Istanbul"
    assert by_title["Hybrid Hacks"].location_text == f"Berlin / {ONLINE}"
    assert by_title["Global Hack Week: AI"].url == "https://ghw.mlh.io"
    assert "hackathon" in by_title["HackIstanbul"].tags


@respx.mock
async def test_mlh_structure_error(http: HttpClient):
    _robots("www.mlh.com")
    respx.get(url__regex=r"https://www\.mlh\.com/seasons/\d+/events").respond(200, text="<html/>")
    with pytest.raises(StructureError):
        await MLHCollector(http).fetch()


# ------------------------------------------------------------- pipeline


@respx.mock
async def test_events_flow_through_pipeline_and_dedup(http: HttpClient, db):
    _kommunity_routes()
    respx.get("https://gdg.community.dev/chapters/").respond(200, text=_text("gdg_chapters.html"))
    respx.get("https://gdg.community.dev/gdg-istanbul/").respond(
        200, text=_text("gdg_chapter_istanbul.html")
    )
    respx.get(url__regex=r"https://gdg\.community\.dev/gdg-(on-campus|hatay).*").respond(
        200, text="<html>bozuk</html>"
    )
    _robots("gdg.community.dev")

    raws = [*(await KommunityCollector(http).fetch()), *(await GDGCollector(http).fetch())]
    pipeline = Pipeline()
    enriched = {(i.source, i.title): i for i in (pipeline.enrich(r) for r in raws)}
    online = enriched[("kommunity", "Back Up or Back Off: pgBackRest at Scale")]
    assert online.type is ItemType.EVENT and online.work_mode is WorkMode.REMOTE
    assert enriched[("kommunity", "DevFest Istanbul 2026")].cities == ["İstanbul"]
    assert enriched[("gdg", "Build with AI: Online Study Jam")].work_mode is WorkMode.REMOTE

    new_items, stats = await pipeline.process(db, raws)
    titles = [i.title for i in new_items]
    # Aynı gün, aynı şehir, aynı başlık: Kommunity + GDG → tek kayıt, iki kaynak
    assert titles.count("DevFest Istanbul 2026") == 1
    assert stats.duplicates >= 1

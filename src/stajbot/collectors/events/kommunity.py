"""Kommunity etkinlik toplayıcısı (Türkiye teknoloji toplulukları).

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: sitenin kendi kullandığı herkese açık JSON API (giriş gerektirmez):
    GET https://api.kommunity.com/api/v1/explore/events/cities     → şehir listesi (iso2, city_id)
    GET https://api.kommunity.com/api/v1/explore/events?city_id=..&is_online=0&limit=50
        &personalized=0&page=N  → şehirdeki yüz yüze etkinlikler
    GET ...explore/events?is_online=1&language=tr&...               → Türkçe online etkinlikler
  Yanıt: {data: [...], meta: {current_page, last_page, total}, links}.
  Parametre adları sitenin JS paketinden (fetchEvents) okundu.
- Tarih: start_date = {"date": "2026-11-19 19:30:00", "timezone": {"timezone": "Europe/Istanbul"}}
  → yerel saat + saat dilimi. (Liste sayfasındaki kart saati UTC gösteriyor; kullanılmıyor.)
- robots.txt: api.kommunity.com her şeye izin veriyor; kommunity.com yalnızca /organizers kapalı.
- Kullanım şartları (/terms-of-service): otomatik erişim veya kopyalama kısıtı yok.
- 18 Kasım 2026: Türkiye'de 9 şehir (İstanbul 10 etkinlik), Türkçe online 18 etkinlik.
"""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from stajbot.collectors.base import register_collector
from stajbot.collectors.events.common import (
    ONLINE,
    EventCollector,
    StructureError,
    event_tags,
    is_past,
    now_utc,
    parse_iso,
)
from stajbot.collectors.jobboards.common import squash
from stajbot.models import ItemType, RawItem

API = "https://api.kommunity.com/api/v1"
CITIES_URL = f"{API}/explore/events/cities"
EVENTS_URL = f"{API}/explore/events"
EVENT_URL = "https://kommunity.com/{community}/events/{slug}"
PAGE_LIMIT = 50
DEFAULT_TZ = "Europe/Istanbul"


@register_collector
class KommunityCollector(EventCollector):
    name = "kommunity"
    base_url = "https://kommunity.com/"
    default_interval_minutes = 360

    async def fetch(self) -> list[RawItem]:
        countries = {c.upper() for c in self.options.get("countries") or ["TR"]}
        languages = self.options.get("online_languages") or ["tr"]
        max_pages = int(self.options.get("max_pages", 5))

        cities = await self.http.get_json(CITIES_URL)
        if not isinstance(cities, list):
            raise StructureError("kommunity: şehir listesi beklenen yapıda değil")
        targets: list[tuple[dict[str, Any], str]] = [
            ({"city_id": c["city_id"], "is_online": "0"}, squash(c.get("city")))
            for c in cities
            if isinstance(c, dict)
            and str(c.get("iso2", "")).upper() in countries
            and not c.get("is_online")
            and c.get("city_id") is not None
        ]
        targets += [({"is_online": "1", "language": lang}, ONLINE) for lang in languages]

        now = now_utc()
        items: dict[str, RawItem] = {}
        for params, place in targets:
            page, last_page = 1, 1
            while page <= min(last_page, max_pages):
                query = {**params, "limit": PAGE_LIMIT, "personalized": 0, "page": page}
                data = await self.http.get_json(EVENTS_URL, params=query)
                if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                    raise StructureError("kommunity: etkinlik yanıtında 'data' listesi yok")
                last_page = int((data.get("meta") or {}).get("last_page") or 1)
                for ev in data["data"]:
                    raw = to_raw(ev, place, now)
                    if raw is not None and raw.external_id:
                        items.setdefault(raw.external_id, raw)
                page += 1
        return list(items.values())


def _local_dt(value: Any) -> Any:
    """{"date": "...", "timezone": {"timezone": "Europe/Istanbul"}} → aware datetime."""
    if not isinstance(value, dict):
        return None
    tz_name = (value.get("timezone") or {}).get("timezone") or DEFAULT_TZ
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo(DEFAULT_TZ)
    return parse_iso(value.get("date"), default_tz=tz)


def to_raw(ev: dict[str, Any], place: str, now: Any) -> RawItem | None:
    community = ev.get("community") or {}
    slug, community_slug = ev.get("slug"), community.get("slug")
    title = squash(ev.get("name"))
    if not slug or not community_slug or not title:
        return None
    start, end = _local_dt(ev.get("start_date")), _local_dt(ev.get("end_date"))
    if start is None or is_past(start, end, now):
        return None
    venue = squash(ev.get("venue_name"))
    if place == ONLINE:
        location = ONLINE
    else:
        location = ", ".join(x for x in [place, venue] if x and x.lower() != "online") or None
        if venue.lower() == "online":
            location = ONLINE
    return RawItem(
        source="kommunity",
        external_id=str(ev.get("id") or f"{community_slug}/{slug}"),
        url=EVENT_URL.format(community=community_slug, slug=slug),
        title=title,
        company=squash(community.get("name")) or None,
        location_text=location,
        event_start=start,
        hint_type=ItemType.EVENT,
        tags=event_tags(start, now),
        raw={"end": end.isoformat() if end else None, "attendees": ev.get("attendees_count")},
    )

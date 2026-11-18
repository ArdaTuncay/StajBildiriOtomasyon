"""Major League Hacking (MLH) hackathon toplayıcısı — yalnızca online/hibrit veya Türkiye'deki.

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: GET https://www.mlh.com/seasons/<sezon>/events (mlh.io → mlh.com yönlendiriyor).
  Kartlar schema.org mikroverisi: <a itemtype="https://schema.org/Event"> içinde
  meta[itemprop=url|startDate|endDate|eventAttendanceMode] ve Place/PostalAddress
  (addressLocality, addressCountry). Başlık kartın başlık etiketinde.
- Sezon: MLH sezonları Ağustos'ta başlar ve bitiş yılıyla adlandırılır (Kasım 2026 → 2027).
- robots.txt: /seasons/ serbest (/account/, /graphql vb. kapalı).
- Şartlar (mlh.com/terms): siteyi "kişisel ve ticari olmayan kullanım" için kullanma hakkı
  veriyor; kopyalama "kişisel ticari olmayan kullanım için gerekenler dışında" yasak → yalnızca
  ad, tarih, konum ve link alınır.
- 18 Kasım 2026: 24 etkinliğin hepsi yüz yüze (ABD, Kanada, İspanya, İngiltere, Hindistan) → 0 sonuç
  normal. Online hackathonlar (ör. Global Hack Week) dönemsel olarak gelir.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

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

LIST_URL = "https://www.mlh.com/seasons/{season}/events"
REMOTE_MODES = ("OnlineEventAttendanceMode", "MixedEventAttendanceMode")


def season_for(now: datetime) -> int:
    return now.year + 1 if now.month >= 8 else now.year


@register_collector
class MLHCollector(EventCollector):
    name = "mlh"
    base_url = "https://www.mlh.com/"
    default_interval_minutes = 720

    async def fetch(self) -> list[RawItem]:
        now = now_utc()
        countries = {c.upper() for c in self.options.get("countries") or ["TR"]}
        html = await self.http.get_text(LIST_URL.format(season=season_for(now)))
        return parse_page(html, now, countries)


def parse_page(html: str, now: Any, countries: set[str]) -> list[RawItem]:
    cards = LexborHTMLParser(html).css('[itemtype="https://schema.org/Event"]')
    if not cards:
        raise StructureError("mlh: schema.org Event kartı bulunamadı")
    items: list[RawItem] = []
    for card in cards:
        raw = parse_card(card, now, countries)
        if raw is not None:
            items.append(raw)
    return items


def _meta(card: LexborNode, prop: str) -> str | None:
    node = card.css_first(f"meta[itemprop='{prop}']")
    return node.attributes.get("content") if node is not None else None


def parse_card(card: LexborNode, now: Any, countries: set[str]) -> RawItem | None:
    mode = (_meta(card, "eventAttendanceMode") or "").rsplit("/", 1)[-1]
    country = (_meta(card, "addressCountry") or "").upper()
    remote = mode in REMOTE_MODES
    if not remote and country not in countries:
        return None
    heading = card.css_first("h1, h2, h3, h4, h5")
    title = squash(heading.text()) if heading is not None else ""
    url = _meta(card, "url") or card.attributes.get("href") or ""
    start, end = parse_iso(_meta(card, "startDate")), parse_iso(_meta(card, "endDate"))
    if not title or not url.startswith("http") or start is None or is_past(start, end, now):
        return None
    city = squash(_meta(card, "addressLocality"))
    if mode == "OnlineEventAttendanceMode":
        location = ONLINE
    elif remote:
        location = f"{city} / {ONLINE}" if city else ONLINE  # hibrit: şehir + online
    else:
        location = city or None
    return RawItem(
        source="mlh",
        url=url,
        title=title,
        company="MLH",
        location_text=location,
        event_start=start,
        hint_type=ItemType.EVENT,
        tags=event_tags(start, now, "hackathon"),
        raw={"mode": mode, "country": country, "end": end.isoformat() if end else None},
    )

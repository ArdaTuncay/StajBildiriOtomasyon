"""Coderspace etkinlik toplayıcısı (hackathon, bootcamp, meet-up, yetenek programı).

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: GET https://coderspace.io/etkinlikler
  - Güncel etkinlikler: sayfadaki schema.org `Event` JSON-LD nesneleri (name, url, startDate
    "2026-11-28T07:00+00:00", endDate). Yıl ve saat buradan alınır.
  - Aynı etkinliğin kartından (`/etkinlikler/<slug>/` linkli kart): tür rozeti ("Meet-up",
    "Bootcamp", "Yetenek Programı"), "Son Başvuru" (yılsız, "23 Kasım"), buton
    ("Başvurular Tamamlandı" → atlanır).
  - Sayfanın altındaki "Geçmiş etkinlikler" bölümü JSON-LD'de yok → kullanılmaz.
- ⚠️ JSON-LD'de tüm etkinlikler `OnlineEventAttendanceMode` + `VirtualLocation` olarak işaretli
  (fiziksel "Boğaziçi Teknoloji Zirvesi" dahil) → güvenilmez; konum boş bırakılır.
- robots.txt: /etkinlikler serbest (/events/api/, /api/v1.0/ kapalı).
- Kullanıcı sözleşmesi: bot yasağı yok; Anbean ile aynı geniş "verilerin kopyalanması/işlenmesi
  yasak" maddesi var → "gri" site: kartın tanıtım metni ALINMAZ.
"""

from __future__ import annotations

from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

from stajbot.collectors.base import register_collector
from stajbot.collectors.events.common import (
    EventCollector,
    StructureError,
    event_tags,
    is_past,
    json_ld,
    now_utc,
    parse_iso,
)
from stajbot.collectors.jobboards.common import parse_tr_date, squash
from stajbot.models import ItemType, RawItem
from stajbot.pipeline.normalize import tr_fold

LIST_URL = "https://coderspace.io/etkinlikler"
CLOSED_MARKERS = ("tamamlandi", "kapandi", "sona erdi")


@register_collector
class CoderspaceCollector(EventCollector):
    name = "coderspace"
    base_url = "https://coderspace.io/"
    default_interval_minutes = 360

    async def fetch(self) -> list[RawItem]:
        html = await self.http.get_text(LIST_URL)
        return parse_page(html, self, now_utc())


def parse_page(html: str, collector: EventCollector, now: Any) -> list[RawItem]:
    events = [e for e in json_ld(html) if e.get("@type") == "Event"]
    if not events and "/etkinlikler/" not in html:
        raise StructureError("coderspace: etkinlik sayfası beklenen yapıda değil")
    cards = _cards_by_path(html)
    items: list[RawItem] = []
    for ev in events:
        # Üst düzeyde "url" yok; etkinlik linki VirtualLocation.url içinde (2026-11-18)
        location = ev.get("location") if isinstance(ev.get("location"), dict) else {}
        url = collector.absolute(ev.get("url") or location.get("url") or "")
        title = squash(ev.get("name"))
        start, end = parse_iso(ev.get("startDate")), parse_iso(ev.get("endDate"))
        if not title or "/etkinlikler/" not in url or is_past(start, end, now):
            continue
        card = cards.get(_path(url), {})
        if card.get("closed"):
            continue
        # Son başvuru yılsız: başlangıçtan önceki en yakın tarih olarak çöz
        deadline = parse_tr_date(card.get("deadline"), start or now, future=start is None)
        if deadline is not None and deadline < now:
            continue
        items.append(
            RawItem(
                source="coderspace",
                external_id=_path(url).strip("/").rsplit("/", 1)[-1],
                url=url,
                title=title,
                company=squash((ev.get("organizer") or {}).get("name")) or None,
                event_start=start,
                deadline=deadline,
                hint_type=ItemType.EVENT,
                tags=event_tags(start, now, card.get("kind")),
            )
        )
    return items


def _path(url: str) -> str:
    path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
    return path if path.endswith("/") else path + "/"


def _cards_by_path(html: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for card in LexborHTMLParser(html).css("div.group"):
        link = card.css_first('a[href^="/etkinlikler/"]')
        if link is None:
            continue
        labels = _labels(card)
        buttons = card.css("a.c-btn")
        button = tr_fold(buttons[-1].text()) if buttons else ""
        badge = card.css_first("span")
        out[_path(link.attributes.get("href") or "")] = {
            "kind": squash(badge.text()) if badge else None,
            "deadline": labels.get("son basvuru"),
            "closed": any(m in button for m in CLOSED_MARKERS),
        }
    return out


def _labels(card: LexborNode) -> dict[str, str]:
    out: dict[str, str] = {}
    for col in card.css("div.flex-1.flex-col.items-center"):
        spans = [squash(s.text()) for s in col.css("span")]
        if len(spans) >= 2 and spans[0]:
            out[tr_fold(spans[0])] = spans[1]
    return out

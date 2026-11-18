"""Techcareer.net etkinlik toplayıcısı (bootcamp, hackathon, buluşma).

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: GET https://www.techcareer.net/events → __NEXT_DATA__ → props.pageProps.openEvents
  {data: [{id, attributes: {title, slug, eventType, eventTypeSlug, deadline "2026-12-31",
  isCompleted, externalLink}}], meta.pagination}. closedEvents kullanılmaz.
- Link: https://www.techcareer.net/{eventTypeSlug}/{slug}; iç sayfası olmayan etkinliklerde
  `externalLink` (go.techcareer.net kısa linki) kullanılır.
- Listede başlangıç tarihi yok; yalnızca başvuru son tarihi (`deadline`) var.
- robots.txt ve hizmet sözleşmesi: kısıt yok (bkz. jobboards/techcareer.py).
- Sayfa boyutu 12; 18 Kasım 2026'da 2 açık etkinlik (1 sayfa). Sayfalama parametresi henüz
  gerekmedi; açık etkinlik 12'yi aşarsa log uyarısı verilir.
- Ad "techcareer" (iş ilanları toplayıcısı "techcareer_jobs"), kaynak "techcareer:events".
"""

from __future__ import annotations

from datetime import date
from typing import Any

from stajbot.collectors.base import register_collector
from stajbot.collectors.events.common import (
    EventCollector,
    StructureError,
    event_tags,
    next_data,
    now_utc,
)
from stajbot.collectors.jobboards.common import end_of_day, squash
from stajbot.models import ItemType, RawItem

LIST_URL = "https://www.techcareer.net/events"
DETAIL_URL = "https://www.techcareer.net/{type_slug}/{slug}"


@register_collector
class TechcareerEventsCollector(EventCollector):
    name = "techcareer"
    base_url = "https://www.techcareer.net/"
    default_interval_minutes = 360

    async def fetch(self) -> list[RawItem]:
        pp = next_data(await self.http.get_text(LIST_URL))
        open_events = pp.get("openEvents")
        if not isinstance(open_events, dict) or not isinstance(open_events.get("data"), list):
            raise StructureError("techcareer: openEvents beklenen yapıda değil")
        page_count = int(pp.get("openEventsPageCount") or 1)
        if page_count > 1:
            self.log.warning(
                "techcareer: %d sayfa açık etkinlik var, yalnızca ilki okunuyor", page_count
            )
        now = now_utc()
        items = [to_raw(e, now) for e in open_events["data"]]
        return [i for i in items if i is not None]


def _deadline(value: Any) -> Any:
    try:
        return end_of_day(date.fromisoformat(str(value)[:10]))
    except ValueError:
        return None


def to_raw(event: dict[str, Any], now: Any) -> RawItem | None:
    attrs = event.get("attributes") or {}
    title, slug = squash(attrs.get("title")), attrs.get("slug")
    if not title or not slug or attrs.get("isCompleted"):
        return None
    deadline = _deadline(attrs.get("deadline"))
    if deadline is not None and deadline < now:
        return None
    type_slug = attrs.get("eventTypeSlug")
    url = attrs.get("externalLink") or (
        DETAIL_URL.format(type_slug=type_slug, slug=slug) if type_slug else None
    )
    if not url:
        return None
    kind = squash(attrs.get("eventType")) or None
    return RawItem(
        source="techcareer:events",
        external_id=str(event.get("id") or slug),
        url=url,
        title=title,
        company="Techcareer",
        deadline=deadline,
        hint_type=ItemType.EVENT,
        tags=event_tags(None, now, kind),
        raw={"slug": slug, "type": type_slug},
    )

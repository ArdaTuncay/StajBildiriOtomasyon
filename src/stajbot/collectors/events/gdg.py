"""Google Developer Groups (gdg.community.dev) etkinlik toplayıcısı.

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: HTML içine gömülü veri (robots.txt /api/ ve /gql/'i kapattığı için API kullanılmaz).
  1) GET https://gdg.community.dev/chapters/ → `var localChapters = [...]` (2050 bölüm;
     url, city_name, country). Türkiye: 70 bölüm (şehir + "GDG on Campus" üniversite bölümleri).
  2) Her bölüm: GET https://gdg.community.dev/<slug>/ → __NEXT_DATA__ →
     props.pageProps.prerenderData.upcomingEvents.results[] (title, url, start_date "…Z",
     event_type_title) ve pageProps.chapterData.city.
- robots.txt: Crawl-delay 2 (HttpClient varsayılan aralığı 2 sn). /api/, /gql/, /accounts/ kapalı.
- Şartlar: Participation Terms + Google Terms (robots.txt'e uyan otomatik erişime izin veriyor);
  kopyalama/scraping kısıtı yok. Yine de açıklama alınmıyor (gerek yok).
- 70 bölüm sayfası (~580 KB) → tur ~2,5 dk. Bu yüzden 12 saatte bir çalışır;
  `options.include_campus: false` ile yalnızca şehir bölümleri (~20) taranır.
- Online etkinlik: event_type_title "Online/Virtual" içerirse → "Online".
- Not: Birçok Türk GDG'si etkinliklerini Kommunity'de de yayımlıyor; tekrarları pipeline eler.
"""

from __future__ import annotations

import json
import re
from typing import Any

from stajbot.collectors.base import register_collector
from stajbot.collectors.events.common import (
    ONLINE,
    EventCollector,
    StructureError,
    event_tags,
    is_past,
    next_data,
    now_utc,
    parse_iso,
)
from stajbot.collectors.http import HttpError
from stajbot.collectors.jobboards.common import squash
from stajbot.models import ItemType, RawItem

CHAPTERS_URL = "https://gdg.community.dev/chapters/"
TURKEY = {"türkiye", "turkey", "turkiye", "tr"}
_CHAPTERS_VAR = re.compile(r"var\s+localChapters\s*=\s*\[")
_ONLINE_TYPE = re.compile(r"(?i)online|virtual|çevrim ?içi")


@register_collector
class GDGCollector(EventCollector):
    name = "gdg"
    base_url = "https://gdg.community.dev/"
    default_interval_minutes = 720

    async def fetch(self) -> list[RawItem]:
        explicit = self.options.get("chapters")
        if explicit:
            chapters = [(f"{self.base_url}{s.strip('/')}/", "") for s in explicit]
        else:
            html = await self.http.get_text(CHAPTERS_URL)
            include_campus = bool(self.options.get("include_campus", True))
            chapters = turkish_chapters(html, include_campus=include_campus)
            if not chapters:
                raise StructureError(
                    "gdg: Türkiye bölümü bulunamadı (localChapters değişmiş olabilir)"
                )

        now = now_utc()
        items: dict[str, RawItem] = {}
        failures = 0
        for url, city in chapters:
            try:
                page = await self.http.get_text(url)
                for raw in parse_chapter(page, city, now):
                    items.setdefault(raw.url, raw)
            except (StructureError, HttpError) as exc:  # tek bölüm turu düşürmesin
                failures += 1
                self.log.warning("gdg: %s okunamadı: %s", url, exc)
        if chapters and failures == len(chapters):
            raise StructureError("gdg: hiçbir bölüm sayfası okunamadı")
        return list(items.values())


def turkish_chapters(html: str, *, include_campus: bool = True) -> list[tuple[str, str]]:
    m = _CHAPTERS_VAR.search(html)
    if not m:
        return []
    try:
        chapters, _ = json.JSONDecoder().raw_decode(html, m.end() - 1)
    except ValueError:
        return []
    out: list[tuple[str, str]] = []
    for ch in chapters:
        if not isinstance(ch, dict) or str(ch.get("country", "")).strip().lower() not in TURKEY:
            continue
        url = ch.get("url") or ""
        if not url.startswith("https://gdg.community.dev/"):
            continue
        if not include_campus and "/gdg-on-campus-" in url:
            continue
        out.append((url, squash(ch.get("city_name"))))
    return out


def parse_chapter(html: str, city_hint: str, now: Any) -> list[RawItem]:
    pp = next_data(html)
    try:
        upcoming = pp["prerenderData"]["upcomingEvents"]["results"]
    except (KeyError, TypeError) as exc:
        raise StructureError(f"gdg: upcomingEvents yok ({exc})") from exc
    chapter = pp.get("chapterData") or {}
    chapter_name = squash(chapter.get("title")) or None
    city = squash(chapter.get("city")) or city_hint
    items: list[RawItem] = []
    for ev in upcoming or []:
        title, url = squash(ev.get("title")), ev.get("url")
        start = parse_iso(ev.get("start_date"))
        if not title or not url or start is None or is_past(start, None, now):
            continue
        kind = squash(ev.get("event_type_title"))
        location = ONLINE if _ONLINE_TYPE.search(kind) else (city or None)
        items.append(
            RawItem(
                source="gdg",
                external_id=url.rstrip("/").rsplit("/", 1)[-1],
                url=url,
                title=title,
                company=chapter_name,
                location_text=location,
                event_start=start,
                hint_type=ItemType.EVENT,
                tags=event_tags(
                    start, now, kind if kind and not kind.startswith("External") else None
                ),
            )
        )
    return items

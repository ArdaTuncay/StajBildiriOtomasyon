"""Genel RSS/Atom toplayıcısı (`data/feeds.yaml`).

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: RSS/Atom (akışlar yayımlanmak için vardır). İstekler HttpClient üzerinden → robots.txt
  ve hız sınırı uygulanır. Ayrıştırma: feedparser (ham baytlar verilir, ağ erişimi yapmaz).
- Akış listesi, filtreleri ve alınmayan kaynakların gerekçeleri: data/feeds.yaml.
- Özet (summary) yalnızca sınıflandırma için kısaltılarak (500 karakter) saklanır.
- `max_age_days` (varsayılan 30) → ilk çalıştırmada eski haber yığını gelmez.
- Bir akış hata verirse diğerleri işlenir; hepsi hata verirse StructureError (hata alarmı).
"""

from __future__ import annotations

import asyncio
import calendar
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import feedparser

from stajbot.collectors.base import BaseCollector, register_collector
from stajbot.collectors.http import HttpError
from stajbot.collectors.jobboards.common import StructureError, squash
from stajbot.config import DATA_DIR, load_yaml
from stajbot.models import ItemType, RawItem, utcnow
from stajbot.pipeline.normalize import clean_text, has_keyword, keyword_pattern, tr_fold

SUMMARY_CHARS = 500


@dataclass(frozen=True)
class Feed:
    id: str
    url: str
    name: str
    hint: ItemType | None = ItemType.NEWS
    require: tuple[str, ...] = field(default_factory=tuple)

    def accepts(self, text: str) -> bool:
        if not self.require:
            return True
        return has_keyword(keyword_pattern(self.require), tr_fold(text))


def load_feeds(path: Path | None = None) -> list[Feed]:
    data = load_yaml(path or DATA_DIR / "feeds.yaml") or {}
    feeds: list[Feed] = []
    seen: set[str] = set()
    for f in data.get("feeds") or []:
        fid = str(f["id"]).strip()
        if fid in seen:
            raise ValueError(f"feeds.yaml: '{fid}' iki kez tanımlı")
        seen.add(fid)
        hint = str(f.get("hint", "news")).lower()
        feeds.append(
            Feed(
                id=fid,
                url=str(f["url"]).strip(),
                name=str(f.get("name") or fid),
                hint=None if hint in ("none", "", "null") else ItemType(hint),
                require=tuple(f.get("require") or ()),
            )
        )
    return feeds


@register_collector
class RSSCollector(BaseCollector):
    name = "rss"
    default_interval_minutes = 120
    # Akışlar filtreli: uygun haber yoksa 0 sonuç normal (bozuk akış → hata alarmı)
    alert_on_empty: ClassVar[bool] = False

    def feeds(self) -> list[Feed]:
        path = self.options.get("feeds_file")
        return load_feeds(Path(path) if path else None)

    async def fetch(self) -> list[RawItem]:
        feeds = self.feeds()
        max_age = timedelta(days=int(self.options.get("max_age_days", 30)))
        now = utcnow()
        items: dict[str, RawItem] = {}
        failures: list[str] = []
        for feed in feeds:
            try:
                resp = await self.http.get(feed.url)
                parsed = await asyncio.to_thread(feedparser.parse, resp.content)
            except HttpError as exc:
                failures.append(f"{feed.id}: {exc}")
                self.log.warning("rss/%s alınamadı: %s", feed.id, exc)
                continue
            if parsed.bozo and not parsed.entries:
                failures.append(f"{feed.id}: geçersiz akış ({parsed.get('bozo_exception')})")
                self.log.warning("rss/%s geçersiz akış", feed.id)
                continue
            for entry in parsed.entries:
                raw = entry_to_raw(feed, entry, now, max_age)
                if raw is not None:
                    items.setdefault(raw.url, raw)
        if feeds and len(failures) == len(feeds):
            raise StructureError(f"rss: tüm akışlar başarısız → {failures[:3]}")
        return list(items.values())


def _entry_time(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            return datetime.fromtimestamp(calendar.timegm(st), tz=UTC)
    return None


def entry_to_raw(feed: Feed, entry: Any, now: datetime, max_age: timedelta) -> RawItem | None:
    title = squash(clean_text(entry.get("title")))
    link = (entry.get("link") or "").strip()
    if not title or not link.startswith(("http://", "https://")):
        return None
    published = _entry_time(entry)
    if published is not None and now - published > max_age:
        return None
    summary = clean_text(entry.get("summary") or entry.get("description")) or ""
    summary = summary[:SUMMARY_CHARS] or None
    if not feed.accepts(f"{title} {summary or ''}"):
        return None
    return RawItem(
        source=f"rss:{feed.id}",
        external_id=entry.get("id") or entry.get("guid") or link,
        url=link,
        title=title,
        company=feed.name,
        description=summary,
        posted_at=published,
        hint_type=feed.hint,
    )

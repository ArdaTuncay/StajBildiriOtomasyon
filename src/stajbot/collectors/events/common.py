"""Etkinlik toplayıcıları için ortak yardımcılar.

- Tüm etkinlikler `hint_type=EVENT` ile döner; `event_start` saat dilimi bilgili olmalıdır.
- Online etkinliklerde `location_text` "Online" olur → pipeline `WorkMode.REMOTE` işaretler.
- 60 günden uzak etkinliklere "ileri tarihli" etiketi eklenir (GOREVLER A4 madde 3).
- Geçmiş etkinlikler toplayıcıda elenir (pipeline da `is_expired` ile eler).
- Veri politikası A3 ile aynı (bkz. jobboards/common.py): "gri" sitelerden açıklama alınmaz.
- Sezon dışında 0 sonuç normal olabilir → `alert_on_empty = False`; yapı bozulursa
  `StructureError` (hata alarmı).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser

from stajbot.collectors.base import BaseCollector
from stajbot.collectors.jobboards.common import StructureError
from stajbot.models import utcnow

__all__ = ["StructureError"]  # olay toplayıcıları buradan içe aktarır

ONLINE = "Online"
FAR_FUTURE_DAYS = 60
FAR_FUTURE_TAG = "ileri tarihli"
_NAIVE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")


class EventCollector(BaseCollector):
    default_interval_minutes = 360
    alert_on_empty: ClassVar[bool] = False
    base_url: ClassVar[str]

    def absolute(self, href: str) -> str:
        return urljoin(self.base_url, href.strip())


def parse_iso(value: Any, default_tz: ZoneInfo | None = None) -> datetime | None:
    """ISO 8601 → aware datetime. "Z", "+00:00", "+0000" ve kesirli saniye desteklenir.

    Saat dilimi yazılmamışsa `default_tz` kullanılır; o da yoksa None döner (tahmin edilmez).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    s = value.strip().replace("Z", "+00:00")
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)  # +0300 → +03:00
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        if default_tz is None or not _NAIVE_ISO.match(value.strip()):
            return None
        dt = dt.replace(tzinfo=default_tz)
    return dt


def is_past(start: datetime | None, end: datetime | None, now: datetime) -> bool:
    ref = end or start
    return ref is not None and ref < now


def event_tags(start: datetime | None, now: datetime, *extra: str | None) -> list[str]:
    tags = [t for t in extra if t]
    if start is not None and start - now > timedelta(days=FAR_FUTURE_DAYS):
        tags.append(FAR_FUTURE_TAG)
    return list(dict.fromkeys(tags))


def json_ld(html: str) -> Iterator[dict[str, Any]]:
    """Sayfadaki tüm JSON-LD nesneleri (liste ve @graph açılır)."""
    for node in LexborHTMLParser(html).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        for obj in stack:
            if not isinstance(obj, dict):
                continue
            graph = obj.get("@graph")
            if isinstance(graph, list):
                yield from (g for g in graph if isinstance(g, dict))
            else:
                yield obj


def is_online_mode(mode: Any) -> bool:
    return isinstance(mode, str) and mode.rsplit("/", 1)[-1].startswith("Online")


def next_data(html: str) -> dict[str, Any]:
    """Next.js `__NEXT_DATA__` → props.pageProps."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise StructureError("__NEXT_DATA__ bulunamadı")
    try:
        return json.loads(m.group(1))["props"]["pageProps"]
    except (ValueError, KeyError, TypeError) as exc:
        raise StructureError(f"__NEXT_DATA__ okunamadı ({exc})") from exc


def now_utc() -> datetime:
    return utcnow().astimezone(UTC)

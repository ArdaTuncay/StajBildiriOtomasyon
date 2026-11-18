"""Türk ilan siteleri için ortak yardımcılar.

Veri politikası (18 Kasım 2026, kullanıcı kararı):
- Kullanım şartlarında açık bot/scraping yasağı olan veya otomatik istekleri engelleyen
  siteler kullanılmaz (Youthall, Kariyer.net) → e-posta alarmı (A5).
- Genel "içerik kopyalanamaz/işlenemez" maddesi olan sitelerden ("gri") yalnızca başlık, şirket,
  şehir, tarih ve ilan linki alınır; ilan açıklaması KOPYALANMAZ.

Sağlık takibi: Bu toplayıcılar yalnızca açık staj ilanlarını döndürdüğü için sezon dışında
0 sonuç normaldir (`alert_on_empty = False`). Sayfa yapısı değişip hiç kart/veri bulunamazsa
`StructureError` fırlatılır → "3 ardışık hata" alarmı devreye girer.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import ClassVar
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from stajbot.collectors.ats.common import CollectorError
from stajbot.collectors.base import BaseCollector
from stajbot.models import utcnow
from stajbot.pipeline.normalize import tr_fold

TZ = ZoneInfo("Europe/Istanbul")

MONTHS = {
    "ocak": 1, "subat": 2, "mart": 3, "nisan": 4, "mayis": 5, "haziran": 6,
    "temmuz": 7, "agustos": 8, "eylul": 9, "ekim": 10, "kasim": 11, "aralik": 12,
}  # fmt: skip

_NUMERIC = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
_DAY_MONTH = re.compile(r"\b(\d{1,2})\s+([a-z]+)(?:\s+(\d{4}))?\b")
_DAYS_LEFT = re.compile(r"\bson\s+(\d{1,3})\s+gun\b")
_AGO = re.compile(r"\b(\d{1,3})\s+(gun|hafta|ay)\s+once\b")
_TRAILING_ID = re.compile(r"-(\d{4,})/?$")


class StructureError(CollectorError):
    """Sayfa beklenen yapıda değil (site değişmiş olabilir)."""


class JobBoardCollector(BaseCollector):
    """Türk ilan siteleri için ortak taban."""

    default_interval_minutes = 240
    alert_on_empty: ClassVar[bool] = False
    base_url: ClassVar[str]

    def absolute(self, href: str) -> str:
        return urljoin(self.base_url, href.strip())

    @property
    def max_pages(self) -> int:
        return int(self.options.get("max_pages", 5))


def end_of_day(d: date, tz: ZoneInfo = TZ) -> datetime:
    """Son başvuru günü yerel saatle günün sonuna kadar geçerli sayılır."""
    return datetime.combine(d, time(23, 59), tzinfo=tz)


def parse_tr_date(
    text: str | None,
    now: datetime | None = None,
    *,
    future: bool = True,
    tz: ZoneInfo = TZ,
) -> datetime | None:
    """Türkçe tarih ifadelerini ayrıştırır.

    "16.12.2026", "13 Kasım", "13 Kasım 2026", "Bugün", "Yarın", "Dün",
    "Son 11 Gün" (bugünden itibaren kalan gün), "2 gün önce", "3 hafta önce", "1 ay önce".

    Yılı yazılmamış tarihlerde `future=True` ise bugünden önceki bir gün gelecek yıla atanır
    (son başvuru tarihleri için); `future=False` ise gelecekteki bir gün geçen yıla atanır
    (yayın tarihleri için). Saat dilimi bilgili bir datetime (gün sonu) döner.
    """
    if not text:
        return None
    s = tr_fold(text)
    today = (now or utcnow()).astimezone(tz).date()

    if m := _NUMERIC.search(text):
        day, month, year = (int(g) for g in m.groups())
        return _safe(year, month, day, tz)
    if re.search(r"\bbugun\b", s):
        return end_of_day(today, tz)
    if re.search(r"\byarin\b", s):
        return end_of_day(today + timedelta(days=1), tz)
    if re.search(r"\bdun\b", s):
        return end_of_day(today - timedelta(days=1), tz)
    if m := _DAYS_LEFT.search(s):
        return end_of_day(today + timedelta(days=int(m.group(1))), tz)
    if m := _AGO.search(s):
        n, unit = int(m.group(1)), m.group(2)
        days = n * {"gun": 1, "hafta": 7, "ay": 30}[unit]
        return end_of_day(today - timedelta(days=days), tz)
    for m in _DAY_MONTH.finditer(s):
        month = MONTHS.get(m.group(2))
        if month is None:
            continue
        day = int(m.group(1))
        if m.group(3):
            return _safe(int(m.group(3)), month, day, tz)
        result = _safe(today.year, month, day, tz)
        if result is None:
            return None
        if future and result.date() < today:
            return _safe(today.year + 1, month, day, tz)
        if not future and result.date() > today:
            return _safe(today.year - 1, month, day, tz)
        return result
    return None


def _safe(year: int, month: int, day: int, tz: ZoneInfo) -> datetime | None:
    try:
        return end_of_day(date(year, month, day), tz)
    except ValueError:
        return None


def trailing_id(url: str) -> str | None:
    """`/ilan-adi-121847` → "121847"."""
    m = _TRAILING_ID.search(url)
    return m.group(1) if m else None


def squash(text: str | None) -> str:
    return " ".join((text or "").split())

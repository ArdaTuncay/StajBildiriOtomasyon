"""İlan puanlama, 0–100 (docs/RAPOR.md §7.3).

Staj:     40·alaka + 20·konum + 15·tazelik + 10·son başvuru + 10·kaynak + 5·zorunlu staj
Etkinlik: 40·alaka + 20·konum + 15·yakınlık + 10·son başvuru + 10·kaynak + 5
Haber:    40·alaka + 15        + 15·tazelik + 5             + 10·kaynak + 5
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from stajbot.models import ItemType

SOURCE_RELIABILITY: dict[str, int] = {
    # Şirketin kendi ilan sistemi: en güvenilir
    "greenhouse": 10,
    "lever": 10,
    "smartrecruiters": 10,
    "workable": 10,
    "company": 10,
    # Öğrenci/kariyer platformları
    "youthall": 9,
    "kariyerkapisi": 9,
    "gdg": 9,
    "kariyernet": 8,
    "toptalent": 8,
    "anbean": 8,
    "coderspace": 8,
    "techcareer": 8,
    "kommunity": 8,
    "meetup": 7,
    "devpost": 7,
    "gmail_alerts": 7,
    "rss": 6,
}
DEFAULT_RELIABILITY = 6


def source_reliability(sources: Iterable[str]) -> float:
    values = [SOURCE_RELIABILITY.get(s.split(":", 1)[0], DEFAULT_RELIABILITY) for s in sources]
    if not values:
        return DEFAULT_RELIABILITY
    # Birden fazla kaynakta görülen ilan daha güvenilir
    return min(10.0, max(values) + 2 * (len(values) - 1))


def _freshness(posted_at: datetime | None, now: datetime) -> float:
    if posted_at is None:
        return 8
    age = now - posted_at
    if age <= timedelta(days=3):
        return 15
    if age <= timedelta(days=7):
        return 10
    if age <= timedelta(days=21):
        return 5
    return 0


def _deadline(deadline: datetime | None, now: datetime) -> float:
    if deadline is None:
        return 5
    if deadline < now:
        return 0
    if deadline - now <= timedelta(days=30):
        return 10  # yakında kapanıyor: önemli
    return 7


def _event_timing(event_start: datetime | None, now: datetime) -> float:
    if event_start is None:
        return 5
    if event_start < now:
        return 0
    delta = event_start - now
    if delta <= timedelta(days=14):
        return 15
    if delta <= timedelta(days=60):
        return 10
    return 5


def compute_score(
    *,
    type: ItemType,
    relevance: float,
    has_location: bool,
    sources: Iterable[str],
    now: datetime,
    posted_at: datetime | None = None,
    deadline: datetime | None = None,
    event_start: datetime | None = None,
    is_mandatory_internship: bool | None = None,
) -> float:
    if type is ItemType.IRRELEVANT:
        return 0.0
    rel = 40 * max(0.0, min(1.0, relevance))
    reliability = source_reliability(sources)

    if type is ItemType.INTERNSHIP:
        location = 20 if has_location else 10
        mandatory = {True: 5, None: 2, False: 0}[is_mandatory_internship]
        total = (
            rel + location + _freshness(posted_at, now) + _deadline(deadline, now)
            + reliability + mandatory
        )  # fmt: skip
    elif type is ItemType.EVENT:
        location = 20 if has_location else 10
        total = rel + location + _event_timing(event_start, now) + _deadline(deadline, now)
        total += reliability + 5
    else:  # NEWS
        total = rel + 15 + _freshness(posted_at, now) + 5 + reliability + 5

    return round(max(0.0, min(100.0, total)), 1)

"""Veri sözleşmeleri (docs/RAPOR.md §5).

Bu dosya tüm modüllerin ortak dilidir. Alan eklemek/çıkarmak diğer modülleri etkiler;
değişiklikleri dikkatli ve geriye uyumlu yap.

Tarih kuralı: tüm `datetime` değerleri saat dilimi bilgili (aware) olmalıdır.
Saklama UTC'dir; kullanıcıya gösterirken Europe/Istanbul'a çevrilir.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

MAX_DESCRIPTION_CHARS = 4000


def utcnow() -> datetime:
    return datetime.now(UTC)


class ItemType(StrEnum):
    INTERNSHIP = "internship"
    EVENT = "event"
    NEWS = "news"
    IRRELEVANT = "irrelevant"


class WorkMode(StrEnum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class NotifyMode(StrEnum):
    INSTANT = "instant"
    DAILY = "daily"
    WEEKLY = "weekly"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class Feedback(StrEnum):
    SAVED = "saved"
    APPLIED = "applied"
    DISMISSED = "dismissed"


def _require_aware(name: str, value: datetime | None) -> None:
    if value is not None and value.tzinfo is None:
        raise ValueError(f"{name} saat dilimi bilgisi içermeli (naive datetime kabul edilmez)")


@dataclass(kw_only=True)
class RawItem:
    """Bir toplayıcının ürettiği ham kayıt."""

    source: str  # "kariyernet", "greenhouse:trendyol" ...
    url: str  # ilanın/etkinliğin orijinal linki
    title: str
    external_id: str | None = None
    company: str | None = None
    location_text: str | None = None  # ham konum metni: "İstanbul (Avrupa) / Hibrit"
    description: str | None = None  # düz metin
    posted_at: datetime | None = None
    deadline: datetime | None = None
    event_start: datetime | None = None
    hint_type: ItemType | None = None  # kaynak türü biliyorsa (etkinlik sitesi → EVENT)
    tags: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)  # hata ayıklama için ham veri

    def __post_init__(self) -> None:
        self.source = self.source.strip()
        self.url = self.url.strip()
        self.title = " ".join(self.title.split())
        if not self.source:
            raise ValueError("source boş olamaz")
        if not self.url.startswith(("http://", "https://")):
            raise ValueError(f"url http(s) ile başlamalı: {self.url!r}")
        if not self.title:
            raise ValueError("title boş olamaz")
        if self.description and len(self.description) > MAX_DESCRIPTION_CHARS:
            self.description = self.description[:MAX_DESCRIPTION_CHARS]
        for name in ("posted_at", "deadline", "event_start"):
            _require_aware(name, getattr(self, name))


@dataclass(kw_only=True)
class Item(RawItem):
    """Pipeline'dan geçmiş, veritabanına yazılan kayıt."""

    type: ItemType
    fingerprint: str
    cities: list[str] = field(default_factory=list)  # normalize il adları; uzaktan ise boş olabilir
    work_mode: WorkMode = WorkMode.UNKNOWN
    is_mandatory_internship: bool | None = None
    is_long_term: bool | None = None
    score: float = 0.0  # 0–100
    sources: list[str] = field(default_factory=list)  # aynı ilanın bulunduğu tüm kaynaklar
    first_seen_at: datetime = field(default_factory=utcnow)
    last_seen_at: datetime = field(default_factory=utcnow)
    id: int | None = None

    def __post_init__(self) -> None:
        # slots kullanılmadığı için super() güvenli, ama açık çağrı daha net
        RawItem.__post_init__(self)
        if not self.fingerprint:
            raise ValueError("fingerprint boş olamaz")
        if not 0 <= self.score <= 100:
            raise ValueError(f"score 0–100 arasında olmalı: {self.score}")
        if not self.sources:
            self.sources = [self.source]
        _require_aware("first_seen_at", self.first_seen_at)
        _require_aware("last_seen_at", self.last_seen_at)

    @classmethod
    def from_raw(cls, raw: RawItem, **extra: Any) -> Item:
        base = {f.name: _copy(getattr(raw, f.name)) for f in dataclasses.fields(RawItem)}
        base.update(extra)
        return cls(**base)


def _copy(value: Any) -> Any:
    if isinstance(value, list):
        return list(value)
    if isinstance(value, dict):
        return dict(value)
    return value


@dataclass(kw_only=True)
class UserPrefs:
    chat_id: int
    cities: list[str] = field(default_factory=list)
    include_remote: bool = True
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    types: list[ItemType] = field(
        default_factory=lambda: [ItemType.INTERNSHIP, ItemType.EVENT, ItemType.NEWS]
    )
    mode: NotifyMode = NotifyMode.INSTANT
    digest_hour: int = 9  # özet modu gönderim saati (0–23, Europe/Istanbul)
    quiet_start: int | None = None  # sessiz saat başlangıcı (0–23)
    quiet_end: int | None = None
    score_threshold: float = 50.0
    is_active: bool = True
    created_at: datetime = field(default_factory=utcnow)

    def __post_init__(self) -> None:
        for name in ("digest_hour", "quiet_start", "quiet_end"):
            v = getattr(self, name)
            if v is not None and not 0 <= v <= 23:
                raise ValueError(f"{name} 0–23 arasında olmalı: {v}")
        self.types = [ItemType(t) for t in self.types]
        self.mode = NotifyMode(self.mode)


@dataclass(kw_only=True)
class Delivery:
    id: int
    chat_id: int
    item_id: int
    status: DeliveryStatus = DeliveryStatus.PENDING
    created_at: datetime = field(default_factory=utcnow)
    sent_at: datetime | None = None
    message_id: int | None = None
    feedback: Feedback | None = None
    error: str | None = None


@dataclass(kw_only=True)
class SourceRun:
    source: str
    started_at: datetime
    finished_at: datetime | None = None
    ok: bool = False
    item_count: int = 0
    new_count: int = 0
    error: str | None = None
    id: int | None = None

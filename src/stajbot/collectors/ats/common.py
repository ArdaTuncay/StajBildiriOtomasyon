"""ATS (Greenhouse, Lever, SmartRecruiters, Workable) toplayıcıları için ortak parçalar.

Şirket listesi `data/companies.yaml` dosyasındadır. Her ATS toplayıcısı tek koşuda kendi
listesindeki tüm şirketleri tarar; bir şirketin hatası diğerlerini durdurmaz.
"""

from __future__ import annotations

import asyncio
import logging
import re
from abc import abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from stajbot.collectors.base import BaseCollector
from stajbot.collectors.http import HttpError
from stajbot.config import DATA_DIR, load_yaml
from stajbot.models import RawItem
from stajbot.pipeline.location import default_resolver
from stajbot.pipeline.normalize import has_keyword, keyword_pattern, tr_fold

log = logging.getLogger(__name__)

COMPANIES_FILE = DATA_DIR / "companies.yaml"
# api.lever.co bazı ağlardan ~10 KB/sn hızla yanıt veriyor; 2,7 MB'lık pano ~4 dk sürebilir
DEFAULT_COMPANY_TIMEOUT = 600.0
_TURKEY_WORDS = keyword_pattern(["turkey", "turkiye", "türkiye", "tr"])


class CollectorError(Exception):
    """Toplayıcı hiçbir kaynaktan veri alamadı."""


@dataclass(frozen=True)
class CompanyEntry:
    slug: str
    name: str
    # True: şirketin tüm ilanları Türkiye'de (yerel şirket) → konum filtresi uygulanmaz
    tr_only: bool = False
    # İlanda konum yoksa/bozuksa kullanılacak konum (ör. "İstanbul")
    default_location: str | None = None
    # Lever için: "global" (api.lever.co) veya "eu" (api.eu.lever.co)
    region: str = "global"


def load_companies(ats: str, path: Path | None = None) -> list[CompanyEntry]:
    data = load_yaml(path or COMPANIES_FILE) or {}
    entries = data.get(ats) or []
    return [
        CompanyEntry(
            slug=str(e["slug"]),
            name=str(e["name"]),
            tr_only=bool(e.get("tr_only")),
            default_location=e.get("default_location"),
            region=str(e.get("region") or "global"),
        )
        for e in entries
    ]


def with_default_location(location_text: str | None, company: CompanyEntry) -> str | None:
    """Konum metninde il yoksa şirketin varsayılan konumunu ekler."""
    if company.default_location and not default_resolver().find_cities(location_text):
        return (
            f"{location_text} / {company.default_location}"
            if location_text
            else (company.default_location)
        )
    return location_text


@lru_cache(maxsize=1)
def _internship_pattern() -> re.Pattern[str] | None:
    keywords = load_yaml(DATA_DIR / "keywords.yaml")
    return keyword_pattern(keywords.get("internship") or [])


def looks_like_internship(*texts: str | None) -> bool:
    """Başlık/departman/çalışma tipi metinlerinden herhangi biri staj sinyali içeriyor mu?"""
    pattern = _internship_pattern()
    return any(has_keyword(pattern, tr_fold(t)) for t in texts if t)


def is_turkey_location(*texts: str | None) -> bool:
    for text in texts:
        if not text:
            continue
        if default_resolver().find_cities(text) or has_keyword(_TURKEY_WORDS, tr_fold(text)):
            return True
    return False


def from_millis(ms: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def from_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class ATSCollector(BaseCollector):
    """Şirket listesini dolaşan ortak ATS toplayıcısı."""

    ats: ClassVar[str]
    default_interval_minutes = 180
    # Yalnızca TR staj ilanları döndüğü için sezon dışında 0 sonuç normaldir → "0 kayıt" alarmı yok
    # (hata alarmı geçerli). Okuyan: scheduler.alert_on_empty
    alert_on_empty: ClassVar[bool] = False

    def companies(self) -> list[CompanyEntry]:
        path = self.options.get("companies_file")
        return load_companies(self.ats, Path(path) if path else None)

    async def fetch(self) -> list[RawItem]:
        companies = self.companies()
        # Aynı anda en fazla N şirket (istek başlangıçları HttpClient'ta yine aralıklı)
        semaphore = asyncio.Semaphore(int(self.options.get("max_concurrency", 3)))
        timeout = float(self.options.get("company_timeout_seconds", DEFAULT_COMPANY_TIMEOUT))
        failures: list[str] = []

        async def one(company: CompanyEntry) -> list[RawItem]:
            async with semaphore:
                try:
                    found = await asyncio.wait_for(self.fetch_company(company), timeout)
                except TimeoutError:
                    failures.append(f"{company.slug}: {timeout:.0f} sn'de tamamlanmadı")
                    self.log.warning("%s/%s zaman aşımı (%.0f sn)", self.ats, company.slug, timeout)
                    return []
                except (HttpError, ValueError, KeyError, TypeError) as exc:
                    failures.append(f"{company.slug}: {exc}")
                    self.log.warning("%s/%s alınamadı: %s", self.ats, company.slug, exc)
                    return []
            self.log.debug("%s/%s: %d staj ilanı", self.ats, company.slug, len(found))
            return found

        results = await asyncio.gather(*(one(c) for c in companies))
        if companies and len(failures) == len(companies):
            raise CollectorError(f"{self.ats}: tüm şirketler başarısız → {failures[:3]}")
        return [item for found in results for item in found]

    @abstractmethod
    async def fetch_company(self, company: CompanyEntry) -> list[RawItem]:
        """Tek şirketin staj ilanlarını döner (staj olmayanlar ve yurt dışı elenmiş)."""

    def keep(
        self, company: CompanyEntry, texts: list[str | None], locations: list[str | None]
    ) -> bool:
        if not looks_like_internship(*texts):
            return False
        return company.tr_only or is_turkey_location(*locations)

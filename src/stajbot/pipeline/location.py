"""Konum metninden il ve çalışma şekli (uzaktan/hibrit/ofis) tespiti."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from stajbot.config import DATA_DIR, load_yaml
from stajbot.models import WorkMode
from stajbot.pipeline.normalize import has_keyword, keyword_pattern, tr_fold

DESCRIPTION_SCAN_CHARS = 1500


@dataclass(frozen=True)
class LocationResult:
    cities: list[str]
    work_mode: WorkMode


class LocationResolver:
    def __init__(self, locations: dict[str, Any], work_mode_keywords: dict[str, list[str]]) -> None:
        provinces: list[str] = locations["provinces"]
        self.provinces = list(provinces)
        alias_map: dict[str, str] = {tr_fold(p): p for p in provinces}
        for province, aliases in (locations.get("aliases") or {}).items():
            if province not in provinces:
                raise ValueError(f"locations_tr.yaml: bilinmeyen il {province!r}")
            for alias in aliases:
                alias_map[tr_fold(alias)] = province
        ambiguous = {tr_fold(a) for a in locations.get("ambiguous_in_title") or []}

        self._alias_map = alias_map
        self._full = _alias_regex(alias_map)
        self._title = _alias_regex(a for a in alias_map if a not in ambiguous)
        self._province_by_fold = {tr_fold(p): p for p in provinces}

        wm = work_mode_keywords
        self._remote = keyword_pattern(wm.get("remote", []))
        self._hybrid = keyword_pattern(wm.get("hybrid", []))
        self._onsite = keyword_pattern(wm.get("onsite", []))
        self._remote_strong = keyword_pattern(wm.get("remote_strong", []))
        self._hybrid_strong = keyword_pattern(wm.get("hybrid_strong", []))

    # ----------------------------------------------------------------- public

    def find_cities(self, text: str | None, *, strict: bool = False) -> list[str]:
        """Metindeki illeri geçiş sırasıyla döner. `strict=True` belirsiz kelimeleri atlar."""
        if not text:
            return []
        folded = tr_fold(text)
        pattern = self._title if strict else self._full
        found: dict[str, None] = {}
        for m in pattern.finditer(folded):
            found.setdefault(self._alias_map[_squash(m.group(0))], None)
        return list(found)

    def normalize_city(self, name: str) -> str | None:
        """Kullanıcı girdisini resmi il adına çevirir ("istanbul" → "İstanbul")."""
        folded = tr_fold(name)
        return self._province_by_fold.get(folded) or self._alias_map.get(folded)

    def city_tokens(self) -> frozenset[str]:
        """Tek kelimelik tüm il/ilçe adları (dedup başlık temizliği için)."""
        return frozenset(a for a in self._alias_map if " " not in a)

    def resolve(
        self,
        location_text: str | None,
        title: str | None = None,
        description: str | None = None,
    ) -> LocationResult:
        cities = self.find_cities(location_text)
        if not cities:
            cities = self.find_cities(title, strict=True)

        head = tr_fold(f"{location_text or ''} {title or ''}")
        mode = self._mode(head)
        if mode is WorkMode.UNKNOWN and description:
            body = tr_fold(description[:DESCRIPTION_SCAN_CHARS])
            if has_keyword(self._remote_strong, body):
                mode = WorkMode.REMOTE
            elif has_keyword(self._hybrid_strong, body):
                mode = WorkMode.HYBRID
        return LocationResult(cities=cities, work_mode=mode)

    # ---------------------------------------------------------------- private

    def _mode(self, folded: str) -> WorkMode:
        # "Hibrit (uzaktan + ofis)" gibi metinlerde hibrit öncelikli
        if has_keyword(self._hybrid, folded):
            return WorkMode.HYBRID
        if has_keyword(self._remote, folded):
            return WorkMode.REMOTE
        if has_keyword(self._onsite, folded):
            return WorkMode.ONSITE
        return WorkMode.UNKNOWN


def _alias_regex(aliases: Iterable[str]) -> re.Pattern[str]:
    parts = sorted(aliases, key=len, reverse=True)
    body = "|".join(r"\s+".join(re.escape(w) for w in a.split()) for a in parts)
    return re.compile(r"(?<![a-z0-9])(?:" + body + r")(?![a-z0-9])")


def _squash(text: str) -> str:
    return " ".join(text.split())


@lru_cache(maxsize=1)
def default_resolver() -> LocationResolver:
    locations = load_yaml(DATA_DIR / "locations_tr.yaml")
    keywords = load_yaml(DATA_DIR / "keywords.yaml")
    return LocationResolver(locations, keywords.get("work_mode", {}))

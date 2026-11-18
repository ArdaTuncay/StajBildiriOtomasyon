"""Kural tabanlı sınıflandırma: staj / etkinlik / haber / alakasız (docs/RAPOR.md §7.2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from stajbot.config import DATA_DIR, load_yaml
from stajbot.models import ItemType
from stajbot.pipeline.normalize import (
    find_keywords,
    has_keyword,
    keyword_pattern,
    tr_fold,
    tr_lower,
)

BODY_SCAN_CHARS = 3000
MAX_TAGS = 8


@dataclass(frozen=True)
class Classification:
    type: ItemType
    relevance: float  # 0–1: türün ne kadar kesin olduğu / yazılımla ne kadar ilgili olduğu
    is_software: bool = False
    is_mandatory_internship: bool | None = None
    is_long_term: bool | None = None
    tags: list[str] = field(default_factory=list)


class Classifier:
    def __init__(self, keywords: dict[str, Any]) -> None:
        def p(key: str) -> re.Pattern[str] | None:
            return keyword_pattern(keywords.get(key) or [])

        self._internship = p("internship")
        self._software = p("software")
        self._software_title = p("software_title_only")
        self._negative = p("negative")
        self._event = p("event")
        self._news = p("news")
        self._mandatory = p("mandatory")
        self._long_term = p("long_term")
        self._symbols = [s.lower() for s in keywords.get("software_symbols") or []]

    def classify(
        self,
        title: str,
        description: str | None = None,
        hint_type: ItemType | None = None,
    ) -> Classification:
        desc = (description or "")[:BODY_SCAN_CHARS]
        t = tr_fold(title)
        b = tr_fold(desc)
        both = f"{t} {b}"

        intern_title = has_keyword(self._internship, t)
        intern_body = has_keyword(self._internship, b)
        # güçlü sinyal: "yazılım", "backend", "C#" ... ; zayıf: "mühendis", "IT", "web" ...
        sw_title_strong = has_keyword(self._software, t) or self._has_symbol(title)
        sw_title = sw_title_strong or has_keyword(self._software_title, t)
        sw_body = has_keyword(self._software, b) or self._has_symbol(desc)
        sw_any = sw_title or sw_body
        neg_title = has_keyword(self._negative, t)
        event_title = has_keyword(self._event, t)
        news_title = has_keyword(self._news, t)
        news_body = has_keyword(self._news, b)

        tags = find_keywords(self._software, both)[:MAX_TAGS]
        extra = {
            "is_software": sw_any,
            "is_mandatory_internship": True if has_keyword(self._mandatory, both) else None,
            "is_long_term": True if has_keyword(self._long_term, both) else None,
            "tags": tags,
        }

        def result(type_: ItemType, relevance: float) -> Classification:
            return Classification(type=type_, relevance=relevance, **extra)

        # 1) Etkinlik kaynakları (Kommunity, GDG ...) zaten teknoloji odaklı
        if hint_type is ItemType.EVENT:
            if neg_title and not sw_any:
                return result(ItemType.IRRELEVANT, 0.0)
            return result(ItemType.EVENT, 1.0 if (sw_title or event_title) else 0.8)

        # 2) Haber kaynakları: staj/yazılım/etkinlikle ilgili olmalı, yoksa gürültü
        if hint_type is ItemType.NEWS:
            if intern_title or sw_title or event_title or news_title:
                return result(ItemType.NEWS, 0.9)
            if intern_body or sw_body or news_body:
                return result(ItemType.NEWS, 0.6)
            return result(ItemType.IRRELEVANT, 0.0)

        # 3) İlan kaynakları
        if intern_title or hint_type is ItemType.INTERNSHIP:
            # "Makine Mühendisliği Stajyeri": zayıf sinyal ("mühendis") olumsuz alanı ezemez
            if neg_title and not sw_title_strong:
                return result(ItemType.IRRELEVANT, 0.0)
            # "Staj Seferberliği başvuru dönemi": ilan değil, duyuru
            if news_title and not sw_title:
                return result(ItemType.NEWS, 0.8)
            if sw_title:
                return result(ItemType.INTERNSHIP, 1.0)
            if sw_body:
                return result(ItemType.INTERNSHIP, 0.75)
            # "2027 Yaz Staj Programı" gibi genel ilanlar: alan belirtilmemiş, düşük güven
            return result(ItemType.INTERNSHIP, 0.4)

        if event_title:
            return result(ItemType.EVENT, 0.7) if sw_any else result(ItemType.IRRELEVANT, 0.0)

        # Başlık "Backend Developer", açıklamada "stajyer" geçiyor
        if intern_body and sw_title and not neg_title:
            return result(ItemType.INTERNSHIP, 0.6)

        if news_title and (sw_any or intern_body):
            return result(ItemType.NEWS, 0.6)

        # Tam zamanlı işler vb. staj arayan biri için alakasız
        return result(ItemType.IRRELEVANT, 0.0)

    def _has_symbol(self, text: str) -> bool:
        if not text:
            return False
        low = tr_lower(text)
        return any(sym in low for sym in self._symbols)


@lru_cache(maxsize=1)
def default_classifier() -> Classifier:
    return Classifier(load_yaml(DATA_DIR / "keywords.yaml"))

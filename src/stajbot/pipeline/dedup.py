"""Tekrar eden ilanların tespiti (docs/RAPOR.md §5.5).

İki aşama:
1. Kesin: `make_fingerprint` aynıysa aynı kayıttır (DB'de unique).
2. Bulanık: aynı şirket + benzer başlık + ortak şehir → `find_duplicate`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import datetime

from rapidfuzz import fuzz

from stajbot.models import Item, ItemType
from stajbot.pipeline.normalize import tr_fold, url_host

FUZZY_THRESHOLD = 90

# Farklı yazımları aynı token'a indir: "Stajyer", "Intern", "Internship" → "intern"
_INTERN_WORDS = frozenset(
    {"intern", "interns", "internship", "internships", "trainee", "trainees", "werkstudent"}
)
# Başlıktan atılan, ilanı ayırt etmeyen kelimeler
_TITLE_NOISE = frozenset(
    {
        "zorunlu", "gonullu", "uzun", "donem", "donemli", "part", "time", "full", "tam", "yari",
        "zamanli", "hibrit", "hybrid", "remote", "uzaktan", "ofis", "onsite", "ve", "and", "for",
        "icin", "the", "a", "an", "of", "ilani", "pozisyonu", "position", "turkiye", "turkey",
        "tr", "m", "f", "k", "e", "kadin", "erkek",
    }
)  # fmt: skip
_COMPANY_NOISE = frozenset(
    {
        "a", "s", "as", "anonim", "sirketi", "sirket", "ltd", "sti", "limited", "inc", "llc",
        "gmbh", "corp", "corporation", "co", "company", "teknoloji", "teknolojileri",
        "technology", "technologies", "tech", "yazilim", "bilisim", "turkiye", "turkey", "tr",
        "hizmetleri", "ve", "tic", "san", "ticaret", "sanayi", "group", "grup", "holding",
    }
)  # fmt: skip


def norm_company(company: str | None) -> str:
    if not company:
        return ""
    tokens = [t for t in tr_fold(company).split() if t not in _COMPANY_NOISE]
    return " ".join(tokens) or tr_fold(company)


def norm_title(title: str, city_tokens: Iterable[str] = ()) -> str:
    drop = _TITLE_NOISE | frozenset(city_tokens)
    tokens: set[str] = set()
    for tok in tr_fold(title).split():
        if tok.startswith(("staj", "stajer")) or tok in _INTERN_WORDS:
            tokens.add("intern")
        elif tok not in drop:
            tokens.add(tok)
    # sıralı: "Stajyer - Backend" ile "Backend Stajyeri" aynı olsun
    return " ".join(sorted(tokens))


def make_fingerprint(
    *,
    title: str,
    company: str | None,
    cities: Iterable[str],
    url: str,
    type: ItemType,
    event_start: datetime | None = None,
    city_tokens: Iterable[str] = (),
) -> str:
    company_key = norm_company(company) or url_host(url)
    parts = [
        company_key,
        norm_title(title, city_tokens),
        ",".join(sorted(tr_fold(c) for c in cities)),
    ]
    if type is ItemType.EVENT and event_start is not None:
        # Aylık tekrarlanan "Python İstanbul Meetup" gibi etkinlikler ayrı kayıt olsun
        parts.append(event_start.date().isoformat())
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def is_fuzzy_duplicate(a: Item, b: Item, city_tokens: Iterable[str] = ()) -> bool:
    if a.type is not b.type or a.type is ItemType.IRRELEVANT:
        return False
    ca, cb = norm_company(a.company), norm_company(b.company)
    if not ca or ca != cb:
        return False
    if a.cities and b.cities and not set(a.cities) & set(b.cities):
        return False
    if a.type is ItemType.EVENT:
        da = a.event_start.date() if a.event_start else None
        db = b.event_start.date() if b.event_start else None
        if da != db:
            return False
    ratio = fuzz.token_sort_ratio(
        norm_title(a.title, city_tokens), norm_title(b.title, city_tokens)
    )
    return ratio >= FUZZY_THRESHOLD


def find_duplicate(
    candidate: Item, pool: Iterable[Item], city_tokens: Iterable[str] = ()
) -> Item | None:
    tokens = frozenset(city_tokens)
    for existing in pool:
        if existing is candidate or (candidate.id is not None and existing.id == candidate.id):
            continue
        if is_fuzzy_duplicate(candidate, existing, tokens):
            return existing
    return None

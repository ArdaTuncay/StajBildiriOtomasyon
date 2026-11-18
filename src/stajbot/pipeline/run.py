"""İşleme hattı orkestrasyonu.

pipeline = Pipeline()
new_items, stats = await pipeline.process(db, raw_items)   # yalnızca YENİ ve ilgili item'lar
created = await match_users(db, new_items)                 # deliveries tablosuna "pending"
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from stajbot.db import Database, repo
from stajbot.models import Item, ItemType, RawItem, UserPrefs, WorkMode, utcnow
from stajbot.pipeline.classify import Classifier, default_classifier
from stajbot.pipeline.dedup import find_duplicate, make_fingerprint
from stajbot.pipeline.location import LocationResolver, default_resolver
from stajbot.pipeline.normalize import (
    canonical_url,
    clean_text,
    has_keyword,
    keyword_pattern,
    tr_fold,
)
from stajbot.pipeline.score import compute_score

log = logging.getLogger(__name__)

FUZZY_WINDOW = timedelta(days=30)
FUZZY_POOL_LIMIT = 5000
# Şehri bilinmeyen staj/etkinlikler için ek puan şartı (gürültüyü azaltır)
UNKNOWN_CITY_PENALTY = 10


@dataclass
class ProcessStats:
    total: int = 0
    invalid: int = 0
    expired: int = 0
    duplicates: int = 0
    irrelevant: int = 0
    new: int = 0

    def __str__(self) -> str:
        return (
            f"toplam={self.total} yeni={self.new} tekrar={self.duplicates} "
            f"alakasız={self.irrelevant} süresi_geçmiş={self.expired} geçersiz={self.invalid}"
        )


def is_expired(item: Item, now: datetime) -> bool:
    if item.deadline is not None and item.deadline < now:
        return True
    return item.type is ItemType.EVENT and item.event_start is not None and item.event_start < now


class Pipeline:
    def __init__(
        self,
        resolver: LocationResolver | None = None,
        classifier: Classifier | None = None,
    ) -> None:
        self.resolver = resolver or default_resolver()
        self.classifier = classifier or default_classifier()
        self._city_tokens = self.resolver.city_tokens()

    def enrich(self, raw: RawItem, now: datetime | None = None) -> Item:
        """Tek bir ham kaydı (DB'ye dokunmadan) zenginleştirilmiş `Item`'a çevirir."""
        now = now or utcnow()
        title = clean_text(raw.title) or raw.title
        description = clean_text(raw.description)
        location_text = clean_text(raw.location_text)
        url = canonical_url(raw.url)

        loc = self.resolver.resolve(location_text, title, description)
        cls = self.classifier.classify(title, description, raw.hint_type)

        fingerprint = make_fingerprint(
            title=title,
            company=raw.company,
            cities=loc.cities,
            url=url,
            type=cls.type,
            event_start=raw.event_start,
            city_tokens=self._city_tokens,
        )
        tags = list(dict.fromkeys([*raw.tags, *cls.tags]))
        score = compute_score(
            type=cls.type,
            relevance=cls.relevance,
            has_location=bool(loc.cities) or loc.work_mode is WorkMode.REMOTE,
            sources=[raw.source],
            now=now,
            posted_at=raw.posted_at,
            deadline=raw.deadline,
            event_start=raw.event_start,
            is_mandatory_internship=cls.is_mandatory_internship,
        )
        return Item.from_raw(
            raw,
            title=title,
            description=description,
            location_text=location_text,
            url=url,
            type=cls.type,
            fingerprint=fingerprint,
            cities=loc.cities,
            work_mode=loc.work_mode,
            is_mandatory_internship=cls.is_mandatory_internship,
            is_long_term=cls.is_long_term,
            score=score,
            tags=tags,
            sources=[raw.source],
            first_seen_at=now,
            last_seen_at=now,
        )

    async def process(
        self, db: Database, raw_items: Sequence[RawItem], now: datetime | None = None
    ) -> tuple[list[Item], ProcessStats]:
        """Ham kayıtları işler ve DB'ye yazar. Yalnızca yeni ve ilgili item'ları döner."""
        now = now or utcnow()
        stats = ProcessStats(total=len(raw_items))

        enriched: list[Item] = []
        for raw in raw_items:
            try:
                enriched.append(self.enrich(raw, now))
            except (ValueError, TypeError) as exc:
                stats.invalid += 1
                log.warning("geçersiz kayıt atlandı (%s): %s", raw.source, exc)

        new_items: list[Item] = []
        async with db.session() as s:
            pool = await repo.recent_items(s, now - FUZZY_WINDOW, limit=FUZZY_POOL_LIMIT)
            for item in enriched:
                if is_expired(item, now):
                    stats.expired += 1
                    continue

                existing = await repo.get_item_by_fingerprint(s, item.fingerprint)
                if existing is not None:
                    upgraded = (
                        existing.type is ItemType.IRRELEVANT
                        and item.type is not ItemType.IRRELEVANT
                    )
                    if upgraded:
                        saved = await repo.reclassify_item(s, item)
                        if saved is not None:
                            stats.new += 1
                            new_items.append(saved)
                            continue
                    await repo.upsert_item(s, item)  # kaynakları birleştirir
                    stats.duplicates += 1
                    continue

                if item.type is not ItemType.IRRELEVANT:
                    dup = find_duplicate(item, pool, self._city_tokens)
                    if dup is not None and dup.id is not None:
                        await repo.merge_item_sources(s, dup.id, item.sources)
                        stats.duplicates += 1
                        continue

                saved, _ = await repo.upsert_item(s, item)
                pool.append(saved)
                if saved.type is ItemType.IRRELEVANT:
                    stats.irrelevant += 1
                else:
                    stats.new += 1
                    new_items.append(saved)

        log.info("pipeline: %s", stats)
        return new_items, stats


# ------------------------------------------------------------------ eşleştirme


def user_matches(
    user: UserPrefs,
    item: Item,
    now: datetime | None = None,
    resolver: LocationResolver | None = None,
) -> bool:
    """Bu item bu kullanıcıya gönderilmeli mi?"""
    now = now or utcnow()
    if item.type is ItemType.IRRELEVANT or item.type not in user.types:
        return False
    if is_expired(item, now):
        return False

    head = tr_fold(" ".join([item.title, item.company or "", " ".join(item.tags)]))
    if has_keyword(keyword_pattern(user.exclude_keywords), head):
        return False
    if item.type is ItemType.INTERNSHIP and user.include_keywords:
        full = f"{head} {tr_fold(item.description or '')}"
        if not has_keyword(keyword_pattern(user.include_keywords), full):
            return False

    threshold = user.score_threshold
    user_cities = _normalize_cities(user.cities, resolver)
    item_cities = {tr_fold(c) for c in item.cities}

    if item.work_mode is WorkMode.REMOTE:
        location_ok = user.include_remote or bool(item_cities & user_cities)
    elif item_cities:
        location_ok = not user_cities or bool(item_cities & user_cities)
    else:
        # Şehir bilinmiyor: haberler için sorun değil, diğerleri daha yüksek puan ister
        location_ok = True
        if user_cities and item.type is not ItemType.NEWS:
            threshold += UNKNOWN_CITY_PENALTY

    return location_ok and item.score >= threshold


def _normalize_cities(cities: Iterable[str], resolver: LocationResolver | None) -> set[str]:
    resolver = resolver or default_resolver()
    out: set[str] = set()
    for c in cities:
        official = resolver.normalize_city(c) or c
        out.add(tr_fold(official))
    return out


async def match_users(db: Database, items: Sequence[Item], now: datetime | None = None) -> int:
    """Yeni item'ları aktif kullanıcılarla eşleştirir; oluşturulan gönderim sayısını döner."""
    if not items:
        return 0
    now = now or utcnow()
    created = 0
    async with db.session() as s:
        users = await repo.list_active_users(s)
        for item in items:
            if item.id is None:
                continue
            for user in users:
                if user_matches(user, item, now) and await repo.create_delivery(
                    s, user.chat_id, item.id
                ):
                    created += 1
    log.info("eşleştirme: %d item, %d kullanıcı → %d gönderim", len(items), len(users), created)
    return created

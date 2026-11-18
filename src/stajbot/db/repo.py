"""Veritabanı erişimi. Diğer modüller tablolara değil bu fonksiyonlara bağımlıdır.

Kullanım:
    db = Database(settings.env.database_url)
    await db.create_all()
    async with db.session() as s:          # blok sonunda commit, hata olursa rollback
        item, is_new = await upsert_item(s, item)
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from stajbot.db.schema import Base, DeliveryRow, ItemRow, SourceRunRow, UserRow
from stajbot.models import (
    Delivery,
    DeliveryStatus,
    Feedback,
    Item,
    ItemType,
    NotifyMode,
    SourceRun,
    UserPrefs,
    WorkMode,
    utcnow,
)


def _json_dumps(obj: Any) -> str:
    # raw alanında datetime vb. olabilir; str'e çevirerek güvenle sakla
    return json.dumps(obj, ensure_ascii=False, default=str)


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        kwargs: dict[str, Any] = {"echo": echo, "json_serializer": _json_dumps}
        if url.startswith("sqlite"):
            if ":memory:" in url or url.rstrip("/").endswith("sqlite+aiosqlite:"):
                kwargs["poolclass"] = StaticPool
                kwargs["connect_args"] = {"check_same_thread": False}
            else:
                _ensure_sqlite_dir(url)
        self.engine = create_async_engine(url, **kwargs)
        if url.startswith("sqlite"):
            event.listen(self.engine.sync_engine, "connect", _sqlite_pragmas)
        self._sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_all(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._sessionmaker() as s, s.begin():
            yield s

    async def dispose(self) -> None:
        await self.engine.dispose()


def _ensure_sqlite_dir(url: str) -> None:
    # sqlite+aiosqlite:///data/stajbot.db  → data/stajbot.db
    path = url.split(":///", 1)[-1]
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)


def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.close()


# ------------------------------------------------------------------ dönüşüm


def _item_to_row(item: Item) -> ItemRow:
    return ItemRow(
        fingerprint=item.fingerprint,
        type=item.type.value,
        source=item.source,
        external_id=item.external_id,
        url=item.url,
        title=item.title,
        company=item.company,
        location_text=item.location_text,
        description=item.description,
        cities=list(item.cities),
        work_mode=item.work_mode.value,
        is_mandatory_internship=item.is_mandatory_internship,
        is_long_term=item.is_long_term,
        posted_at=item.posted_at,
        deadline=item.deadline,
        event_start=item.event_start,
        hint_type=item.hint_type.value if item.hint_type else None,
        score=item.score,
        sources=list(item.sources),
        tags=list(item.tags),
        raw=dict(item.raw),
        first_seen_at=item.first_seen_at,
        last_seen_at=item.last_seen_at,
    )


def _row_to_item(row: ItemRow) -> Item:
    return Item(
        id=row.id,
        fingerprint=row.fingerprint,
        type=ItemType(row.type),
        source=row.source,
        external_id=row.external_id,
        url=row.url,
        title=row.title,
        company=row.company,
        location_text=row.location_text,
        description=row.description,
        cities=list(row.cities or []),
        work_mode=WorkMode(row.work_mode),
        is_mandatory_internship=row.is_mandatory_internship,
        is_long_term=row.is_long_term,
        posted_at=row.posted_at,
        deadline=row.deadline,
        event_start=row.event_start,
        hint_type=ItemType(row.hint_type) if row.hint_type else None,
        score=row.score,
        sources=list(row.sources or []),
        tags=list(row.tags or []),
        raw=dict(row.raw or {}),
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
    )


def _row_to_user(row: UserRow) -> UserPrefs:
    return UserPrefs(
        chat_id=row.chat_id,
        cities=list(row.cities or []),
        include_remote=row.include_remote,
        include_keywords=list(row.include_keywords or []),
        exclude_keywords=list(row.exclude_keywords or []),
        types=[ItemType(t) for t in (row.types or [])],
        mode=NotifyMode(row.mode),
        digest_hour=row.digest_hour,
        quiet_start=row.quiet_start,
        quiet_end=row.quiet_end,
        score_threshold=row.score_threshold,
        is_active=row.is_active,
        created_at=row.created_at,
    )


def _row_to_delivery(row: DeliveryRow) -> Delivery:
    return Delivery(
        id=row.id,
        chat_id=row.chat_id,
        item_id=row.item_id,
        status=DeliveryStatus(row.status),
        created_at=row.created_at,
        sent_at=row.sent_at,
        message_id=row.message_id,
        feedback=Feedback(row.feedback) if row.feedback else None,
        error=row.error,
    )


def _row_to_run(row: SourceRunRow) -> SourceRun:
    return SourceRun(
        id=row.id,
        source=row.source,
        started_at=row.started_at,
        finished_at=row.finished_at,
        ok=row.ok,
        item_count=row.item_count,
        new_count=row.new_count,
        error=row.error,
    )


# -------------------------------------------------------------------- items


async def get_item(s: AsyncSession, item_id: int) -> Item | None:
    row = await s.get(ItemRow, item_id)
    return _row_to_item(row) if row else None


async def get_item_by_fingerprint(s: AsyncSession, fingerprint: str) -> Item | None:
    row = await s.scalar(select(ItemRow).where(ItemRow.fingerprint == fingerprint))
    return _row_to_item(row) if row else None


async def upsert_item(s: AsyncSession, item: Item) -> tuple[Item, bool]:
    """Yeni ise ekler ve (item, True) döner.

    Aynı fingerprint varsa kaynak listesini birleştirir, `last_seen_at`'i günceller,
    eksik tarihleri tamamlar ve (mevcut item, False) döner.
    """
    row = await s.scalar(select(ItemRow).where(ItemRow.fingerprint == item.fingerprint))
    if row is None:
        row = _item_to_row(item)
        s.add(row)
        await s.flush()
        return _row_to_item(row), True

    merged = list(row.sources or [])
    for src in item.sources:
        if src not in merged:
            merged.append(src)
    row.sources = merged
    row.last_seen_at = max(row.last_seen_at, item.last_seen_at)
    for attr in ("deadline", "event_start", "posted_at", "company", "description"):
        if getattr(row, attr) is None and getattr(item, attr) is not None:
            setattr(row, attr, getattr(item, attr))
    await s.flush()
    return _row_to_item(row), False


async def reclassify_item(s: AsyncSession, item: Item) -> Item | None:
    """Aynı fingerprint'li mevcut kaydın tür/puan/etiket bilgilerini yeni sonuçla değiştirir.

    Örn. önce "alakasız" sayılan bir ilan başka kaynaktan staj olarak geldiğinde kullanılır.
    """
    row = await s.scalar(select(ItemRow).where(ItemRow.fingerprint == item.fingerprint))
    if row is None:
        return None
    row.type = item.type.value
    row.score = item.score
    row.tags = list(item.tags)
    row.work_mode = item.work_mode.value
    row.is_mandatory_internship = item.is_mandatory_internship
    row.is_long_term = item.is_long_term
    row.hint_type = item.hint_type.value if item.hint_type else None
    merged = list(row.sources or [])
    for src in item.sources:
        if src not in merged:
            merged.append(src)
    row.sources = merged
    row.last_seen_at = max(row.last_seen_at, item.last_seen_at)
    await s.flush()
    return _row_to_item(row)


async def merge_item_sources(s: AsyncSession, item_id: int, sources: list[str]) -> None:
    """Bulanık eşleşmeyle aynı olduğu anlaşılan bir ilanın kaynaklarını mevcut kayda ekler."""
    row = await s.get(ItemRow, item_id)
    if row is None:
        return
    merged = list(row.sources or [])
    for src in sources:
        if src not in merged:
            merged.append(src)
    row.sources = merged
    row.last_seen_at = utcnow()


async def recent_items(
    s: AsyncSession,
    since: datetime,
    *,
    type: ItemType | None = None,
    company: str | None = None,
    limit: int = 500,
) -> list[Item]:
    q = select(ItemRow).where(ItemRow.first_seen_at >= since)
    if type is not None:
        q = q.where(ItemRow.type == type.value)
    if company is not None:
        q = q.where(ItemRow.company == company)
    q = q.order_by(ItemRow.first_seen_at.desc()).limit(limit)
    return [_row_to_item(r) for r in (await s.scalars(q)).all()]


async def search_items(s: AsyncSession, text: str, *, limit: int = 20) -> list[Item]:
    pattern = f"%{text}%"
    q = (
        select(ItemRow)
        .where(
            (ItemRow.title.ilike(pattern))
            | (ItemRow.company.ilike(pattern))
            | (ItemRow.description.ilike(pattern))
        )
        .where(ItemRow.type != ItemType.IRRELEVANT.value)
        .order_by(ItemRow.first_seen_at.desc())
        .limit(limit)
    )
    return [_row_to_item(r) for r in (await s.scalars(q)).all()]


# -------------------------------------------------------------------- users


async def get_user(s: AsyncSession, chat_id: int) -> UserPrefs | None:
    row = await s.get(UserRow, chat_id)
    return _row_to_user(row) if row else None


async def upsert_user(s: AsyncSession, prefs: UserPrefs) -> UserPrefs:
    row = await s.get(UserRow, prefs.chat_id)
    if row is None:
        row = UserRow(chat_id=prefs.chat_id, created_at=prefs.created_at)
        s.add(row)
    row.cities = list(prefs.cities)
    row.include_remote = prefs.include_remote
    row.include_keywords = list(prefs.include_keywords)
    row.exclude_keywords = list(prefs.exclude_keywords)
    row.types = [t.value for t in prefs.types]
    row.mode = prefs.mode.value
    row.digest_hour = prefs.digest_hour
    row.quiet_start = prefs.quiet_start
    row.quiet_end = prefs.quiet_end
    row.score_threshold = prefs.score_threshold
    row.is_active = prefs.is_active
    row.updated_at = utcnow()
    await s.flush()
    return _row_to_user(row)


async def set_user_active(s: AsyncSession, chat_id: int, active: bool) -> None:
    row = await s.get(UserRow, chat_id)
    if row is not None:
        row.is_active = active


async def list_active_users(s: AsyncSession) -> list[UserPrefs]:
    rows = await s.scalars(select(UserRow).where(UserRow.is_active.is_(True)))
    return [_row_to_user(r) for r in rows.all()]


# --------------------------------------------------------------- deliveries


async def create_delivery(s: AsyncSession, chat_id: int, item_id: int) -> bool:
    """Bekleyen gönderim oluşturur. Aynı (kullanıcı, item) zaten varsa False döner."""
    exists = await s.scalar(
        select(DeliveryRow.id).where(DeliveryRow.chat_id == chat_id, DeliveryRow.item_id == item_id)
    )
    if exists is not None:
        return False
    s.add(DeliveryRow(chat_id=chat_id, item_id=item_id, status=DeliveryStatus.PENDING.value))
    await s.flush()
    return True


async def pending_deliveries(
    s: AsyncSession, *, chat_id: int | None = None, limit: int = 100
) -> list[tuple[Delivery, Item]]:
    q = (
        select(DeliveryRow, ItemRow)
        .join(ItemRow, ItemRow.id == DeliveryRow.item_id)
        .where(DeliveryRow.status == DeliveryStatus.PENDING.value)
    )
    if chat_id is not None:
        q = q.where(DeliveryRow.chat_id == chat_id)
    q = q.order_by(DeliveryRow.created_at, DeliveryRow.id).limit(limit)
    result = await s.execute(q)
    return [(_row_to_delivery(d), _row_to_item(i)) for d, i in result.all()]


async def update_delivery_status(
    s: AsyncSession,
    delivery_id: int,
    status: DeliveryStatus,
    *,
    message_id: int | None = None,
    error: str | None = None,
) -> None:
    row = await s.get(DeliveryRow, delivery_id)
    if row is None:
        return
    row.status = status.value
    if status is DeliveryStatus.SENT:
        row.sent_at = utcnow()
        row.message_id = message_id
        row.error = None
    elif error is not None:
        row.error = error


async def set_feedback(
    s: AsyncSession, chat_id: int, item_id: int, feedback: Feedback | None
) -> bool:
    row = await s.scalar(
        select(DeliveryRow).where(DeliveryRow.chat_id == chat_id, DeliveryRow.item_id == item_id)
    )
    if row is None:
        return False
    row.feedback = feedback.value if feedback else None
    return True


async def items_with_feedback(s: AsyncSession, chat_id: int, feedback: Feedback) -> list[Item]:
    q = (
        select(ItemRow)
        .join(DeliveryRow, DeliveryRow.item_id == ItemRow.id)
        .where(DeliveryRow.chat_id == chat_id, DeliveryRow.feedback == feedback.value)
        .order_by(ItemRow.deadline.is_(None), ItemRow.deadline, ItemRow.first_seen_at.desc())
    )
    return [_row_to_item(r) for r in (await s.scalars(q)).all()]


# -------------------------------------------------------------- source_runs


async def record_source_run(s: AsyncSession, run: SourceRun) -> SourceRun:
    row = SourceRunRow(
        source=run.source,
        started_at=run.started_at,
        finished_at=run.finished_at,
        ok=run.ok,
        item_count=run.item_count,
        new_count=run.new_count,
        error=run.error,
    )
    s.add(row)
    await s.flush()
    return _row_to_run(row)


async def recent_source_runs(s: AsyncSession, source: str, *, limit: int = 10) -> list[SourceRun]:
    q = (
        select(SourceRunRow)
        .where(SourceRunRow.source == source)
        .order_by(SourceRunRow.started_at.desc(), SourceRunRow.id.desc())
        .limit(limit)
    )
    return [_row_to_run(r) for r in (await s.scalars(q)).all()]

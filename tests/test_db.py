from datetime import UTC, datetime, timedelta

import pytest

from stajbot.db import Database, repo
from stajbot.models import (
    DeliveryStatus,
    Feedback,
    ItemType,
    NotifyMode,
    SourceRun,
    UserPrefs,
)


async def test_upsert_new_item_roundtrip(db: Database, make_item):
    deadline = datetime(2027, 1, 15, 20, 59, tzinfo=UTC)
    item = make_item(deadline=deadline, raw={"zaman": datetime(2026, 1, 1, tzinfo=UTC)})
    async with db.session() as s:
        saved, is_new = await repo.upsert_item(s, item)
    assert is_new
    assert saved.id is not None

    async with db.session() as s:
        loaded = await repo.get_item(s, saved.id)
    assert loaded is not None
    assert loaded.title == item.title
    assert loaded.cities == ["İstanbul"]
    assert loaded.deadline == deadline
    assert loaded.deadline.tzinfo is not None
    assert loaded.type is ItemType.INTERNSHIP


async def test_upsert_duplicate_merges_sources(db: Database, make_item):
    first = make_item(fingerprint="same", source="youthall")
    later = make_item(
        fingerprint="same",
        source="kariyernet",
        deadline=datetime(2027, 2, 1, tzinfo=UTC),
        last_seen_at=datetime(2026, 11, 18, tzinfo=UTC),
    )
    async with db.session() as s:
        a, new_a = await repo.upsert_item(s, first)
        b, new_b = await repo.upsert_item(s, later)
    assert new_a and not new_b
    assert a.id == b.id
    assert b.sources == ["youthall", "kariyernet"]
    assert b.deadline == datetime(2027, 2, 1, tzinfo=UTC)  # eksik alan tamamlandı
    assert b.last_seen_at == datetime(2026, 11, 18, tzinfo=UTC)


async def test_recent_items_and_search(db: Database, make_item):
    async with db.session() as s:
        await repo.upsert_item(s, make_item(title="Python Backend Stajyeri", company="Trendyol"))
        await repo.upsert_item(
            s, make_item(company="Trendyol", first_seen_at=datetime(2026, 9, 1, tzinfo=UTC))
        )
        await repo.upsert_item(s, make_item(type=ItemType.EVENT, company="GDG"))

    since = datetime(2026, 11, 1, tzinfo=UTC)
    async with db.session() as s:
        trendyol = await repo.recent_items(s, since, company="Trendyol")
        events = await repo.recent_items(s, since, type=ItemType.EVENT)
        found = await repo.search_items(s, "python")
    assert len(trendyol) == 1
    assert len(events) == 1
    assert [i.title for i in found] == ["Python Backend Stajyeri"]


async def test_user_upsert_roundtrip(db: Database):
    prefs = UserPrefs(
        chat_id=12345,
        cities=["Ankara", "İzmir"],
        include_keywords=["python"],
        types=[ItemType.INTERNSHIP],
        mode=NotifyMode.DAILY,
        quiet_start=23,
        quiet_end=8,
    )
    async with db.session() as s:
        await repo.upsert_user(s, prefs)
    async with db.session() as s:
        loaded = await repo.get_user(s, 12345)
        assert loaded is not None
        loaded.cities.append("Bursa")
        await repo.upsert_user(s, loaded)
    async with db.session() as s:
        again = await repo.get_user(s, 12345)
        active = await repo.list_active_users(s)
    assert again is not None
    assert again.cities == ["Ankara", "İzmir", "Bursa"]
    assert again.mode is NotifyMode.DAILY
    assert again.types == [ItemType.INTERNSHIP]
    assert (again.quiet_start, again.quiet_end) == (23, 8)
    assert [u.chat_id for u in active] == [12345]

    async with db.session() as s:
        await repo.set_user_active(s, 12345, False)
    async with db.session() as s:
        assert await repo.list_active_users(s) == []


async def test_deliveries_lifecycle(db: Database, make_item):
    async with db.session() as s:
        await repo.upsert_user(s, UserPrefs(chat_id=1))
        item, _ = await repo.upsert_item(s, make_item())
        assert item.id is not None
        assert await repo.create_delivery(s, 1, item.id) is True
        assert await repo.create_delivery(s, 1, item.id) is False  # tekrar gönderim yok

    async with db.session() as s:
        [(delivery, pending_item)] = await repo.pending_deliveries(s)
        assert pending_item.id == item.id
        await repo.update_delivery_status(s, delivery.id, DeliveryStatus.SENT, message_id=99)

    async with db.session() as s:
        assert await repo.pending_deliveries(s) == []
        assert await repo.set_feedback(s, 1, item.id, Feedback.SAVED) is True
        assert await repo.set_feedback(s, 1, 999_999, Feedback.SAVED) is False

    async with db.session() as s:
        saved = await repo.items_with_feedback(s, 1, Feedback.SAVED)
    assert [i.id for i in saved] == [item.id]


async def test_delivery_requires_existing_user(db: Database, make_item):
    with pytest.raises(Exception):  # noqa: B017 - FK ihlali (IntegrityError)
        async with db.session() as s:
            item, _ = await repo.upsert_item(s, make_item())
            assert item.id is not None
            await repo.create_delivery(s, 777, item.id)


async def test_source_runs(db: Database):
    t0 = datetime(2026, 11, 17, 10, tzinfo=UTC)
    async with db.session() as s:
        for i in range(3):
            await repo.record_source_run(
                s,
                SourceRun(
                    source="youthall",
                    started_at=t0 + timedelta(hours=i),
                    finished_at=t0 + timedelta(hours=i, minutes=1),
                    ok=i != 2,
                    item_count=10,
                    new_count=i,
                    error="HTTP 503" if i == 2 else None,
                ),
            )
    async with db.session() as s:
        runs = await repo.recent_source_runs(s, "youthall", limit=2)
    assert [r.new_count for r in runs] == [2, 1]
    assert runs[0].ok is False
    assert runs[0].error == "HTTP 503"


async def test_naive_datetime_is_rejected_by_db(db: Database, make_item):
    item = make_item()
    item.deadline = datetime(2027, 1, 1)  # doğrulamayı atlayarak naive değer ata
    with pytest.raises(Exception):  # noqa: B017 - StatementError(ValueError)
        async with db.session() as s:
            await repo.upsert_item(s, item)


async def test_file_database_creates_directory(tmp_path):
    path = tmp_path / "alt" / "klasor" / "bot.db"
    database = Database(f"sqlite+aiosqlite:///{path.as_posix()}")
    await database.create_all()
    await database.dispose()
    assert path.exists()

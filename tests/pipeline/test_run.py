from datetime import UTC, datetime, timedelta

import pytest

from stajbot.db import Database, repo
from stajbot.models import ItemType, RawItem, UserPrefs, WorkMode
from stajbot.pipeline.run import Pipeline, match_users, user_matches

NOW = datetime(2026, 11, 18, 12, tzinfo=UTC)


@pytest.fixture
def pipeline() -> Pipeline:
    return Pipeline()


def raw(**kw) -> RawItem:
    base = {
        "source": "youthall",
        "url": "https://youthall.com/ilan/1?utm_source=tg",
        "title": "Backend Stajyeri",
        "company": "Trendyol",
        "location_text": "İstanbul / Hibrit",
        "posted_at": NOW - timedelta(days=1),
    }
    base.update(kw)
    return RawItem(**base)


def test_enrich(pipeline: Pipeline):
    item = pipeline.enrich(
        raw(description="<p>Python &amp; <b>Django</b> bilen, zorunlu stajını yapacak</p>"),
        NOW,
    )
    assert item.type is ItemType.INTERNSHIP
    assert item.cities == ["İstanbul"]
    assert item.work_mode is WorkMode.HYBRID
    assert item.url == "https://youthall.com/ilan/1"
    assert item.description == "Python & Django bilen, zorunlu stajını yapacak"
    assert item.is_mandatory_internship is True
    assert {"python", "django", "backend"} <= set(item.tags)
    assert item.score >= 80
    assert item.sources == ["youthall"]


async def test_process_dedups_across_sources(db: Database, pipeline: Pipeline):
    batch1 = [
        raw(),
        raw(title="Satış Stajyeri", url="https://youthall.com/ilan/2"),
        raw(title="Frontend Stajyeri", url="https://youthall.com/ilan/3",
            deadline=NOW - timedelta(days=1)),
    ]  # fmt: skip
    new, stats = await pipeline.process(db, batch1, NOW)
    assert [i.title for i in new] == ["Backend Stajyeri"]
    assert (stats.new, stats.irrelevant, stats.expired) == (1, 1, 1)

    # aynı ilan başka kaynaktan, farklı yazımla
    batch2 = [
        raw(source="kariyernet", url="https://kariyer.net/x", title="Stajyer - Backend",
            company="TRENDYOL"),
        # bulanık eşleşme: şehir yok, başlık çok benzer
        raw(source="greenhouse:trendyol", url="https://boards.greenhouse.io/t/1",
            title="Backend Stajyer", location_text=None),
    ]  # fmt: skip
    new2, stats2 = await pipeline.process(db, batch2, NOW)
    assert new2 == []
    assert stats2.duplicates == 2

    async with db.session() as s:
        [item] = await repo.recent_items(s, NOW - timedelta(days=1), type=ItemType.INTERNSHIP)
    assert item.sources == ["youthall", "kariyernet", "greenhouse:trendyol"]


async def test_process_same_batch_duplicates(db: Database, pipeline: Pipeline):
    new, stats = await pipeline.process(db, [raw(), raw(url="https://youthall.com/ilan/1b")], NOW)
    assert len(new) == 1
    assert stats.duplicates == 1


async def test_process_skips_invalid(db: Database, pipeline: Pipeline):
    bad = raw()
    bad.url = "not-a-url"  # doğrulamadan sonra bozulmuş kayıt
    new, stats = await pipeline.process(db, [bad, raw(url="https://youthall.com/ok")], NOW)
    assert stats.invalid == 1
    assert len(new) == 1


async def test_irrelevant_then_relevant_is_upgraded(db: Database, pipeline: Pipeline):
    # İlk kaynak "Java Developer" diyor (tam zamanlı sanılıyor), ikincisi staj olduğunu biliyor
    first = raw(title="Java Developer", source="kariyernet", url="https://kariyer.net/j")
    new, _ = await pipeline.process(db, [first], NOW)
    assert new == []
    second = raw(title="Java Developer", hint_type=ItemType.INTERNSHIP, url="https://y.com/j")
    new, stats = await pipeline.process(db, [second], NOW)
    assert [i.type for i in new] == [ItemType.INTERNSHIP]
    assert stats.new == 1


# ---------------------------------------------------------------- eşleştirme


def _item(pipeline: Pipeline, **kw):
    return pipeline.enrich(raw(**kw), NOW)


def test_user_matches_city(pipeline: Pipeline):
    ist = _item(pipeline)
    ank = _item(pipeline, location_text="Ankara")
    remote = _item(pipeline, location_text="Remote")
    user = UserPrefs(chat_id=1, cities=["istanbul"], include_remote=False)
    assert user_matches(user, ist, NOW)
    assert not user_matches(user, ank, NOW)
    assert not user_matches(user, remote, NOW)
    user.include_remote = True
    assert user_matches(user, remote, NOW)
    # şehir seçmemiş kullanıcı her şeyi alır
    assert user_matches(UserPrefs(chat_id=2), ank, NOW)


def test_user_matches_types_keywords_threshold(pipeline: Pipeline):
    item = _item(pipeline, description="Python bilen")
    user = UserPrefs(chat_id=1, cities=["İstanbul"])
    assert user_matches(user, item, NOW)

    assert not user_matches(UserPrefs(chat_id=1, types=[ItemType.EVENT]), item, NOW)
    assert not user_matches(UserPrefs(chat_id=1, exclude_keywords=["trendyol"]), item, NOW)
    assert not user_matches(UserPrefs(chat_id=1, include_keywords=["golang"]), item, NOW)
    assert user_matches(UserPrefs(chat_id=1, include_keywords=["python", "go"]), item, NOW)
    assert not user_matches(UserPrefs(chat_id=1, score_threshold=100), item, NOW)


def test_unknown_city_needs_higher_score(pipeline: Pipeline):
    strong = _item(pipeline, location_text=None, title="Yazılım Stajyeri")
    generic = _item(pipeline, location_text=None, title="Yaz Staj Programı", posted_at=None)
    user = UserPrefs(chat_id=1, cities=["İstanbul"])
    assert strong.cities == [] and generic.cities == []
    assert user_matches(user, strong, NOW)
    assert not user_matches(user, generic, NOW)


async def test_match_users_creates_deliveries_once(db: Database, pipeline: Pipeline):
    async with db.session() as s:
        await repo.upsert_user(s, UserPrefs(chat_id=1, cities=["İstanbul"]))
        await repo.upsert_user(s, UserPrefs(chat_id=2, cities=["Ankara"], include_remote=False))
        await repo.upsert_user(s, UserPrefs(chat_id=3, is_active=False))

    new, _ = await pipeline.process(db, [raw()], NOW)
    assert await match_users(db, new, NOW) == 1
    assert await match_users(db, new, NOW) == 0  # tekrar çalıştırmak çift gönderim üretmez

    async with db.session() as s:
        pending = await repo.pending_deliveries(s)
    assert [(d.chat_id, i.title) for d, i in pending] == [(1, "Backend Stajyeri")]

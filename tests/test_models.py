from datetime import UTC, datetime

import pytest

from stajbot.models import (
    MAX_DESCRIPTION_CHARS,
    Item,
    ItemType,
    NotifyMode,
    RawItem,
    UserPrefs,
    WorkMode,
)


def test_raw_item_normalizes_title_whitespace():
    raw = RawItem(source=" kariyernet ", url="https://x.com/1", title="  Backend\n  Stajyer  ")
    assert raw.title == "Backend Stajyer"
    assert raw.source == "kariyernet"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"source": "", "url": "https://x.com", "title": "a"},
        {"source": "s", "url": "ftp://x.com", "title": "a"},
        {"source": "s", "url": "https://x.com", "title": "   "},
    ],
)
def test_raw_item_rejects_invalid(kwargs):
    with pytest.raises(ValueError):
        RawItem(**kwargs)


def test_raw_item_rejects_naive_datetime():
    with pytest.raises(ValueError, match="deadline"):
        RawItem(source="s", url="https://x.com", title="a", deadline=datetime(2027, 1, 1))


def test_raw_item_truncates_description():
    raw = RawItem(source="s", url="https://x.com", title="a", description="x" * 10_000)
    assert raw.description is not None
    assert len(raw.description) == MAX_DESCRIPTION_CHARS


def test_item_from_raw_copies_fields_and_sets_sources():
    deadline = datetime(2027, 1, 15, tzinfo=UTC)
    raw = RawItem(
        source="youthall",
        url="https://youthall.com/x",
        title="Yazılım Stajyeri",
        company="Trendyol",
        deadline=deadline,
        tags=["python"],
    )
    item = Item.from_raw(raw, type=ItemType.INTERNSHIP, fingerprint="abc", cities=["İstanbul"])
    assert item.company == "Trendyol"
    assert item.deadline == deadline
    assert item.sources == ["youthall"]
    assert item.work_mode is WorkMode.UNKNOWN
    # liste kopyalanmış olmalı, paylaşılmamalı
    item.tags.append("go")
    assert raw.tags == ["python"]


def test_item_rejects_bad_score():
    with pytest.raises(ValueError, match="score"):
        Item(
            source="s",
            url="https://x.com",
            title="a",
            type=ItemType.NEWS,
            fingerprint="f",
            score=101,
        )


def test_user_prefs_validates_hours_and_coerces_enums():
    prefs = UserPrefs(chat_id=1, types=["internship"], mode="daily")  # type: ignore[list-item,arg-type]
    assert prefs.types == [ItemType.INTERNSHIP]
    assert prefs.mode is NotifyMode.DAILY
    with pytest.raises(ValueError):
        UserPrefs(chat_id=1, quiet_start=24)

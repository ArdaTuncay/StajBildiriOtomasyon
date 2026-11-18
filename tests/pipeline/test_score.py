from datetime import UTC, datetime, timedelta

from stajbot.models import ItemType
from stajbot.pipeline.score import compute_score, source_reliability

NOW = datetime(2026, 11, 18, 12, tzinfo=UTC)


def _score(**kw):
    base = {
        "type": ItemType.INTERNSHIP,
        "relevance": 1.0,
        "has_location": True,
        "sources": ["youthall"],
        "now": NOW,
    }
    base.update(kw)
    return compute_score(**base)


def test_strong_internship_scores_high():
    s = _score(posted_at=NOW - timedelta(days=1), is_mandatory_internship=True)
    assert s >= 85


def test_generic_internship_still_passes_default_threshold():
    assert _score(relevance=0.4, posted_at=NOW, sources=["greenhouse:aselsan"]) >= 50


def test_generic_unknown_city_is_borderline():
    s = _score(relevance=0.4, has_location=False)
    assert 40 <= s <= 60


def test_irrelevant_is_zero():
    assert _score(type=ItemType.IRRELEVANT) == 0


def test_freshness_decreases():
    fresh = _score(posted_at=NOW - timedelta(days=1))
    week = _score(posted_at=NOW - timedelta(days=6))
    old = _score(posted_at=NOW - timedelta(days=40))
    assert fresh > week > old


def test_deadline_soon_scores_more_than_far_or_past():
    soon = _score(deadline=NOW + timedelta(days=10))
    far = _score(deadline=NOW + timedelta(days=90))
    past = _score(deadline=NOW - timedelta(days=1))
    assert soon > far > past


def test_event_timing():
    near = _score(type=ItemType.EVENT, event_start=NOW + timedelta(days=5))
    far = _score(type=ItemType.EVENT, event_start=NOW + timedelta(days=100))
    assert near > far


def test_score_bounds():
    for rel in (0, 0.5, 1, 5):
        for t in ItemType:
            assert 0 <= _score(type=t, relevance=rel) <= 100


def test_source_reliability():
    assert source_reliability(["greenhouse:trendyol"]) == 10
    assert source_reliability(["rss"]) == 6
    assert source_reliability(["rss", "meetup"]) == 9
    assert source_reliability(["bilinmeyen"]) == 6
    assert source_reliability([]) == 6

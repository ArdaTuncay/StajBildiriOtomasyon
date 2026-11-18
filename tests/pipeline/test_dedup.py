from datetime import UTC, datetime

import pytest

from stajbot.models import ItemType
from stajbot.pipeline.dedup import (
    find_duplicate,
    is_fuzzy_duplicate,
    make_fingerprint,
    norm_company,
    norm_title,
)
from stajbot.pipeline.location import default_resolver

TOKENS = default_resolver().city_tokens()


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Trendyol", "TRENDYOL"),
        ("Logo Yazılım A.Ş.", "Logo Yazilim AS"),
        ("Insider Technologies", "Insider"),
        ("Getir Perakende Lojistik A.Ş.", "Getir Perakende Lojistik"),
    ],
)
def test_norm_company_equivalent(a, b):
    assert norm_company(a) == norm_company(b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Backend Stajyeri", "Stajyer - Backend"),
        ("Backend Intern", "Backend Stajyer"),
        ("Yazılım Stajyeri (Zorunlu)", "Yazılım Stajyeri"),
        ("Yazılım Stajyeri - İstanbul", "Yazılım Stajyeri"),
        ("Software Engineering Internship", "Software Engineering Intern"),
    ],
)
def test_norm_title_equivalent(a, b):
    assert norm_title(a, TOKENS) == norm_title(b, TOKENS)


def test_norm_title_keeps_intern_vs_fulltime_distinct():
    assert norm_title("Backend Developer", TOKENS) != norm_title("Backend Developer Intern", TOKENS)


def _fp(**kw):
    base = {
        "title": "Backend Stajyeri",
        "company": "Trendyol",
        "cities": ["İstanbul"],
        "url": "https://x.com/1",
        "type": ItemType.INTERNSHIP,
        "city_tokens": TOKENS,
    }
    base.update(kw)
    return make_fingerprint(**base)


def test_fingerprint_same_across_sources():
    assert _fp() == _fp(title="Stajyer - Backend", company="TRENDYOL", url="https://y.com/9")


def test_fingerprint_differs_by_city_and_company():
    assert _fp() != _fp(cities=["Ankara"])
    assert _fp() != _fp(company="Hepsiburada")


def test_fingerprint_without_company_uses_host():
    a = _fp(company=None, url="https://www.youthall.com/a")
    b = _fp(company=None, url="https://kariyer.net/b")
    assert a != b


def test_fingerprint_events_include_date():
    d1 = datetime(2026, 12, 1, 18, tzinfo=UTC)
    d2 = datetime(2027, 1, 5, 18, tzinfo=UTC)
    kw = {"title": "Python İstanbul Meetup", "type": ItemType.EVENT, "company": "Python TR"}
    assert _fp(**kw, event_start=d1) != _fp(**kw, event_start=d2)


def test_fuzzy_duplicate(make_item):
    a = make_item(title="Yazılım Geliştirme Stajyeri", company="Trendyol", cities=["İstanbul"])
    b = make_item(title="Yazılım Geliştirme Stajyer", company="TRENDYOL", cities=[])
    c = make_item(title="Veri Bilimi Stajyeri", company="Trendyol")
    d = make_item(title="Yazılım Geliştirme Stajyeri", company="Trendyol", cities=["Ankara"])
    e = make_item(title="Yazılım Geliştirme Stajyeri", company="Hepsiburada")
    assert is_fuzzy_duplicate(a, b, TOKENS)
    assert not is_fuzzy_duplicate(a, c, TOKENS)
    assert not is_fuzzy_duplicate(a, d, TOKENS)
    assert not is_fuzzy_duplicate(a, e, TOKENS)
    assert find_duplicate(b, [c, e, a], TOKENS) is a
    # şehri belli bir ilan, başka şehirdeki aynı başlıkla eşleşmez
    assert find_duplicate(a, [c, d, e], TOKENS) is None
    assert find_duplicate(c, [d, e], TOKENS) is None


def test_fuzzy_requires_company(make_item):
    a = make_item(title="Yazılım Stajyeri", company=None)
    b = make_item(title="Yazılım Stajyeri", company=None)
    assert not is_fuzzy_duplicate(a, b, TOKENS)


def test_fuzzy_subset_title_not_merged(make_item):
    a = make_item(title="Backend Intern", company="Trendyol")
    b = make_item(title="Backend Java Spring Intern", company="Trendyol")
    assert not is_fuzzy_duplicate(a, b, TOKENS)

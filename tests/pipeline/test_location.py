import pytest

from stajbot.models import WorkMode
from stajbot.pipeline.location import default_resolver

R = default_resolver()


def test_all_81_provinces_loaded():
    assert len(R.provinces) == 81
    assert len(set(R.provinces)) == 81


@pytest.mark.parametrize(
    ("location_text", "cities"),
    [
        ("İSTANBUL", ["İstanbul"]),
        ("Istanbul", ["İstanbul"]),
        ("istanbul/Maslak", ["İstanbul"]),
        ("Istanbul, Turkey", ["İstanbul"]),
        ("İstanbul (Avrupa)", ["İstanbul"]),
        ("Kadıköy", ["İstanbul"]),
        ("Ataşehir, İstanbul", ["İstanbul"]),
        ("İTÜ Arı Teknokent", ["İstanbul"]),
        ("Ankara - ODTÜ Teknokent", ["Ankara"]),
        ("METU Technopolis", ["Ankara"]),
        ("Bilkent Cyberpark", ["Ankara"]),
        ("Çankaya / ANKARA", ["Ankara"]),
        ("Izmir", ["İzmir"]),
        ("İzmir Teknoloji Geliştirme Bölgesi, Urla", ["İzmir"]),
        ("Bornova", ["İzmir"]),
        ("Gebze", ["Kocaeli"]),
        ("Bilişim Vadisi", ["Kocaeli"]),
        ("İzmit, Kocaeli", ["Kocaeli"]),
        ("Eskişehir", ["Eskişehir"]),
        ("ESKISEHIR", ["Eskişehir"]),
        ("Şanlıurfa", ["Şanlıurfa"]),
        ("Iğdır", ["Iğdır"]),
        ("ISPARTA", ["Isparta"]),
        ("Nilüfer/Bursa", ["Bursa"]),
        ("İstanbul, Ankara, İzmir", ["İstanbul", "Ankara", "İzmir"]),
        ("İstanbul veya Ankara", ["İstanbul", "Ankara"]),
        ("Türkiye", []),
        ("Tüm Türkiye", []),
        ("", []),
        ("Kadıköy, İstanbul ve Kartal", ["İstanbul"]),
    ],
)
def test_find_cities(location_text, cities):
    assert R.find_cities(location_text) == cities


@pytest.mark.parametrize(
    ("location_text", "title", "cities", "mode"),
    [
        ("Remote (Türkiye)", None, [], WorkMode.REMOTE),
        ("Uzaktan", None, [], WorkMode.REMOTE),
        ("İstanbul / Hibrit", None, ["İstanbul"], WorkMode.HYBRID),
        ("Istanbul (Hybrid)", None, ["İstanbul"], WorkMode.HYBRID),
        ("Hibrit (uzaktan + ofis)", None, [], WorkMode.HYBRID),
        ("Ankara (Ofisten)", None, ["Ankara"], WorkMode.ONSITE),
        ("Istanbul, On-site", None, ["İstanbul"], WorkMode.ONSITE),
        (None, "Yazılım Stajyeri - Ankara", ["Ankara"], WorkMode.UNKNOWN),
        (None, "Remote Backend Intern", [], WorkMode.REMOTE),
        # belirsiz kelimeler başlıkta konum sayılmaz
        (None, "Van Lojistik Stajyeri", [], WorkMode.UNKNOWN),
        (None, "Batman Fan Club Etkinliği", [], WorkMode.UNKNOWN),
        # ama konum alanında sayılır
        ("Van", None, ["Van"], WorkMode.UNKNOWN),
        ("İzmir", "Online Hackathon", ["İzmir"], WorkMode.REMOTE),
    ],
)
def test_resolve(location_text, title, cities, mode):
    result = R.resolve(location_text, title)
    assert result.cities == cities
    assert result.work_mode is mode


def test_resolve_uses_description_only_for_strong_phrases():
    r = R.resolve("İstanbul", "Backend Intern", "Ekibimiz tamamen uzaktan çalışmaktadır.")
    assert r.work_mode is WorkMode.REMOTE
    r = R.resolve("İstanbul", "Backend Intern", "Remote toplantılar yapıyoruz.")
    assert r.work_mode is WorkMode.UNKNOWN


@pytest.mark.parametrize(
    ("name", "official"),
    [
        ("istanbul", "İstanbul"),
        ("ISTANBUL", "İstanbul"),
        ("izmir", "İzmir"),
        ("kadıköy", "İstanbul"),
        ("Atlantis", None),
    ],
)
def test_normalize_city(name, official):
    assert R.normalize_city(name) == official

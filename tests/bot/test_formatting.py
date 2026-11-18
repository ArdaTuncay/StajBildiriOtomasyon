from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from stajbot.bot.formatting import (
    SAFE_LIMIT,
    days_left,
    format_date,
    format_digest,
    format_digest_by_type,
    format_item,
    format_prefs,
    format_reminder,
    location_line,
    source_name,
)
from stajbot.models import ItemType, NotifyMode, UserPrefs, WorkMode

TZ = ZoneInfo("Europe/Istanbul")
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)  # İstanbul 12:00


def test_item_escapes_html(make_item):
    item = make_item(title="C++ & <Go> Stajyeri", company="A&B <Ltd>", tags=["<script>"])
    text = format_item(item, NOW, TZ)
    assert "C++ &amp; &lt;Go&gt; Stajyeri" in text
    assert "A&amp;B &lt;Ltd&gt;" in text
    assert "&lt;script&gt;" in text
    assert "<Go>" not in text and "<script>" not in text


def test_digest_escapes_url_attribute(make_item):
    item = make_item(url='https://example.com/a?x=1&y="2"', title="<b>Kalın</b>")
    (msg,) = format_digest([item], NOW, TZ, title="Özet")
    assert 'href="https://example.com/a?x=1&amp;y=&quot;2&quot;"' in msg
    assert "&lt;b&gt;Kalın&lt;/b&gt;" in msg


def test_days_left_uses_local_date():
    # 20:59 UTC = 23:59 İstanbul → aynı gün; 21:00 UTC = ertesi gün 00:00
    assert days_left(datetime(2026, 11, 18, 20, 59, tzinfo=UTC), NOW, TZ) == 0
    assert days_left(datetime(2026, 11, 18, 21, 0, tzinfo=UTC), NOW, TZ) == 1
    assert days_left(datetime(2026, 11, 25, 12, 0, tzinfo=UTC), NOW, TZ) == 7
    assert days_left(datetime(2026, 11, 17, 12, 0, tzinfo=UTC), NOW, TZ) == -1


def test_deadline_texts(make_item):
    cases = {
        datetime(2026, 11, 18, 18, 0, tzinfo=UTC): "bugün son gün!",
        datetime(2026, 11, 19, 18, 0, tzinfo=UTC): "yarın son gün!",
        datetime(2026, 11, 23, 18, 0, tzinfo=UTC): "5 gün kaldı",
        datetime(2026, 11, 10, 18, 0, tzinfo=UTC): "süresi geçti",
    }
    for deadline, expected in cases.items():
        assert expected in format_item(make_item(deadline=deadline), NOW, TZ)


def test_format_date_turkish():
    dt = datetime(2026, 2, 2, 16, 30, tzinfo=UTC)  # İstanbul 19:30, Pazartesi
    assert format_date(dt, TZ) == "2 Şubat 2026"
    assert format_date(dt, TZ, with_time=True) == "2 Şubat 2026 Pazartesi 19:30"


def test_event_shows_start_and_labels(make_item):
    item = make_item(
        type=ItemType.EVENT,
        title="Python Meetup",
        event_start=datetime(2026, 12, 1, 16, 0, tzinfo=UTC),
        work_mode=WorkMode.HYBRID,
    )
    text = format_item(item, NOW, TZ)
    assert text.startswith("📢 <b>ETKİNLİK</b> · İstanbul (Hibrit)")
    assert "1 Aralık 2026 Salı 19:00" in text


def test_item_tags_and_sources(make_item):
    item = make_item(
        is_mandatory_internship=True,
        is_long_term=True,
        sources=["lever:trendyol", "lever:other", "kariyernet"],
    )
    text = format_item(item, NOW, TZ)
    assert "zorunlu staj ✓" in text and "uzun dönem" in text
    assert "Kaynak: Lever, Kariyer.net" in text


def test_location_line_variants(make_item):
    assert location_line(make_item(cities=[], work_mode=WorkMode.REMOTE)) == "Uzaktan"
    assert location_line(make_item(cities=[])) == "Konum belirtilmemiş"
    assert location_line(make_item(cities=["İzmir", "Ankara"])) == "İzmir, Ankara"


def test_source_name():
    assert source_name("greenhouse:dreamgames") == "Greenhouse"
    assert source_name("bilinmeyen") == "bilinmeyen"


def test_digest_splits_under_limit(make_item):
    items = [make_item(title="Çok uzun bir staj ilanı başlığı " * 3) for _ in range(80)]
    messages = format_digest(items, NOW, TZ, title="Özet", more_hint="devamı için /son")
    assert len(messages) > 1
    assert all(len(m) <= SAFE_LIMIT for m in messages)
    assert messages[0].startswith("<b>Özet</b> (80)")
    assert messages[-1].endswith("devamı için /son")
    total_lines = sum(m.count("🎓") for m in messages)
    assert total_lines == 80


def test_digest_single_message(make_item):
    messages = format_digest([make_item(), make_item()], NOW, TZ, title="Özet")
    assert len(messages) == 1


def test_reminder(make_item):
    text = format_reminder(make_item(deadline=datetime(2026, 11, 19, 18, 0, tzinfo=UTC)), NOW, TZ)
    assert text.startswith("⏰ <b>Hatırlatma</b> · yarın son gün!")


def test_format_prefs():
    user = UserPrefs(
        chat_id=5,
        cities=["İzmir"],
        include_keywords=["python", "<go>"],
        mode=NotifyMode.DAILY,
        digest_hour=8,
        quiet_start=23,
        quiet_end=8,
        types=[ItemType.INTERNSHIP],
    )
    text = format_prefs(user)
    assert "İzmir" in text
    assert "Günlük özet (08:00)" in text
    assert "23:00–08:00" in text
    assert "&lt;go&gt;" in text
    assert "Staj ilanları" in text and "Etkinlikler" not in text


def test_digest_by_type_separate_messages(make_item):
    items = [
        make_item(title="Etkinlik A", type=ItemType.EVENT),
        make_item(title="Staj A"),
        make_item(title="Haber A", type=ItemType.NEWS),
        make_item(title="Staj B"),
    ]
    messages = format_digest_by_type(items, NOW, TZ, title="Özet")
    assert len(messages) == 3
    staj, etkinlik, haber = messages
    assert staj.startswith("<b>Özet · 🎓 Staj ilanları</b> (2)")
    assert staj.index("Staj A") < staj.index("Staj B")  # gelen sıra korunur
    assert "Etkinlik" not in staj and "Haber A" not in staj
    assert etkinlik.startswith("<b>Özet · 📢 Etkinlikler</b> (1)")
    assert haber.startswith("<b>Özet · 📰 Haberler</b> (1)")


def test_digest_by_type_limit_per_type(make_item):
    items = [make_item() for _ in range(5)] + [make_item(type=ItemType.EVENT) for _ in range(2)]
    staj, etkinlik = format_digest_by_type(items, NOW, TZ, title="Son", limit_per_type=3)
    assert staj.startswith("<b>Son · 🎓 Staj ilanları</b> (3)")
    assert staj.endswith("… ve 2 tane daha.")
    assert etkinlik.count("📢") == 1 + 2  # başlık + 2 satır
    assert "tane daha" not in etkinlik

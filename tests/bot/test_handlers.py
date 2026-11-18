from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from stajbot.bot import handlers as h
from stajbot.db import repo
from stajbot.models import Feedback, ItemType, NotifyMode, SourceRun

TZ = ZoneInfo("Europe/Istanbul")
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)


# ------------------------------------------------------------ saf yardımcılar


def test_parse_filter_basic():
    inc, exc = h.parse_filter_args("+python go -satış", [], [])
    assert inc == ["python", "go"]
    assert exc == ["satış"]


def test_parse_filter_moves_between_lists_and_dedupes():
    inc, exc = h.parse_filter_args("-python +java +java", ["python"], ["java"])
    assert inc == ["java"]
    assert exc == ["python"]


def test_parse_filter_dedupes_case_and_turkish_insensitive():
    inc, exc = h.parse_filter_args("+Intern +ıntern -SATIŞ", ["intern"], ["satis"])
    assert inc == ["ıntern"]  # en son yazılan biçim saklanır, tek kayıt kalır
    assert exc == ["SATIŞ"]


def test_parse_filter_turkish_lower_and_quotes():
    inc, exc = h.parse_filter_args('+İstanbul "+veri  bilimi" -"Sales Intern"', [], [])
    assert inc == ["İstanbul", "veri bilimi"]
    assert exc == ["Sales Intern"]


def test_parse_filter_unbalanced_quote_falls_back():
    inc, _ = h.parse_filter_args('+"python', [], [])
    assert inc == ['"python']


def test_parse_filter_ignores_lone_signs_and_limits():
    assert h.parse_filter_args("+ - ++", [], []) == ([], [])
    with pytest.raises(h.UsageError):
        h.parse_filter_args(" ".join(f"+k{i}" for i in range(31)), [], [])


@pytest.mark.parametrize(
    ("text", "expected"),
    [("23-08", (23, 8)), ("0-7", (0, 7)), ("22:00-07:00", (22, 7)), ("23–8", (23, 8)),
     ("kapat", None), ("KAPALI", None)],
)  # fmt: skip
def test_parse_quiet(text, expected):
    assert h.parse_quiet(text) == expected


@pytest.mark.parametrize("text", ["23", "24-08", "a-b", "5-5", "1-2-3", "-3-4"])
def test_parse_quiet_invalid(text):
    with pytest.raises(h.UsageError):
        h.parse_quiet(text)


# ------------------------------------------------------ veritabanı mantığı


async def test_ensure_user_uses_defaults(db, settings):
    user, created = await h.ensure_user(db, settings, 42)
    assert created
    assert user.cities == ["İstanbul", "Ankara"]
    assert user.score_threshold == 50
    again, created2 = await h.ensure_user(db, settings, 42)
    assert not created2 and again.chat_id == 42


async def test_filter_text_flow(db, settings):
    text = await h.filter_text(db, settings, 7, "+python -satış")
    assert "python" in text and "satış" in text
    async with db.session() as s:
        user = await repo.get_user(s, 7)
    assert user.include_keywords == ["python"]
    assert user.exclude_keywords == ["satış"]

    shown = await h.filter_text(db, settings, 7, "")
    assert "<b>Filtrelerin</b>" in shown

    await h.filter_text(db, settings, 7, "temizle")
    async with db.session() as s:
        user = await repo.get_user(s, 7)
    assert user.include_keywords == [] and user.exclude_keywords == []


async def test_quiet_and_hour_text(db, settings):
    assert "kapalı" in await h.quiet_text(db, settings, 7, "")
    assert "23:00–08:00" in await h.quiet_text(db, settings, 7, "23-08")
    async with db.session() as s:
        user = await repo.get_user(s, 7)
    assert (user.quiet_start, user.quiet_end) == (23, 8)
    assert "kapatıldı" in await h.quiet_text(db, settings, 7, "kapat")

    assert "anlık moddasın" in await h.hour_text(db, settings, 7, "8")
    with pytest.raises(h.UsageError):
        await h.hour_text(db, settings, 7, "25")
    async with db.session() as s:
        assert (await repo.get_user(s, 7)).digest_hour == 8


async def test_toggle_city_and_type(db, settings):
    user = await h.toggle_city(db, settings, 7, "İzmir")
    assert user.cities == ["İstanbul", "Ankara", "İzmir"]
    user = await h.toggle_city(db, settings, 7, "istanbul")
    assert user.cities == ["Ankara", "İzmir"]

    user = await h.toggle_type(db, settings, 7, ItemType.NEWS)
    assert ItemType.NEWS not in user.types
    user = await h.toggle_type(db, settings, 7, ItemType.NEWS)
    assert ItemType.NEWS in user.types


async def test_recent_text_filters_by_user(db, settings, make_item):
    async with db.session() as s:
        await repo.upsert_item(s, make_item(title="İstanbul Staj", score=80,
                                            first_seen_at=NOW - timedelta(hours=2)))  # fmt: skip
        await repo.upsert_item(s, make_item(title="İzmir Staj", cities=["İzmir"], score=80,
                                            first_seen_at=NOW - timedelta(hours=2)))  # fmt: skip
        await repo.upsert_item(s, make_item(title="Eski Staj", score=80,
                                            first_seen_at=NOW - timedelta(days=2)))  # fmt: skip
        await repo.upsert_item(s, make_item(title="Düşük Puan", score=10,
                                            first_seen_at=NOW - timedelta(hours=1)))  # fmt: skip
    (msg,) = await h.recent_text(db, settings, 7, NOW, TZ)
    assert "İstanbul Staj" in msg
    assert "İzmir Staj" not in msg and "Eski Staj" not in msg and "Düşük Puan" not in msg


async def test_recent_text_empty(db, settings):
    (msg,) = await h.recent_text(db, settings, 7, NOW, TZ)
    assert "yeni bildirim yok" in msg


async def test_search_and_saved_text(db, settings, add_user, make_item):
    await add_user(7)
    async with db.session() as s:
        item, _ = await repo.upsert_item(s, make_item(title="Python <Backend> Stajyeri"))
        await repo.create_delivery(s, 7, item.id)
        await repo.set_feedback(s, 7, item.id, Feedback.SAVED)

    assert "Kullanım" in (await h.search_text(db, "p", NOW, TZ))[0]  # çok kısa sorgu
    (found,) = await h.search_text(db, "python", NOW, TZ)
    assert "Python &lt;Backend&gt; Stajyeri" in found
    (missing,) = await h.search_text(db, "rust", NOW, TZ)
    assert "bulunamadı" in missing

    (saved,) = await h.saved_text(db, 7, NOW, TZ)
    assert "Kaydedilenler" in saved and "Python" in saved
    (none,) = await h.saved_text(db, 8, NOW, TZ)
    assert "Henüz" in none


async def test_status_text(db, settings):
    async with db.session() as s:
        await repo.record_source_run(
            s, SourceRun(source="lever", started_at=NOW, ok=True, item_count=34, new_count=2)
        )
        await repo.record_source_run(
            s, SourceRun(source="greenhouse", started_at=NOW, ok=False, error="<timeout>")
        )
    text = await h.status_text(db, settings, TZ)
    assert "✅ Lever" in text and "34 kayıt / 2 yeni" in text
    assert "❌ Greenhouse" in text and "&lt;timeout&gt;" in text
    assert "Youthall" not in text  # kapalı toplayıcı listelenmez


def test_mode_confirmation():
    from stajbot.models import UserPrefs

    assert "Anlık" in h.mode_confirmation(UserPrefs(chat_id=1))
    weekly = h.mode_confirmation(UserPrefs(chat_id=1, mode=NotifyMode.WEEKLY, digest_hour=8))
    assert "Pazartesi 08:00" in weekly


def test_button_checked():
    markup = InlineKeyboardMarkup(
        [[InlineKeyboardButton("✓ ⭐ Kaydet", callback_data="fb:saved:1"),
          InlineKeyboardButton("✅ Başvurdum", callback_data="fb:applied:1")]]
    )  # fmt: skip
    message = SimpleNamespace(reply_markup=markup)
    assert h._button_checked(message, "fb:saved:1")
    assert not h._button_checked(message, "fb:applied:1")
    assert not h._button_checked(SimpleNamespace(reply_markup=None), "fb:saved:1")


# --------------------------------------------------------------- erişim filtresi


class _Msg:
    def __init__(self) -> None:
        self.replies: list[str] = []

    async def reply_text(self, text, **_kw):
        self.replies.append(text)


async def test_access_guard_blocks_and_reveals_chat_id(settings):
    from telegram.ext import ApplicationHandlerStop

    msg = _Msg()
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=999), effective_message=msg, callback_query=None
    )
    context = SimpleNamespace(bot_data={"db": None, "settings": settings, "tz": TZ})
    with pytest.raises(ApplicationHandlerStop):
        await h.access_guard(update, context)
    assert "999" in msg.replies[0]


@pytest.mark.parametrize("chat_id", [1, 2, 3])  # admin + ALLOWED_CHAT_IDS
async def test_access_guard_allows(settings, chat_id):
    update = SimpleNamespace(
        effective_chat=SimpleNamespace(id=chat_id), effective_message=_Msg(), callback_query=None
    )
    context = SimpleNamespace(bot_data={"db": None, "settings": settings, "tz": TZ})
    await h.access_guard(update, context)  # istisna yok


# ------------------------------------------------------------ buton akışları


class _Query:
    def __init__(self, data, markup=None):
        self.data = data
        self.message = SimpleNamespace(reply_markup=markup)
        self.answers: list[str | None] = []
        self.markups: list = []
        self.texts: list[str] = []

    async def answer(self, text=None, **_kw):
        self.answers.append(text)

    async def edit_message_reply_markup(self, markup):
        self.markups.append(markup)
        self.message.reply_markup = markup

    async def edit_message_text(self, text, **_kw):
        self.texts.append(text)


def _cb_update(chat_id, query):
    return SimpleNamespace(
        effective_chat=SimpleNamespace(id=chat_id), callback_query=query, effective_message=_Msg()
    )


def _cb_context(db, settings, user_data=None):
    from stajbot.pipeline.location import default_resolver

    return SimpleNamespace(
        bot_data={"db": db, "settings": settings, "tz": TZ, "resolver": default_resolver()},
        user_data=user_data if user_data is not None else {},
    )


async def test_feedback_button_toggles(db, settings, add_user, make_item):
    from stajbot.bot.keyboards import item_keyboard

    await add_user(7)
    async with db.session() as s:
        item, _ = await repo.upsert_item(s, make_item())
        await repo.create_delivery(s, 7, item.id)
    query = _Query(f"fb:saved:{item.id}", item_keyboard(item))
    ctx = _cb_context(db, settings)

    await h.on_callback(_cb_update(7, query), ctx)
    assert "Kaydedildi" in query.answers[-1]
    async with db.session() as s:
        assert [i.id for i in await repo.items_with_feedback(s, 7, Feedback.SAVED)] == [item.id]
    assert query.markups[-1].inline_keyboard[1][0].text.startswith("✓ ")

    await h.on_callback(_cb_update(7, query), ctx)  # tekrar basınca geri alınır
    assert query.answers[-1] == "Geri alındı."
    async with db.session() as s:
        assert await repo.items_with_feedback(s, 7, Feedback.SAVED) == []


async def test_feedback_unknown_item(db, settings, add_user):
    await add_user(7)
    query = _Query("fb:applied:999")
    await h.on_callback(_cb_update(7, query), _cb_context(db, settings))
    assert query.answers == ["Bu ilan bulunamadı."]


async def test_city_buttons_and_wizard(db, settings):
    from stajbot.pipeline.location import default_resolver

    provinces = default_resolver().provinces
    izmir = provinces.index("İzmir")
    user_data = {"wizard": True}
    ctx = _cb_context(db, settings, user_data)

    query = _Query(f"city:t:{izmir}")
    await h.on_callback(_cb_update(7, query), ctx)
    async with db.session() as s:
        assert "İzmir" in (await repo.get_user(s, 7)).cities

    await h.on_callback(_cb_update(7, _Query("city:remote")), ctx)
    async with db.session() as s:
        assert not (await repo.get_user(s, 7)).include_remote

    await h.on_callback(_cb_update(7, _Query("city:p:2")), ctx)
    assert user_data["city_page"] == 2

    done = _Query("city:done")
    update = _cb_update(7, done)
    await h.on_callback(update, ctx)
    assert "İzmir" in done.texts[0]
    assert "2/3" in update.effective_message.replies[0]  # sihirbaz tür adımına geçti

    mode = _Query("mode:daily")
    update = _cb_update(7, mode)
    await h.on_callback(update, ctx)
    assert "wizard" not in user_data
    assert "Kurulum tamam" in update.effective_message.replies[0]
    async with db.session() as s:
        assert (await repo.get_user(s, 7)).mode is NotifyMode.DAILY


async def test_noop_and_garbage_callbacks(db, settings):
    for data in ("noop", "çöp:veri"):
        query = _Query(data)
        await h.on_callback(_cb_update(7, query), _cb_context(db, settings))
        assert query.answers == [None]

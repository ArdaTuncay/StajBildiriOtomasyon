from datetime import UTC, datetime, timedelta

import pytest
from telegram.error import BadRequest, Forbidden, RetryAfter, TimedOut

from stajbot.bot.notifier import (
    INSTANT_DIGEST_THRESHOLD,
    Notifier,
    RateLimiter,
    SendStatus,
    in_quiet_hours,
)
from stajbot.db import repo
from stajbot.models import DeliveryStatus, Feedback, ItemType, NotifyMode

from .conftest import ADMIN_ID

# 2026-11-18 Çarşamba. 09:00 UTC = 12:00 İstanbul
NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
MONDAY_NOON = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)


@pytest.fixture
def notifier(fake_bot, db, settings, fake_clock):
    limiter = RateLimiter(clock=fake_clock, sleep=fake_clock.sleep)
    return Notifier(fake_bot, db, settings, limiter=limiter, sleep=fake_clock.sleep)


async def _statuses(db, chat_id):
    async with db.session() as s:
        from sqlalchemy import select

        from stajbot.db.schema import DeliveryRow

        rows = await s.scalars(select(DeliveryRow).where(DeliveryRow.chat_id == chat_id))
        return [DeliveryStatus(r.status) for r in rows.all()]


# ----------------------------------------------------------------- yardımcılar


@pytest.mark.parametrize(
    ("start", "end", "hour", "expected"),
    [(None, None, 3, False), (23, 8, 23, True), (23, 8, 2, True), (23, 8, 8, False),
     (23, 8, 12, False), (1, 6, 1, True), (1, 6, 6, False), (1, 6, 0, False), (5, 5, 5, False)],
)  # fmt: skip
def test_in_quiet_hours(start, end, hour, expected):
    assert in_quiet_hours(start, end, hour) is expected


async def test_rate_limiter_per_chat(fake_clock):
    limiter = RateLimiter(per_chat_interval=1.0, global_rate=25, clock=fake_clock,
                          sleep=fake_clock.sleep)  # fmt: skip
    await limiter.wait(1)
    await limiter.wait(2)  # farklı sohbet: beklemez
    assert fake_clock.sleeps == []
    await limiter.wait(1)
    assert fake_clock.sleeps == [pytest.approx(1.0)]


async def test_rate_limiter_global(fake_clock):
    limiter = RateLimiter(per_chat_interval=1.0, global_rate=3, clock=fake_clock,
                          sleep=fake_clock.sleep)  # fmt: skip
    start = fake_clock.now
    for chat in range(7):
        await limiter.wait(chat)
    # 3 mesaj/sn → 7 mesaj en az 2 sn sürer
    assert fake_clock.now - start >= 2.0
    assert len(limiter._window) <= 3


# -------------------------------------------------------------------- gönderim


async def test_send_pending_instant(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    item = await add_pending(10, title="Backend <Stajyeri>")
    sent = await notifier.send_pending(NOW)
    assert sent == 1
    (msg,) = fake_bot.sent
    assert msg["chat_id"] == 10
    assert msg["parse_mode"] == "HTML"
    assert msg["link_preview_options"].is_disabled
    assert "Backend &lt;Stajyeri&gt;" in msg["text"]
    assert msg["reply_markup"].inline_keyboard[0][0].url == item.url
    assert await _statuses(db, 10) == [DeliveryStatus.SENT]
    # ikinci tur bir şey göndermez
    assert await notifier.send_pending(NOW) == 0


async def test_send_pending_respects_quiet_hours(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10, quiet_start=11, quiet_end=14)  # İstanbul 12:00 → sessiz
    await add_pending(10)
    assert await notifier.send_pending(NOW) == 0
    assert fake_bot.sent == []
    assert await _statuses(db, 10) == [DeliveryStatus.PENDING]
    assert await notifier.send_pending(NOW + timedelta(hours=3)) == 1


async def test_send_pending_skips_digest_users(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10, mode=NotifyMode.DAILY)
    await add_pending(10)
    assert await notifier.send_pending(NOW) == 0
    assert await _statuses(db, 10) == [DeliveryStatus.PENDING]


async def test_send_pending_overflow_becomes_digest(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    for _ in range(INSTANT_DIGEST_THRESHOLD + 1):
        await add_pending(10)
    sent = await notifier.send_pending(NOW)
    assert sent == INSTANT_DIGEST_THRESHOLD + 1
    assert len(fake_bot.sent) == 1
    assert "Yeni bildirimler" in fake_bot.sent[0]["text"]
    assert set(await _statuses(db, 10)) == {DeliveryStatus.SENT}


async def test_expired_and_inactive_are_skipped(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    await add_pending(10, deadline=NOW - timedelta(days=1))
    await add_user(11, is_active=False)
    await add_pending(11)
    assert await notifier.send_pending(NOW) == 0
    assert await _statuses(db, 10) == [DeliveryStatus.SKIPPED]
    assert await _statuses(db, 11) == [DeliveryStatus.SKIPPED]


async def test_forbidden_deactivates_user(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    await add_pending(10)
    await add_pending(10)
    fake_bot.errors = [Forbidden("Forbidden: bot was blocked by the user")]
    assert await notifier.send_pending(NOW) == 0
    async with db.session() as s:
        assert not (await repo.get_user(s, 10)).is_active
    assert await _statuses(db, 10) == [DeliveryStatus.SKIPPED, DeliveryStatus.SKIPPED]


async def test_retry_after_waits_and_retries(notifier, fake_bot, db, add_user, add_pending,
                                             fake_clock):  # fmt: skip
    await add_user(10)
    await add_pending(10)
    fake_bot.errors = [RetryAfter(7)]
    assert await notifier.send_pending(NOW) == 1
    assert 7 in fake_clock.sleeps
    assert await _statuses(db, 10) == [DeliveryStatus.SENT]


async def test_retry_after_twice_leaves_pending(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    await add_pending(10)
    fake_bot.errors = [RetryAfter(3), RetryAfter(3)]
    assert await notifier.send_pending(NOW) == 0
    assert await _statuses(db, 10) == [DeliveryStatus.PENDING]


async def test_bad_request_marks_failed_and_continues(notifier, fake_bot, db, add_user,
                                                      add_pending):  # fmt: skip
    await add_user(10)
    await add_pending(10)
    await add_pending(10)
    fake_bot.errors = [BadRequest("Can't parse entities")]
    assert await notifier.send_pending(NOW) == 1
    assert await _statuses(db, 10) == [DeliveryStatus.FAILED, DeliveryStatus.SENT]
    async with db.session() as s:
        from stajbot.db.schema import DeliveryRow

        row = await s.get(DeliveryRow, 1)
        assert "parse entities" in row.error


async def test_network_error_leaves_pending(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    await add_pending(10)
    await add_pending(10)
    fake_bot.errors = [TimedOut()]
    assert await notifier.send_pending(NOW) == 0
    assert await _statuses(db, 10) == [DeliveryStatus.PENDING, DeliveryStatus.PENDING]
    assert await notifier.send_pending(NOW) == 2


# --------------------------------------------------------------------- özetler


async def test_daily_digest_only_at_digest_hour(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10, mode=NotifyMode.DAILY, digest_hour=12)
    await add_pending(10)
    await add_pending(10)
    assert await notifier.send_digests(NOW - timedelta(hours=1)) == 0
    assert await notifier.send_digests(NOW) == 2
    (msg,) = fake_bot.sent
    assert msg["text"].startswith("<b>Günlük özet · 🎓 Staj ilanları</b> (2)")
    assert set(await _statuses(db, 10)) == {DeliveryStatus.SENT}


async def test_daily_digest_splits_by_type(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10, mode=NotifyMode.DAILY, digest_hour=12)
    await add_pending(10)
    await add_pending(10, type=ItemType.EVENT, title="DevFest")
    assert await notifier.send_digests(NOW) == 2
    staj, etkinlik = (m["text"] for m in fake_bot.sent)
    assert staj.startswith("<b>Günlük özet · 🎓 Staj ilanları</b> (1)")
    assert etkinlik.startswith("<b>Günlük özet · 📢 Etkinlikler</b> (1)")
    assert "DevFest" in etkinlik and "DevFest" not in staj
    assert set(await _statuses(db, 10)) == {DeliveryStatus.SENT}


async def test_weekly_digest_only_on_monday(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10, mode=NotifyMode.WEEKLY, digest_hour=12)
    await add_pending(10)
    assert await notifier.send_digests(NOW) == 0  # Çarşamba
    assert await notifier.send_digests(MONDAY_NOON) == 1
    assert "Haftalık özet" in fake_bot.sent[0]["text"]


async def test_digest_ignores_instant_users(notifier, fake_bot, add_user, add_pending):
    await add_user(10, digest_hour=12)
    await add_pending(10)
    assert await notifier.send_digests(NOW) == 0


# ----------------------------------------------------------------- hatırlatma


async def test_deadline_reminders(notifier, fake_bot, db, add_user, add_pending):
    await add_user(10)
    in3 = await add_pending(10, title="Üç gün", deadline=datetime(2026, 11, 21, 18, tzinfo=UTC))
    in1 = await add_pending(10, title="Bir gün", deadline=datetime(2026, 11, 19, 18, tzinfo=UTC))
    in2 = await add_pending(10, title="İki gün", deadline=datetime(2026, 11, 20, 18, tzinfo=UTC))
    unsaved = await add_pending(10, title="Kaydedilmemiş",
                                deadline=datetime(2026, 11, 19, 18, tzinfo=UTC))  # fmt: skip
    async with db.session() as s:
        for item in (in3, in1, in2):
            await repo.set_feedback(s, 10, item.id, Feedback.SAVED)
    assert unsaved.id is not None

    assert await notifier.send_deadline_reminders(NOW) == 2
    texts = [m["text"] for m in fake_bot.sent]
    assert any("Üç gün" in t and "3 gün kaldı" in t for t in texts)
    assert any("Bir gün" in t and "yarın son gün" in t for t in texts)
    assert not any("İki gün" in t or "Kaydedilmemiş" in t for t in texts)
    assert fake_bot.sent[0]["reply_markup"].inline_keyboard[1][0].text.startswith("✓ ")


# --------------------------------------------------------------------- admin


async def test_admin_alert(notifier, fake_bot):
    assert await notifier.send_admin_alert("lever 3 kez üst üste hata verdi")
    assert fake_bot.sent[0]["chat_id"] == ADMIN_ID
    assert fake_bot.sent[0]["text"].startswith("⚠️ ")


async def test_admin_alert_without_admin(fake_bot, db, settings):
    settings.env.admin_chat_id = None
    assert not await Notifier(fake_bot, db, settings).send_admin_alert("x")
    assert fake_bot.sent == []


async def test_send_result_statuses(notifier, fake_bot):
    fake_bot.errors = [BadRequest("Chat not found")]
    assert (await notifier.send(5, "x")).status is SendStatus.BLOCKED


async def test_admin_alert_escapes_error_text(notifier, fake_bot):
    # Gerçek hata mesajları URL ('&') ve '<' içerir; kaçışlanmazsa Telegram reddeder
    await notifier.send_admin_alert("lever: HttpStatusError: HTTP 404: https://x.com/?a=1&b=<2>")
    text = fake_bot.sent[0]["text"]
    assert "a=1&amp;b=&lt;2&gt;" in text
    assert "&b" not in text and "<2>" not in text

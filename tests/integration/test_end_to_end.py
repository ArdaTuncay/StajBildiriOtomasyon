"""Uçtan uca: sahte toplayıcı → Scheduler/Pipeline → DB → Notifier → sahte Telegram.

Gerçek olan her şey: Pipeline (sınıflandırma, konum, tekrar eleme, puan), match_users,
SQLite (bellekte), Notifier (hız sınırı FakeClock ile), Scheduler.run_collector.
Sahte olan: toplayıcı (sabit RawItem listesi) ve Telegram bot nesnesi.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from telegram.error import Forbidden

from stajbot.bot.notifier import Notifier, RateLimiter
from stajbot.collectors.base import BaseCollector
from stajbot.config import AppConfig, CollectorSettings, EnvSettings, Settings
from stajbot.db import Database, repo
from stajbot.models import DeliveryStatus, NotifyMode, RawItem, UserPrefs
from stajbot.pipeline.run import Pipeline, match_users
from stajbot.scheduler import Scheduler

ADMIN = 1
IST_USER, ANK_USER, QUIET_USER, DAILY_USER = 10, 20, 30, 40


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail_for: dict[int, Exception] = {}

    async def send_message(self, **kw: Any) -> SimpleNamespace:
        exc = self.fail_for.get(kw["chat_id"])
        if exc is not None:
            raise exc
        self.sent.append(kw)
        return SimpleNamespace(message_id=1000 + len(self.sent))

    def to(self, chat_id: int) -> list[str]:
        return [m["text"] for m in self.sent if m["chat_id"] == chat_id]


class ListCollector(BaseCollector):
    name = "fakeboard"

    def __init__(self) -> None:
        super().__init__(http=None, settings=CollectorSettings(interval_minutes=60))  # type: ignore[arg-type]
        self.batch: list[RawItem] = []

    async def fetch(self) -> list[RawItem]:
        return list(self.batch)


def raw(title: str, city: str, *, source: str = "fakeboard", n: int = 1, **kw: Any) -> RawItem:
    return RawItem(
        source=source,
        url=f"https://{source}.example.com/ilan/{n}",
        title=title,
        company=kw.pop("company", "Örnek Yazılım"),
        location_text=city,
        description=kw.pop(
            "description", "Backend geliştirme, Python ve Django. Zorunlu staj yapacak öğrenciler."
        ),
        **kw,
    )


@pytest.fixture
def settings() -> Settings:
    env = EnvSettings(_env_file=None, admin_chat_id=ADMIN)  # type: ignore[call-arg]
    return Settings(env=env, app=AppConfig(default_cities=["İstanbul"], score_threshold=50))


@pytest.fixture
async def world(db: Database, settings: Settings, fake_clock):
    async with db.session() as s:
        for chat_id, prefs in {
            IST_USER: {"cities": ["İstanbul"]},
            ANK_USER: {"cities": ["Ankara"], "include_remote": False},
            QUIET_USER: {"cities": ["İstanbul"], "quiet_start": 0, "quiet_end": 23},
            DAILY_USER: {"cities": ["İstanbul"], "mode": NotifyMode.DAILY, "digest_hour": 9},
        }.items():
            await repo.upsert_user(s, UserPrefs(chat_id=chat_id, **prefs))
    bot = FakeBot()
    limiter = RateLimiter(clock=fake_clock, sleep=fake_clock.sleep)
    notifier = Notifier(bot, db, settings, limiter=limiter, sleep=fake_clock.sleep)
    collector = ListCollector()
    scheduler = Scheduler(db, settings, [collector], notifier)
    return SimpleNamespace(
        db=db, bot=bot, notifier=notifier, collector=collector, scheduler=scheduler
    )


async def _statuses(db: Database, chat_id: int) -> list[DeliveryStatus]:
    from sqlalchemy import select

    from stajbot.db.schema import DeliveryRow

    async with db.session() as s:
        rows = await s.scalars(select(DeliveryRow).where(DeliveryRow.chat_id == chat_id))
        return [DeliveryStatus(r.status) for r in rows.all()]


async def test_full_flow_routing_dedup_and_no_resend(world):
    w = world
    w.collector.batch = [
        raw("Backend Yazılım Stajyeri (C# & .NET)", "İstanbul / Hibrit", n=1),
        raw("Mobil Uygulama Stajyeri (Flutter)", "Ankara", n=2),
        raw("Muhasebe Uzmanı", "İstanbul", n=3, description="Muhasebe ve finans."),
    ]
    result = await w.scheduler.run_collector("fakeboard")
    assert result.ok and result.fetched == 3 and result.stats.new == 2
    assert result.stats.irrelevant == 1

    ist, ank = w.bot.to(IST_USER), w.bot.to(ANK_USER)
    assert len(ist) == 1 and "Backend Yazılım Stajyeri (C# &amp; .NET)" in ist[0]
    assert "(Hibrit)" in ist[0] and "zorunlu staj ✓" in ist[0]
    assert len(ank) == 1 and "Mobil Uygulama Stajyeri" in ank[0]
    assert all("Muhasebe" not in m["text"] for m in w.bot.sent)
    first = next(m for m in w.bot.sent if m["chat_id"] == IST_USER)
    assert first["parse_mode"] == "HTML"
    assert first["reply_markup"].inline_keyboard[0][0].url == "https://fakeboard.example.com/ilan/1"
    # sessiz saatteki ve günlük özet kullanıcısına anlık mesaj gitmez
    assert w.bot.to(QUIET_USER) == [] and w.bot.to(DAILY_USER) == []

    # 2. tur: aynı ilan tekrar + başka kaynakta aynı ilan (farklı URL) → yeni bildirim yok
    sent_before = len(w.bot.sent)
    w.collector.batch = [
        raw("Backend Yazılım Stajyeri (C# & .NET)", "İstanbul / Hibrit", n=1),
        raw("Backend Yazılım Stajyeri (C# & .NET)", "İstanbul", source="otherboard", n=9),
    ]
    again = await w.scheduler.run_collector("fakeboard")
    assert again.ok and again.stats.new == 0 and again.stats.duplicates == 2
    assert again.deliveries == 0 and len(w.bot.sent) == sent_before

    async with w.db.session() as s:
        found = await repo.search_items(s, "Backend")
    # açıklamalarda da "Backend" geçtiği için başlığa göre süz
    items = [i for i in found if i.title.startswith("Backend Yazılım Stajyeri")]
    assert len(items) == 1 and set(items[0].sources) == {"fakeboard", "otherboard"}


async def test_quiet_hours_then_delivery(world):
    w = world
    pipeline = Pipeline()
    new_items, _ = await pipeline.process(w.db, [raw("Frontend Stajyeri (React)", "İstanbul")])
    await match_users(w.db, new_items)

    # 10:00 TR → QUIET_USER için sessiz saat (00–23); IST_USER'a gider
    at_ten = datetime(2026, 11, 18, 7, 0, tzinfo=UTC)
    await w.notifier.send_pending(at_ten)
    assert len(w.bot.to(IST_USER)) == 1
    assert w.bot.to(QUIET_USER) == []
    assert await _statuses(w.db, QUIET_USER) == [DeliveryStatus.PENDING]

    # 23:30 TR → sessiz saat bitti, birikmiş bildirim gider; tekrar çağrı bir şey göndermez
    after_quiet = datetime(2026, 11, 18, 20, 30, tzinfo=UTC)
    await w.notifier.send_pending(after_quiet)
    assert len(w.bot.to(QUIET_USER)) == 1
    await w.notifier.send_pending(after_quiet + timedelta(minutes=5))
    assert len(w.bot.to(QUIET_USER)) == 1 and len(w.bot.to(IST_USER)) == 1


async def test_daily_digest_and_blocked_user(world):
    w = world
    w.bot.fail_for[ANK_USER] = Forbidden("Forbidden: bot was blocked by the user")
    w.collector.batch = [
        raw("Veri Bilimi Stajyeri", "İstanbul", n=1),
        raw("Siber Güvenlik Stajyeri", "İstanbul", n=2),
        raw("DevOps Stajyeri", "Ankara", n=3),
    ]
    await w.scheduler.run_collector("fakeboard")

    # Ankara kullanıcısı botu engellemiş → pasif, kayıtları SKIPPED
    async with w.db.session() as s:
        assert not (await repo.get_user(s, ANK_USER)).is_active
    assert await _statuses(w.db, ANK_USER) == [DeliveryStatus.SKIPPED]

    # Günlük özet: saat 09:00 TR gelmeden gitmez, gelince tek mesaj
    assert await w.notifier.send_digests(datetime(2026, 11, 19, 5, 0, tzinfo=UTC)) == 0
    sent = await w.notifier.send_digests(datetime(2026, 11, 19, 6, 0, tzinfo=UTC))
    assert sent == 2
    (digest,) = w.bot.to(DAILY_USER)
    assert digest.startswith("<b>Günlük özet · 🎓 Staj ilanları</b> (2)")
    assert "Veri Bilimi Stajyeri" in digest and "Siber Güvenlik Stajyeri" in digest


async def test_failing_source_alerts_admin_once(world):
    w = world

    async def boom() -> list[RawItem]:
        raise RuntimeError("site değişti: <div class='jobs'> bulunamadı & sayfa boş")

    w.collector.fetch = boom  # type: ignore[method-assign]
    for _ in range(4):
        result = await w.scheduler.run_collector("fakeboard")
        assert not result.ok
    alerts = w.bot.to(ADMIN)
    assert len(alerts) == 1  # 3. hatada bir kez; 4. hatada tekrar yok
    assert "3 kez üst üste hata" in alerts[0]
    assert "&lt;div class='jobs'&gt;" in alerts[0] and "&amp; sayfa" in alerts[0]  # kaçışlı

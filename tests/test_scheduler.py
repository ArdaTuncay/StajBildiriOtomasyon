import asyncio
import random
from types import SimpleNamespace
from typing import Any

import pytest

from stajbot.bot.notifier import Notifier
from stajbot.collectors.base import BaseCollector
from stajbot.config import AppConfig, CollectorSettings, EnvSettings, Settings
from stajbot.db import repo
from stajbot.models import DeliveryStatus, RawItem, UserPrefs
from stajbot.scheduler import Scheduler


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_message(self, **kw: Any) -> SimpleNamespace:
        self.sent.append(kw)
        return SimpleNamespace(message_id=len(self.sent))


class FakeCollector(BaseCollector):
    name = "fake"

    def __init__(self, items=None, error: Exception | None = None, gate=None) -> None:
        super().__init__(http=None, settings=CollectorSettings(interval_minutes=30))  # type: ignore[arg-type]
        self.items = items or []
        self.error = error
        self.gate = gate
        self.calls = 0

    async def fetch(self) -> list[RawItem]:
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return list(self.items)


def _raw(n: int) -> RawItem:
    return RawItem(
        source="fake",
        url=f"https://example.com/staj/{n}",
        title=f"Backend Yazılım Stajyeri {n}",
        company=f"Firma {n}",
        location_text="İstanbul",
        description="Python ve Django ile backend geliştirme stajı. Zorunlu staj öğrencileri.",
    )


@pytest.fixture
def settings() -> Settings:
    env = EnvSettings(_env_file=None, admin_chat_id=1)  # type: ignore[call-arg]
    return Settings(env=env, app=AppConfig(default_cities=["İstanbul"]))


@pytest.fixture
def bot() -> FakeBot:
    return FakeBot()


def _scheduler(db, settings, bot, collector, fake_clock) -> Scheduler:
    from stajbot.bot.notifier import RateLimiter

    limiter = RateLimiter(clock=fake_clock, sleep=fake_clock.sleep)
    notifier = Notifier(bot, db, settings, limiter=limiter, sleep=fake_clock.sleep)
    return Scheduler(db, settings, [collector], notifier)


async def test_run_collector_end_to_end(db, settings, bot, fake_clock):
    async with db.session() as s:
        await repo.upsert_user(s, UserPrefs(chat_id=10, cities=["İstanbul"], score_threshold=0))
    sched = _scheduler(db, settings, bot, FakeCollector([_raw(1), _raw(2)]), fake_clock)

    result = await sched.run_collector("fake")
    assert result.ok and result.fetched == 2
    assert result.stats is not None and result.stats.new == 2
    assert result.deliveries == 2
    assert [m["chat_id"] for m in bot.sent] == [10, 10]
    async with db.session() as s:
        (run,) = await repo.recent_source_runs(s, "fake")
        assert run.ok and run.item_count == 2 and run.new_count == 2
        assert await repo.pending_deliveries(s) == []

    # aynı ilanlar tekrar gelirse yeni gönderim olmaz
    again = await sched.run_collector("fake")
    assert again.ok and again.deliveries == 0
    assert len(bot.sent) == 2


async def test_run_collector_failure_records_and_alerts(db, settings, bot, fake_clock):
    sched = _scheduler(db, settings, bot, FakeCollector(error=RuntimeError("site çöktü")),
                       fake_clock)  # fmt: skip
    for _ in range(3):
        result = await sched.run_collector("fake")
        assert not result.ok and "site çöktü" in (result.error or "")
    assert result.alert is not None
    alerts = [m for m in bot.sent if m["chat_id"] == 1]
    assert len(alerts) == 1 and "3 kez üst üste hata" in alerts[0]["text"]
    async with db.session() as s:
        runs = await repo.recent_source_runs(s, "fake")
    assert len(runs) == 3 and not any(r.ok for r in runs)


async def test_run_collector_does_not_overlap(db, settings, bot, fake_clock):
    gate = asyncio.Event()
    collector = FakeCollector([_raw(1)], gate=gate)
    sched = _scheduler(db, settings, bot, collector, fake_clock)
    first = asyncio.create_task(sched.run_collector("fake"))
    await asyncio.sleep(0)
    second = await sched.run_collector("fake")
    assert second.skipped
    gate.set()
    assert (await first).ok
    assert collector.calls == 1


async def test_pending_stays_for_digest_user(db, settings, bot, fake_clock):
    from stajbot.models import NotifyMode

    async with db.session() as s:
        await repo.upsert_user(s, UserPrefs(chat_id=10, score_threshold=0, mode=NotifyMode.DAILY))
    sched = _scheduler(db, settings, bot, FakeCollector([_raw(1)]), fake_clock)
    result = await sched.run_collector("fake")
    assert result.deliveries == 1 and bot.sent == []
    async with db.session() as s:
        (pair,) = await repo.pending_deliveries(s)
    assert pair[0].status is DeliveryStatus.PENDING


class FakeJobQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict[str, Any]]] = []

    def run_repeating(self, callback, **kw):
        self.jobs.append(("repeating", kw))

    def run_custom(self, callback, **kw):
        self.jobs.append(("custom", kw))

    def run_daily(self, callback, **kw):
        self.jobs.append(("daily", kw))


def test_install_registers_jobs(db, settings, bot, fake_clock):
    sched = _scheduler(db, settings, bot, FakeCollector(), fake_clock)
    jq = FakeJobQueue()
    sched.install(jq, rng=random.Random(1))  # type: ignore[arg-type]
    names = {kw["name"]: (kind, kw) for kind, kw in jq.jobs}
    assert set(names) == {"collector:fake", "send_pending", "digests", "reminders"}
    _, coll = names["collector:fake"]
    assert coll["interval"] == 30 * 60
    assert 5 <= coll["first"] <= 60
    assert coll["job_kwargs"]["max_instances"] == 1
    _, digest = names["digests"]
    assert digest["job_kwargs"]["trigger"] == "cron" and digest["job_kwargs"]["minute"] == 0
    _, rem = names["reminders"]
    assert (rem["time"].hour, rem["time"].minute) == (10, 0)
    assert str(rem["time"].tzinfo) == "Europe/Istanbul"


def test_alert_on_empty_resolution():
    from stajbot.collectors.ats.greenhouse import GreenhouseCollector
    from stajbot.scheduler import alert_on_empty

    assert alert_on_empty(FakeCollector()) is True
    gh = GreenhouseCollector(None, CollectorSettings())  # type: ignore[arg-type]
    assert alert_on_empty(gh) is False
    forced = GreenhouseCollector(None, CollectorSettings(options={"alert_on_empty": True}))  # type: ignore[arg-type]
    assert alert_on_empty(forced) is True

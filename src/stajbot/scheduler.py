"""Periyodik işler (python-telegram-bot JobQueue, bot ile aynı event loop).

    scheduler = Scheduler(db, settings, collectors, notifier)
    scheduler.install(app.job_queue)

İşler:
    collector:<ad>   her etkin toplayıcı, `interval_minutes` aralıkla (ilk çalışma 5–60 sn sonra)
                     fetch → source_runs → Pipeline.process → match_users → sağlık → send_pending
    send_pending     5 dakikada bir (sessiz saat bitince / ağ hatasından sonra birikenler)
    digests          her saat başı (günlük / haftalık özetler)
    reminders        her gün 10:00 (kaydedilenlerin son başvuru hatırlatması)
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import time as dtime
from typing import Any
from zoneinfo import ZoneInfo

from telegram.ext import ContextTypes, JobQueue

from stajbot import health
from stajbot.bot.notifier import Notifier
from stajbot.collectors.base import BaseCollector
from stajbot.config import Settings
from stajbot.db import Database, repo
from stajbot.models import SourceRun, utcnow
from stajbot.pipeline.run import Pipeline, ProcessStats, match_users

log = logging.getLogger(__name__)

PENDING_INTERVAL_SECONDS = 5 * 60
REMINDER_TIME = dtime(10, 0)
FIRST_DELAY_RANGE = (5.0, 60.0)
MAX_ERROR_CHARS = 1000


@dataclass
class CollectorResult:
    source: str
    ok: bool
    fetched: int = 0
    stats: ProcessStats | None = None
    deliveries: int = 0
    error: str | None = None
    alert: str | None = None
    skipped: bool = False  # önceki çalışma hâlâ sürüyordu


def alert_on_empty(collector: BaseCollector) -> bool:
    """ "3 kez 0 kayıt" alarmı açık mı? config.yaml `options.alert_on_empty` > sınıf değeri > True.

    Yalnızca filtrelenmiş sonuç döndüren toplayıcılarda (ör. ATS: sadece TR stajları) kapalıdır.
    """
    if "alert_on_empty" in collector.options:
        return bool(collector.options["alert_on_empty"])
    return bool(getattr(collector, "alert_on_empty", True))


class Scheduler:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        collectors: list[BaseCollector],
        notifier: Notifier,
        pipeline: Pipeline | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.collectors = {c.name: c for c in collectors}
        self.notifier = notifier
        self.pipeline = pipeline or Pipeline()
        self.tz = ZoneInfo(settings.app.timezone)
        self._running: set[str] = set()

    # ---------------------------------------------------------- iş mantığı

    async def run_collector(self, name: str) -> CollectorResult:
        """Bir toplayıcıyı uçtan uca çalıştırır. İstisna fırlatmaz."""
        if name in self._running:
            log.warning("%s hâlâ çalışıyor, bu tur atlandı", name)
            return CollectorResult(source=name, ok=False, skipped=True)
        self._running.add(name)
        try:
            return await self._run_collector(self.collectors[name])
        finally:
            self._running.discard(name)

    async def _run_collector(self, collector: BaseCollector) -> CollectorResult:
        started = utcnow()
        result = CollectorResult(source=collector.name, ok=False)
        try:
            raw_items = await collector.fetch()
            result.fetched = len(raw_items)
            new_items, result.stats = await self.pipeline.process(self.db, raw_items)
            result.deliveries = await match_users(self.db, new_items)
            result.ok = True
        except Exception as exc:  # kaynak hatası tüm botu düşürmesin
            result.error = f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]
            log.exception("%s toplayıcısı hata verdi", collector.name)

        run = SourceRun(
            source=collector.name,
            started_at=started,
            finished_at=utcnow(),
            ok=result.ok,
            item_count=result.fetched,
            new_count=result.stats.new if result.stats else 0,
            error=result.error,
        )
        async with self.db.session() as s:
            await repo.record_source_run(s, run)
            result.alert = await health.check_after_run(
                s, collector.name, alert_on_empty=alert_on_empty(collector)
            )
        log.info(
            "%s: ok=%s çekilen=%d yeni=%d gönderim=%d",
            collector.name,
            result.ok,
            result.fetched,
            run.new_count,
            result.deliveries,
        )

        if result.alert:
            await self.notifier.send_admin_alert(result.alert)
        if result.deliveries:
            await self.notifier.send_pending()
        return result

    # ------------------------------------------------------------ JobQueue

    def install(self, job_queue: JobQueue[Any], *, rng: random.Random | None = None) -> None:
        rng = rng or random.Random()
        for name, collector in sorted(self.collectors.items()):
            job_queue.run_repeating(
                self._collector_job,
                interval=collector.interval_minutes * 60,
                first=rng.uniform(*FIRST_DELAY_RANGE),
                name=f"collector:{name}",
                data=name,
                job_kwargs={"max_instances": 1, "coalesce": True, "misfire_grace_time": 300},
            )
        job_queue.run_repeating(
            self._pending_job,
            interval=PENDING_INTERVAL_SECONDS,
            first=PENDING_INTERVAL_SECONDS,
            name="send_pending",
            job_kwargs={"max_instances": 1, "coalesce": True},
        )
        job_queue.run_custom(
            self._digest_job,
            job_kwargs={
                "trigger": "cron",
                "minute": 0,
                "timezone": self.tz,
                "max_instances": 1,
                "coalesce": True,
                "misfire_grace_time": 600,
            },
            name="digests",
        )
        job_queue.run_daily(
            self._reminder_job,
            time=REMINDER_TIME.replace(tzinfo=self.tz),
            name="reminders",
            job_kwargs={"misfire_grace_time": 3600},
        )
        log.info(
            "zamanlayıcı kuruldu: %d toplayıcı (%s)",
            len(self.collectors),
            ", ".join(f"{n}/{c.interval_minutes}dk" for n, c in sorted(self.collectors.items())),
        )

    async def _collector_job(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        assert context.job is not None
        await self.run_collector(str(context.job.data))

    async def _pending_job(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.notifier.send_pending()

    async def _digest_job(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.notifier.send_digests()

    async def _reminder_job(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.notifier.send_deadline_reminders()

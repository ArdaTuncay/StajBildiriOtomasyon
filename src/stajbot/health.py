"""Kaynak sağlığı: `source_runs` tablosunun analizi.

- Bir toplayıcı art arda `STREAK` kez hata verirse veya art arda `STREAK` kez 0 kayıt dönerse
  admin'e bir kez uyarı gider (seri sürdükçe tekrar gönderilmez).
- Böyle bir seriden sonra ilk başarılı çalışmada "düzeldi" mesajı gider.
- `/durum` komutu için `source_health` özetini üretir.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from stajbot.db import repo
from stajbot.models import SourceRun

STREAK = 3


def _failed(run: SourceRun) -> bool:
    return not run.ok


def _empty(run: SourceRun) -> bool:
    return run.ok and run.item_count == 0


def _streak(runs: Sequence[SourceRun], pred: Callable[[SourceRun], bool]) -> int:
    n = 0
    for run in runs:  # en yeniden eskiye
        if not pred(run):
            break
        n += 1
    return n


@dataclass(frozen=True)
class SourceHealth:
    source: str
    last: SourceRun | None
    failures: int  # son çalışmadan geriye ardışık hata sayısı
    empties: int  # son çalışmadan geriye ardışık 0 sonuç sayısı

    @property
    def is_unhealthy(self) -> bool:
        return self.failures >= STREAK or self.empties >= STREAK


def evaluate(
    runs: Sequence[SourceRun], streak: int = STREAK, *, alert_on_empty: bool = True
) -> str | None:
    """Yeni bir çalışma kaydedildikten sonra çağrılır. Gönderilecek uyarı metni veya None.

    `runs` en yeniden eskiye sıralı olmalı ve en az `streak + 1` kayıt içermeli (varsa).
    Uyarı yalnızca seri tam `streak` uzunluğuna ulaştığı an üretilir.
    """
    if not runs:
        return None
    latest = runs[0]
    source = latest.source
    failures = _streak(runs, _failed)
    empties = _streak(runs, _empty) if alert_on_empty else 0
    if failures == streak:
        err = (latest.error or "bilinmeyen hata")[:300]
        return f"{source}: {streak} kez üst üste hata verdi. Son hata: {err}"
    if empties == streak:
        return (
            f"{source}: {streak} kez üst üste 0 kayıt döndü. "
            "Site yapısı veya adresi değişmiş olabilir."
        )
    if latest.ok and latest.item_count > 0 and len(runs) > streak:
        previous = runs[1:]
        was_empty = alert_on_empty and _streak(previous, _empty) >= streak
        if _streak(previous, _failed) >= streak or was_empty:
            return f"{source}: yeniden çalışıyor ✅ ({latest.item_count} kayıt)"
    return None


async def check_after_run(
    s: AsyncSession, source: str, streak: int = STREAK, *, alert_on_empty: bool = True
) -> str | None:
    runs = await repo.recent_source_runs(s, source, limit=streak + 1 + streak)
    return evaluate(runs, streak, alert_on_empty=alert_on_empty)


async def source_health(s: AsyncSession, sources: Sequence[str]) -> list[SourceHealth]:
    out: list[SourceHealth] = []
    for source in sources:
        runs = await repo.recent_source_runs(s, source, limit=10)
        out.append(
            SourceHealth(
                source=source,
                last=runs[0] if runs else None,
                failures=_streak(runs, _failed),
                empties=_streak(runs, _empty),
            )
        )
    return out

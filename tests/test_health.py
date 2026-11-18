from datetime import UTC, datetime, timedelta

from stajbot import health
from stajbot.db import repo
from stajbot.models import SourceRun

T0 = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)


def _runs(*spec: str) -> list[SourceRun]:
    """Eskiden yeniye: "F" hata, "0" boş başarı, "K" kayıtlı başarı. En yeni başta döner."""
    out = []
    for i, code in enumerate(spec):
        out.append(
            SourceRun(
                source="lever",
                started_at=T0 + timedelta(hours=i),
                ok=code != "F",
                item_count=0 if code in "F0" else 5,
                error="Timeout" if code == "F" else None,
            )
        )
    return list(reversed(out))


def test_alert_on_third_failure_only():
    assert health.evaluate(_runs("K", "F", "F")) is None
    alert = health.evaluate(_runs("K", "F", "F", "F"))
    assert alert is not None and "3 kez üst üste hata" in alert and "Timeout" in alert
    assert health.evaluate(_runs("F", "F", "F", "F")) is None  # seri sürüyor → tekrar yok


def test_alert_on_third_empty():
    assert "0 kayıt" in health.evaluate(_runs("K", "0", "0", "0"))
    assert health.evaluate(_runs("0", "0", "0", "0")) is None


def test_recovery_message():
    msg = health.evaluate(_runs("F", "F", "F", "K"))
    assert msg is not None and "yeniden çalışıyor" in msg
    assert health.evaluate(_runs("F", "F", "K")) is None  # seri eşiğe ulaşmamıştı
    assert health.evaluate(_runs("F", "F", "F", "K", "K")) is None


def test_empty_history():
    assert health.evaluate([]) is None


async def test_check_after_run_and_summary(db):
    async with db.session() as s:
        for run in reversed(_runs("K", "F", "F", "F")):
            await repo.record_source_run(s, run)
        alert = await health.check_after_run(s, "lever")
        report = await health.source_health(s, ["lever", "greenhouse"])
    assert alert is not None
    lever, gh = report
    assert lever.failures == 3 and lever.is_unhealthy
    assert gh.last is None and not gh.is_unhealthy


def test_empty_alert_can_be_disabled():
    assert health.evaluate(_runs("K", "0", "0", "0"), alert_on_empty=False) is None
    assert health.evaluate(_runs("0", "0", "0", "K"), alert_on_empty=False) is None
    # hata alarmı yine çalışır
    assert health.evaluate(_runs("K", "F", "F", "F"), alert_on_empty=False) is not None

from typing import Any

import pytest

from stajbot import __main__ as cli
from stajbot.collectors.base import BaseCollector, register_collector
from stajbot.config import AppConfig, CollectorSettings, EnvSettings, Settings
from stajbot.models import RawItem


@pytest.fixture
def settings(tmp_path) -> Settings:
    env = EnvSettings(  # type: ignore[call-arg]
        _env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'x.db'}"
    )
    app = AppConfig(collectors={"demo": CollectorSettings(enabled=True)})
    return Settings(env=env, app=app)


@pytest.fixture
def demo(clean_registry: dict[str, Any], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(cli, "load_collector_modules", lambda: [])

    @register_collector
    class Demo(BaseCollector):
        name = "demo"
        fail = False

        async def fetch(self) -> list[RawItem]:
            if Demo.fail:
                raise RuntimeError("bozuk")
            return [
                RawItem(source="demo", url="https://example.com/1", title="Yazılım Stajyeri",
                        location_text="Ankara", description="Java backend staj"),
                RawItem(source="demo", url="https://example.com/2", title="Muhasebe Uzmanı"),
            ]  # fmt: skip

    return Demo


async def test_run_once_prints_and_hides_irrelevant(settings, demo, capsys):
    assert await cli.run_once(settings, ["demo"], verbose=False) == 0
    out = capsys.readouterr().out
    assert "=== demo: 2 kayıt" in out
    assert "Yazılım Stajyeri" in out and "Ankara" in out
    assert "Muhasebe" not in out and "1 alakasız kayıt gizlendi" in out


async def test_run_once_verbose_and_dry_run(settings, demo, capsys):
    assert await cli.run_once(settings, None, verbose=True) == 0  # --dry-run: etkin olanlar
    assert "Muhasebe Uzmanı" in capsys.readouterr().out


async def test_run_once_errors(settings, demo, capsys):
    assert await cli.run_once(settings, ["yok"], verbose=False) == 2
    demo.fail = True
    assert await cli.run_once(settings, ["demo"], verbose=False) == 1
    assert "HATA → RuntimeError: bozuk" in capsys.readouterr().out


def test_run_bot_requires_token(settings, capsys):
    assert cli.run_bot(settings) == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().out

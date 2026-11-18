from pathlib import Path

import pytest

from stajbot.config import load_settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch: pytest.MonkeyPatch):
    for key in ("TELEGRAM_BOT_TOKEN", "ADMIN_CHAT_ID", "ALLOWED_CHAT_IDS", "DATABASE_URL"):
        monkeypatch.delenv(key, raising=False)


def test_loads_project_config_yaml():
    settings = load_settings(PROJECT_ROOT / "config.yaml", env_file=None)
    assert "İstanbul" in settings.app.default_cities
    assert settings.app.http.max_attempts >= 1
    assert "toptalent" in settings.app.collectors
    assert settings.collector("toptalent").interval_minutes == 360
    # tanımsız toplayıcı varsayılan olarak kapalıdır
    assert settings.collector("yok_boyle_bir_sey").enabled is False


def test_env_values_and_allowed_ids(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("collectors:\n  greenhouse:\n", encoding="utf-8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("ADMIN_CHAT_ID", "42")
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "7, 8")

    settings = load_settings(cfg, env_file=None)
    assert settings.env.telegram_bot_token is not None
    assert settings.env.telegram_bot_token.get_secret_value() == "123:abc"
    assert "123:abc" not in repr(settings.env)  # token log'a sızmamalı
    assert settings.allowed_chat_ids == frozenset({7, 8, 42})
    assert settings.collector("greenhouse").enabled is False


def test_empty_env_values_become_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ADMIN_CHAT_ID", "")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    settings = load_settings(tmp_path / "yok.yaml", env_file=None)
    assert settings.env.admin_chat_id is None
    assert settings.env.telegram_bot_token is None
    assert settings.allowed_chat_ids == frozenset()


def test_invalid_allowed_ids(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "12,abc")
    with pytest.raises(ValueError):
        load_settings(tmp_path / "yok.yaml", env_file=None)

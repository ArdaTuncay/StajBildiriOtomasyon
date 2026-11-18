"""Ayarlar: gizli bilgiler `.env`'den, uygulama ayarları `config.yaml`'dan okunur."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Proje kökündeki data/ klasörü (sözlükler, şirket listesi). src/stajbot/config.py → kök
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"


def load_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


class CollectorSettings(BaseModel):
    enabled: bool = False
    interval_minutes: int | None = Field(default=None, ge=1)
    # Toplayıcıya özel serbest ayarlar (örn. şehir listesi, sayfa sayısı)
    options: dict[str, Any] = Field(default_factory=dict)


class HttpSettings(BaseModel):
    timeout_seconds: float = Field(default=20.0, gt=0)
    min_interval_seconds: float = Field(default=2.0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    backoff_base_seconds: float = Field(default=1.0, ge=0)
    user_agent: str = "StajBot/0.1 (kisisel staj bildirim botu)"
    respect_robots: bool = True


class AppConfig(BaseModel):
    timezone: str = "Europe/Istanbul"
    default_cities: list[str] = Field(default_factory=lambda: ["İstanbul"])
    default_include_remote: bool = True
    score_threshold: float = Field(default=50.0, ge=0, le=100)
    http: HttpSettings = Field(default_factory=HttpSettings)
    collectors: dict[str, CollectorSettings] = Field(default_factory=dict)

    @field_validator("collectors", mode="before")
    @classmethod
    def _none_to_empty(cls, v: Any) -> Any:
        # YAML'da `greenhouse:` gibi boş bırakılan girdiler None gelir
        if isinstance(v, dict):
            return {k: (val if val is not None else {}) for k, val in v.items()}
        return v if v is not None else {}


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    telegram_bot_token: SecretStr | None = None
    admin_chat_id: int | None = None
    allowed_chat_ids: str = ""  # virgülle ayrılmış chat ID listesi
    database_url: str = "sqlite+aiosqlite:///data/stajbot.db"
    anthropic_api_key: SecretStr | None = None
    # A5: bot için açılmış ayrı Gmail hesabı (IMAP + uygulama şifresi, docs/GMAIL_KURULUM.md)
    gmail_address: str | None = None
    gmail_app_password: SecretStr | None = None
    config_path: Path = Path("config.yaml")
    log_level: str = "INFO"

    @field_validator(
        "admin_chat_id",
        "telegram_bot_token",
        "anthropic_api_key",
        "gmail_address",
        "gmail_app_password",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, v: Any) -> Any:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("allowed_chat_ids")
    @classmethod
    def _validate_ids(cls, v: str) -> str:
        for part in v.split(","):
            part = part.strip()
            if part and not part.lstrip("-").isdigit():
                raise ValueError(f"ALLOWED_CHAT_IDS geçersiz değer içeriyor: {part!r}")
        return v


@dataclass(frozen=True)
class Settings:
    env: EnvSettings
    app: AppConfig

    @property
    def allowed_chat_ids(self) -> frozenset[int]:
        ids = {int(p) for p in self.env.allowed_chat_ids.split(",") if p.strip()}
        if self.env.admin_chat_id is not None:
            ids.add(self.env.admin_chat_id)
        return frozenset(ids)

    def collector(self, name: str) -> CollectorSettings:
        return self.app.collectors.get(name, CollectorSettings())


def load_app_config(path: Path) -> AppConfig:
    if not path.exists():
        return AppConfig()
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return AppConfig.model_validate(data)


def load_settings(
    config_path: Path | None = None,
    env_file: Path | str | None = ".env",
) -> Settings:
    env = EnvSettings(_env_file=env_file)  # type: ignore[call-arg]
    app = load_app_config(config_path or env.config_path)
    return Settings(env=env, app=app)

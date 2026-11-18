"""Toplayıcı sözleşmesi ve kayıt defteri (docs/RAPOR.md §5.3).

Yeni bir kaynak eklemek için:

    @register_collector
    class YouthallCollector(BaseCollector):
        name = "youthall"
        default_interval_minutes = 120

        async def fetch(self) -> list[RawItem]:
            data = await self.http.get_json("https://...")
            return [RawItem(source=self.name, url=..., title=...) for ... in data]

ve `config.yaml` içinde `collectors.youthall.enabled: true` yap.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import re
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar

from stajbot.config import CollectorSettings

if TYPE_CHECKING:
    from stajbot.collectors.http import HttpClient
    from stajbot.config import Settings
    from stajbot.models import RawItem

log = logging.getLogger(__name__)

_NAME_RE = re.compile(r"^[a-z0-9_]+$")
_SKIP_MODULES = {"stajbot.collectors.base", "stajbot.collectors.http"}

_REGISTRY: dict[str, type[BaseCollector]] = {}


class BaseCollector(ABC):
    name: ClassVar[str]
    default_interval_minutes: ClassVar[int] = 120

    def __init__(self, http: HttpClient, settings: CollectorSettings | None = None) -> None:
        self.http = http
        self.settings = settings or CollectorSettings()
        self.log = logging.getLogger(f"stajbot.collectors.{self.name}")

    @property
    def interval_minutes(self) -> int:
        return self.settings.interval_minutes or self.default_interval_minutes

    @property
    def options(self) -> dict[str, Any]:
        return self.settings.options

    @abstractmethod
    async def fetch(self) -> list[RawItem]:
        """Kaynaktan ham kayıtları çeker.

        Hata durumunda istisna fırlatır (sağlık takibini çağıran taraf yapar).
        Ağ dışında yan etkisi yoktur: DB'ye yazmaz, mesaj göndermez.
        """


def register_collector[C: type[BaseCollector]](cls: C) -> C:
    if not (isinstance(cls, type) and issubclass(cls, BaseCollector)):
        raise TypeError("register_collector yalnızca BaseCollector alt sınıflarında kullanılabilir")
    name = getattr(cls, "name", None)
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(
            f"{cls.__qualname__}: geçersiz toplayıcı adı {name!r} (yalnızca a-z, 0-9, _)"
        )
    existing = _REGISTRY.get(name)
    if existing is not None and (existing.__module__, existing.__qualname__) != (
        cls.__module__,
        cls.__qualname__,
    ):
        owner = f"{existing.__module__}.{existing.__qualname__}"
        raise ValueError(f"'{name}' adı zaten {owner} tarafından kullanılıyor")
    _REGISTRY[name] = cls
    return cls


def registered_collectors() -> dict[str, type[BaseCollector]]:
    return dict(_REGISTRY)


def load_collector_modules(package: str = "stajbot.collectors") -> list[str]:
    """Paket altındaki tüm modülleri içe aktarır; böylece `@register_collector` çalışır."""
    pkg = importlib.import_module(package)
    loaded: list[str] = []
    for mod in pkgutil.walk_packages(pkg.__path__, prefix=f"{package}."):
        if mod.name in _SKIP_MODULES:
            continue
        importlib.import_module(mod.name)
        loaded.append(mod.name)
    return loaded


def get_enabled_collectors(settings: Settings, http: HttpClient) -> list[BaseCollector]:
    configured = settings.app.collectors
    for name, cfg in configured.items():
        if cfg.enabled and name not in _REGISTRY:
            log.warning("config.yaml'da etkin ama kodda bulunmayan toplayıcı: %s", name)
    return [
        cls(http, configured[name])
        for name, cls in sorted(_REGISTRY.items())
        if name in configured and configured[name].enabled
    ]

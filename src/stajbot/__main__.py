"""Giriş noktası.

    python -m stajbot --check     # ayarları yükle, DB'yi oluştur, toplayıcıları listele

Bot + zamanlayıcı çalıştırma Faz 2'de (A7) eklenecek.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from stajbot.collectors.base import load_collector_modules, registered_collectors
from stajbot.config import Settings, load_settings
from stajbot.db import Database


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    # httpx her isteği INFO'da loglar; gürültüyü azalt
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def check(settings: Settings) -> int:
    db = Database(settings.env.database_url)
    await db.create_all()
    await db.dispose()

    load_collector_modules()
    registered = registered_collectors()
    configured = settings.app.collectors

    print("✓ Ayarlar yüklendi")
    print(f"✓ Veritabanı hazır: {settings.env.database_url}")
    print(
        f"  Telegram token: {'var' if settings.env.telegram_bot_token else 'YOK (.env içine ekle)'}"
    )
    print(f"  Admin chat ID : {settings.env.admin_chat_id or 'YOK'}")
    print(f"  Varsayılan şehirler: {', '.join(settings.app.default_cities)}")
    print(f"\nToplayıcılar ({len(registered)} kodda kayıtlı):")
    for name in sorted(set(registered) | set(configured)):
        in_code = "kodda var " if name in registered else "kod yok   "
        enabled = "etkin" if configured.get(name) and configured[name].enabled else "kapalı"
        print(f"  - {name:<16} {in_code} {enabled}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stajbot")
    parser.add_argument("--check", action="store_true", help="Ayarları ve veritabanını kontrol et")
    args = parser.parse_args(argv)

    settings = load_settings()
    setup_logging(settings.env.log_level)

    if args.check:
        return asyncio.run(check(settings))

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

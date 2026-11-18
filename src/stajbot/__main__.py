"""Giriş noktası.

python -m stajbot                    # bot + zamanlayıcı (Docker'da çalışan komut)
python -m stajbot --check            # ayarları yükle, DB'yi oluştur, toplayıcıları listele
python -m stajbot --run-once lever   # tek toplayıcıyı çalıştır, sonucu yazdır (DB'ye yazmaz,
                                     # mesaj göndermez)
python -m stajbot --dry-run          # tüm etkin toplayıcılar için --run-once
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from collections import Counter

from stajbot.collectors.base import (
    get_enabled_collectors,
    load_collector_modules,
    registered_collectors,
)
from stajbot.collectors.http import HttpClient
from stajbot.config import Settings, load_settings
from stajbot.db import Database
from stajbot.models import Item, ItemType

log = logging.getLogger("stajbot")


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    # httpx her isteği, APScheduler her iş çalıştırmayı INFO'da loglar; gürültüyü azalt
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)


def _utf8_stdout() -> None:
    # Windows'ta çıktı bir boruya yönlendirilince cp1254 kullanılır ve "✓" gibi karakterlerde çöker
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ --check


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


# ------------------------------------------------------- --run-once / --dry-run


def _print_items(name: str, items: list[Item], seconds: float, verbose: bool) -> None:
    counts = Counter(i.type for i in items)
    summary = ", ".join(f"{t.value}={counts[t]}" for t in ItemType if counts[t])
    print(f"\n=== {name}: {len(items)} kayıt, {seconds:.1f} sn ({summary or 'boş'})")
    shown = [i for i in items if verbose or i.type is not ItemType.IRRELEVANT]
    shown.sort(key=lambda i: (i.type.value, -i.score))
    for item in shown:
        where = ", ".join(item.cities) or "-"
        company = f" — {item.company}" if item.company else ""
        print(f"  [{item.type.value:<10} {item.score:5.1f}] {where} ({item.work_mode.value})")
        print(f"      {item.title}{company}")
        print(f"      {item.url}")
    hidden = len(items) - len(shown)
    if hidden:
        print(f"  … {hidden} alakasız kayıt gizlendi (görmek için --verbose)")


async def run_once(settings: Settings, names: list[str] | None, *, verbose: bool) -> int:
    """Toplayıcıları çalıştırır ve sonuçları sınıflandırıp yazdırır. DB'ye yazmaz."""
    from stajbot.pipeline.run import Pipeline

    load_collector_modules()
    registry = registered_collectors()
    pipeline = Pipeline()
    failed = 0
    async with HttpClient(settings.app.http) as http:
        if names is None:
            collectors = get_enabled_collectors(settings, http)
        else:
            unknown = [n for n in names if n not in registry]
            if unknown:
                print(f"Bilinmeyen toplayıcı: {', '.join(unknown)}. Mevcut: {', '.join(registry)}")
                return 2
            collectors = [registry[n](http, settings.collector(n)) for n in names]
        for collector in collectors:
            started = time.monotonic()
            try:
                raw = await collector.fetch()
            except Exception as exc:
                failed += 1
                print(f"\n=== {collector.name}: HATA → {type(exc).__name__}: {exc}")
                continue
            items: list[Item] = []
            for r in raw:
                try:
                    items.append(pipeline.enrich(r))
                except (ValueError, TypeError) as exc:
                    print(f"  geçersiz kayıt atlandı: {exc}")
            _print_items(collector.name, items, time.monotonic() - started, verbose)
    return 1 if failed else 0


# ---------------------------------------------------------------------- bot


def run_bot(settings: Settings) -> int:
    from telegram import Update
    from telegram.ext import Application

    from stajbot.bot.app import build_application
    from stajbot.bot.notifier import Notifier
    from stajbot.scheduler import Scheduler

    if settings.env.telegram_bot_token is None:
        print("TELEGRAM_BOT_TOKEN tanımlı değil. .env.example'ı .env olarak kopyala ve doldur.")
        return 2

    db = Database(settings.env.database_url)
    resources: dict[str, HttpClient] = {}

    async def on_startup(app: Application) -> None:
        await db.create_all()
        load_collector_modules()
        http = HttpClient(settings.app.http)
        resources["http"] = http
        notifier: Notifier = app.bot_data["notifier"]
        collectors = get_enabled_collectors(settings, http)
        scheduler = Scheduler(db, settings, collectors, notifier)
        assert app.job_queue is not None, "python-telegram-bot[job-queue] kurulu olmalı"
        scheduler.install(app.job_queue)
        app.bot_data["scheduler"] = scheduler

        me = await app.bot.get_me()
        log.info("bot hazır: @%s · %d toplayıcı", me.username, len(collectors))
        admin = settings.env.admin_chat_id
        if admin is None:
            log.warning("ADMIN_CHAT_ID yok. Bota Telegram'dan /start yaz; chat ID'ni söyleyecek.")
        else:
            names = ", ".join(c.name for c in collectors) or "yok"
            await notifier.send(admin, f"🚀 StajBot başladı · toplayıcılar: {names}")

    async def on_shutdown(app: Application) -> None:
        http = resources.get("http")
        if http is not None:
            await http.aclose()
        await db.dispose()
        log.info("bot kapandı")

    app = build_application(settings, db, on_startup=on_startup, on_shutdown=on_shutdown)
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(prog="stajbot", description="Staj bildirim botu")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Ayarları ve veritabanını kontrol et")
    group.add_argument(
        "--run-once",
        metavar="TOPLAYICI",
        nargs="+",
        help="Toplayıcı(ları) bir kez çalıştırıp sonucu yazdır (DB'ye yazmaz, mesaj göndermez)",
    )
    group.add_argument(
        "--dry-run", action="store_true", help="Tüm etkin toplayıcılar için --run-once"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Alakasız kayıtları da göster")
    args = parser.parse_args(argv)

    settings = load_settings()
    setup_logging(settings.env.log_level)

    if args.check:
        return asyncio.run(check(settings))
    if args.run_once:
        return asyncio.run(run_once(settings, args.run_once, verbose=args.verbose))
    if args.dry_run:
        return asyncio.run(run_once(settings, None, verbose=args.verbose))
    return run_bot(settings)


if __name__ == "__main__":
    sys.exit(main())

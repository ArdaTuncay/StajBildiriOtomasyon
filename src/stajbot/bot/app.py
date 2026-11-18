"""python-telegram-bot `Application` kurulumu.

    app = build_application(settings, db)
    app.run_polling()        # A7: zamanlanmış işler app.job_queue üzerine eklenir

`bot_data` içeriği: db, settings, tz (ZoneInfo), resolver (LocationResolver), notifier.
Periyodik işler (toplayıcılar, özetler, hatırlatmalar) ayrı APScheduler yerine PTB JobQueue ile
aynı event loop'ta çalışır.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from zoneinfo import ZoneInfo

from telegram import BotCommand, LinkPreviewOptions, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    Defaults,
    TypeHandler,
)

from stajbot.bot import handlers as h
from stajbot.bot.notifier import Notifier
from stajbot.config import Settings
from stajbot.db import Database
from stajbot.pipeline.location import default_resolver

COMMANDS = {
    "start": h.cmd_start,
    "sehirler": h.cmd_cities,
    "tur": h.cmd_types,
    "mod": h.cmd_mode,
    "saat": h.cmd_hour,
    "ayarlar": h.cmd_prefs,
    "filtre": h.cmd_filter,
    "sessiz": h.cmd_quiet,
    "son": h.cmd_recent,
    "ara": h.cmd_search,
    "kaydedilenler": h.cmd_saved,
    "durdur": h.cmd_pause,
    "devam": h.cmd_resume,
    "durum": h.cmd_status,
    "yardim": h.cmd_help,
    "help": h.cmd_help,
}


Hook = Callable[[Application], Awaitable[None]]


async def _set_commands(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand(name, desc) for name, desc in h.BOT_COMMANDS])


def build_application(
    settings: Settings,
    db: Database,
    *,
    on_startup: Hook | None = None,
    on_shutdown: Hook | None = None,
) -> Application:
    """`on_startup` bot bağlandıktan sonra (event loop içinde), `on_shutdown` kapanırken çalışır."""
    token = settings.env.telegram_bot_token
    if token is None:
        raise RuntimeError("TELEGRAM_BOT_TOKEN tanımlı değil (.env dosyasına ekle)")
    tz = ZoneInfo(settings.app.timezone)
    defaults = Defaults(
        parse_mode=ParseMode.HTML,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
        tzinfo=tz,
    )

    async def post_init(app: Application) -> None:
        await _set_commands(app)
        if on_startup is not None:
            await on_startup(app)

    builder = Application.builder().token(token.get_secret_value()).defaults(defaults)
    builder = builder.post_init(post_init)
    if on_shutdown is not None:
        builder = builder.post_shutdown(on_shutdown)
    app = builder.build()
    register_handlers(app)
    app.bot_data.update(
        db=db,
        settings=settings,
        tz=tz,
        resolver=default_resolver(),
        notifier=Notifier(app.bot, db, settings),
    )
    return app


def register_handlers(app: Application) -> None:
    app.add_handler(TypeHandler(Update, h.access_guard), group=-1)
    for name, callback in COMMANDS.items():
        app.add_handler(CommandHandler(name, callback))
    app.add_handler(CallbackQueryHandler(h.on_callback))
    app.add_error_handler(h.on_error)

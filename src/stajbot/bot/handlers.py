"""Bot komutları ve buton işleyicileri (docs/RAPOR.md §8.1).

Yapı: her komutun asıl işi Telegram nesnelerine bağımlı olmayan bir `*_text` / `toggle_*`
fonksiyonunda yapılır (veritabanı + ayarlar alır, metin döner). PTB işleyicileri yalnızca
bu fonksiyonları çağırıp yanıtı gönderir; böylece mantık sahte Update gerektirmeden test edilir.

Sihirbaz (/start): şehir → tür → mod. Durum `context.user_data["wizard"]` içinde tutulur;
ConversationHandler'a gerek kalmadan butonların "Tamam" adımı bir sonraki klavyeyi açar.
"""

from __future__ import annotations

import logging
import shlex
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ApplicationHandlerStop, ContextTypes

from stajbot.bot.formatting import (
    TYPE_NAMES,
    esc,
    format_date,
    format_digest,
    format_prefs,
    source_name,
)
from stajbot.bot.keyboards import (
    CHECK,
    Callback,
    city_keyboard,
    item_keyboard,
    mode_keyboard,
    parse_callback,
    types_keyboard,
)
from stajbot.config import Settings
from stajbot.db import Database, repo
from stajbot.models import Feedback, ItemType, NotifyMode, UserPrefs, utcnow
from stajbot.pipeline.location import LocationResolver, default_resolver
from stajbot.pipeline.normalize import tr_fold
from stajbot.pipeline.run import user_matches

log = logging.getLogger(__name__)

RECENT_HOURS = 24
RECENT_LIMIT = 20
SEARCH_LIMIT = 20
MIN_SEARCH_CHARS = 2
MAX_KEYWORDS = 30

HELP_TEXT = """<b>Komutlar</b>
/start · kurulum sihirbazı
/sehirler · şehir seç (+ uzaktan)
/tur · staj / etkinlik / haber aç-kapat
/mod · anlık, günlük veya haftalık özet
/saat 9 · özet saati
/filtre +python -satış · anahtar kelime filtresi (/filtre temizle)
/sessiz 23-08 · sessiz saatler (/sessiz kapat)
/son · son 24 saatte eşleşenler
/ara kelime · veritabanında ara
/kaydedilenler · ⭐ kaydettiklerin
/ayarlar · mevcut ayarların
/durdur · /devam · bildirimleri durdur / sürdür
/durum · kaynak sağlığı (yalnızca admin)"""

BOT_COMMANDS = [
    ("start", "Kurulum sihirbazı"),
    ("sehirler", "Şehir seç"),
    ("tur", "Bildirim türleri"),
    ("mod", "Anlık / günlük / haftalık"),
    ("filtre", "Anahtar kelime filtresi"),
    ("sessiz", "Sessiz saatler (ör. 23-08)"),
    ("son", "Son 24 saatte eşleşenler"),
    ("ara", "Veritabanında ara"),
    ("kaydedilenler", "Kaydettiğin ilanlar"),
    ("ayarlar", "Ayarlarını göster"),
    ("durdur", "Bildirimleri durdur"),
    ("devam", "Bildirimleri sürdür"),
    ("durum", "Kaynak sağlığı (admin)"),
    ("yardim", "Yardım"),
]

FEEDBACK_TOASTS = {
    Feedback.SAVED: "⭐ Kaydedildi. Son başvurudan önce hatırlatacağım.",
    Feedback.APPLIED: "✅ Başvurdun olarak işaretlendi. Başarılar!",
    Feedback.DISMISSED: "🚫 Tamam, bu ilanı geçiyoruz.",
}


# ================================================================ saf yardımcılar


class UsageError(ValueError):
    """Kullanıcıya gösterilecek hatalı komut kullanımı."""


def default_prefs(settings: Settings, chat_id: int) -> UserPrefs:
    return UserPrefs(
        chat_id=chat_id,
        cities=list(settings.app.default_cities),
        include_remote=settings.app.default_include_remote,
        score_threshold=settings.app.score_threshold,
    )


def parse_filter_args(text: str, include: list[str], exclude: list[str]) -> tuple[list, list]:
    """`+python +go -satış "veri bilimi"` → (dahil, hariç). İşaretsiz kelime = dahil.

    Bir kelime bir listeye eklenince diğerinden çıkarılır. Kelimeler yazıldığı gibi saklanır;
    tekrar kontrolü (ve eşleştirme, bkz. `keyword_pattern`) `tr_fold` ile büyük/küçük harf ve
    Türkçe karakterden bağımsız yapılır ("Intern" = "intern" = "ıntern").
    """
    try:
        tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()
    inc, exc = list(include), list(exclude)
    for token in tokens:
        sign, word = ("-", token[1:]) if token.startswith("-") else ("+", token.lstrip("+"))
        word = " ".join(word.split())
        key = tr_fold(word)
        if not key:
            continue
        target, other = (inc, exc) if sign == "+" else (exc, inc)
        other[:] = [w for w in other if tr_fold(w) != key]
        target[:] = [w for w in target if tr_fold(w) != key]
        target.append(word)
    if len(inc) + len(exc) > MAX_KEYWORDS:
        raise UsageError(f"En fazla {MAX_KEYWORDS} kelime tanımlanabilir.")
    return inc, exc


def parse_quiet(text: str) -> tuple[int, int] | None:
    """`23-08` → (23, 8); `kapat` → None."""
    text = text.strip()
    if tr_fold(text) in ("kapat", "kapali", "off", "yok"):
        return None
    parts = text.replace("–", "-").replace(":00", "").split("-")
    if len(parts) != 2:
        raise UsageError("Kullanım: /sessiz 23-08 · kapatmak için /sessiz kapat")
    start, end = (_parse_hour(p) for p in parts)
    if start == end:
        raise UsageError("Başlangıç ve bitiş saati aynı olamaz.")
    return start, end


def _parse_hour(text: str) -> int:
    text = text.strip()
    if not text.isdigit() or not 0 <= int(text) <= 23:
        raise UsageError(f"Geçersiz saat: {text!r} (0–23 arası olmalı)")
    return int(text)


def _same_city(a: str, b: str) -> bool:
    return tr_fold(a) == tr_fold(b)


# ======================================================= veritabanı + metin mantığı


async def ensure_user(db: Database, settings: Settings, chat_id: int) -> tuple[UserPrefs, bool]:
    """Kullanıcıyı getirir; yoksa config.yaml varsayılanlarıyla oluşturur."""
    async with db.session() as s:
        user = await repo.get_user(s, chat_id)
        if user is not None:
            return user, False
        return await repo.upsert_user(s, default_prefs(settings, chat_id)), True


async def update_user(db: Database, settings: Settings, chat_id: int, **changes: Any) -> UserPrefs:
    user, _ = await ensure_user(db, settings, chat_id)
    async with db.session() as s:
        return await repo.upsert_user(s, replace(user, **changes))


async def filter_text(db: Database, settings: Settings, chat_id: int, args: str) -> str:
    user, _ = await ensure_user(db, settings, chat_id)
    args = args.strip()
    if tr_fold(args) in ("temizle", "sifirla", "clear"):
        await update_user(db, settings, chat_id, include_keywords=[], exclude_keywords=[])
        return "🧹 Filtreler temizlendi."
    if args:
        inc, exc = parse_filter_args(args, user.include_keywords, user.exclude_keywords)
        user = await update_user(db, settings, chat_id, include_keywords=inc, exclude_keywords=exc)
        head = "✅ Filtre güncellendi."
    else:
        head = "<b>Filtrelerin</b>"
    return (
        f"{head}\n"
        f"➕ Aranan: {esc(', '.join(user.include_keywords) or '-')}\n"
        f"➖ Hariç: {esc(', '.join(user.exclude_keywords) or '-')}\n\n"
        "Kullanım: <code>/filtre +python +go -satış</code> · <code>/filtre temizle</code>\n"
        "Aranan kelimeler yalnızca staj ilanlarına uygulanır; hariç kelimeler hepsine."
    )


async def quiet_text(db: Database, settings: Settings, chat_id: int, args: str) -> str:
    if not args.strip():
        user, _ = await ensure_user(db, settings, chat_id)
        if user.quiet_start is None or user.quiet_end is None:
            return "🌙 Sessiz saat kapalı. Açmak için: <code>/sessiz 23-08</code>"
        return (
            f"🌙 Sessiz saatler: {user.quiet_start:02d}:00–{user.quiet_end:02d}:00\n"
            "Kapatmak için: <code>/sessiz kapat</code>"
        )
    parsed = parse_quiet(args)
    if parsed is None:
        await update_user(db, settings, chat_id, quiet_start=None, quiet_end=None)
        return "🔔 Sessiz saat kapatıldı."
    start, end = parsed
    await update_user(db, settings, chat_id, quiet_start=start, quiet_end=end)
    return (
        f"🌙 Sessiz saatler: {start:02d}:00–{end:02d}:00. "
        "Bu aralıkta gelen bildirimler bitişte gönderilir."
    )


async def hour_text(db: Database, settings: Settings, chat_id: int, args: str) -> str:
    if not args.strip():
        user, _ = await ensure_user(db, settings, chat_id)
        return f"⏰ Özet saati: {user.digest_hour:02d}:00. Değiştirmek için: <code>/saat 9</code>"
    hour = _parse_hour(args.split(":")[0])
    user = await update_user(db, settings, chat_id, digest_hour=hour)
    note = (
        "" if user.mode is not NotifyMode.INSTANT else " (Şu an anlık moddasın; /mod ile değiştir.)"
    )
    return f"⏰ Özet saati {hour:02d}:00 olarak ayarlandı.{note}"


async def recent_text(
    db: Database, settings: Settings, chat_id: int, now: datetime, tz: ZoneInfo
) -> list[str]:
    user, _ = await ensure_user(db, settings, chat_id)
    async with db.session() as s:
        items = await repo.recent_items(s, now - timedelta(hours=RECENT_HOURS))
    matched = [i for i in items if user_matches(user, i, now)]
    if not matched:
        return ["Son 24 saatte ayarlarına uyan yeni bildirim yok. 🙂"]
    matched.sort(key=lambda i: -i.score)
    shown = matched[:RECENT_LIMIT]
    hint = f"… ve {len(matched) - len(shown)} tane daha." if len(matched) > len(shown) else ""
    return format_digest(shown, now, tz, title="Son 24 saat", more_hint=hint)


async def search_text(db: Database, query: str, now: datetime, tz: ZoneInfo) -> list[str]:
    query = " ".join(query.split())
    if len(query) < MIN_SEARCH_CHARS:
        return ["Kullanım: <code>/ara python</code>"]
    async with db.session() as s:
        items = await repo.search_items(s, query, limit=SEARCH_LIMIT)
    if not items:
        return [f"“{esc(query)}” için sonuç bulunamadı."]
    return format_digest(items, now, tz, title=f"Arama: {query}")


async def saved_text(db: Database, chat_id: int, now: datetime, tz: ZoneInfo) -> list[str]:
    async with db.session() as s:
        items = await repo.items_with_feedback(s, chat_id, Feedback.SAVED)
    if not items:
        return ["Henüz kaydettiğin ilan yok. İlan mesajlarındaki ⭐ Kaydet butonunu kullan."]
    return format_digest(items, now, tz, title="⭐ Kaydedilenler")


async def status_text(db: Database, settings: Settings, tz: ZoneInfo) -> str:
    from stajbot.collectors.base import registered_collectors
    from stajbot.health import source_health

    names = sorted(n for n, c in settings.app.collectors.items() if c.enabled)
    if not names:
        return "Etkin toplayıcı yok (config.yaml)."
    lines = ["<b>Kaynak durumu</b>"]
    async with db.session() as s:
        report = await source_health(s, names)
    registry = registered_collectors()
    for sh in report:
        name = esc(source_name(sh.source))
        run = sh.last
        if run is None:
            lines.append(f"⏳ {name} · henüz çalışmadı")
            continue
        when = format_date(run.started_at, tz, with_time=True)
        if run.ok:
            # ATS gibi yalnızca filtrelenmiş sonuç dönen kaynaklarda 0 kayıt normaldir
            cls = registry.get(sh.source)
            empty_matters = settings.collector(sh.source).options.get(
                "alert_on_empty", getattr(cls, "alert_on_empty", True)
            )
            warn = sh.failures >= 3 or (empty_matters and sh.empties >= 3)
            icon = "⚠️" if warn else "✅"
            line = f"{icon} {name} · {when} · {run.item_count} kayıt / {run.new_count} yeni"
            if empty_matters and sh.empties >= 2:
                line += f" · {sh.empties} kez üst üste 0 kayıt"
        else:
            err = esc((run.error or "bilinmeyen hata")[:200])
            line = f"❌ {name} · {when} · {err}"
            if sh.failures >= 2:
                line += f" · {sh.failures} ardışık hata"
        lines.append(line)
    return "\n".join(lines)


async def toggle_city(db: Database, settings: Settings, chat_id: int, city: str) -> UserPrefs:
    user, _ = await ensure_user(db, settings, chat_id)
    cities = [c for c in user.cities if not _same_city(c, city)]
    if len(cities) == len(user.cities):
        cities.append(city)
    return await update_user(db, settings, chat_id, cities=cities)


async def toggle_type(
    db: Database, settings: Settings, chat_id: int, item_type: ItemType
) -> UserPrefs:
    user, _ = await ensure_user(db, settings, chat_id)
    types = [t for t in user.types if t is not item_type]
    if len(types) == len(user.types):
        types.append(item_type)
    return await update_user(db, settings, chat_id, types=types)


def mode_confirmation(user: UserPrefs) -> str:
    if user.mode is NotifyMode.INSTANT:
        return "⚡ Anlık mod: yeni ilanlar bulunduğu anda gelir."
    when = "her gün" if user.mode is NotifyMode.DAILY else "her Pazartesi"
    return (
        f"📬 Özet modu: bildirimler {when} {user.digest_hour:02d}:00'da tek mesajda gelir. "
        "Saati değiştirmek için <code>/saat 9</code>"
    )


# ===================================================================== PTB katmanı


def _deps(context: ContextTypes.DEFAULT_TYPE) -> tuple[Database, Settings, ZoneInfo]:
    data = context.bot_data
    return data["db"], data["settings"], data["tz"]


def _resolver(context: ContextTypes.DEFAULT_TYPE) -> LocationResolver:
    return context.bot_data.get("resolver") or default_resolver()


def _args(context: ContextTypes.DEFAULT_TYPE) -> str:
    return " ".join(context.args or [])


async def _reply(
    update: Update, texts: str | list[str], markup: InlineKeyboardMarkup | None = None
) -> None:
    msg = update.effective_message
    if msg is None:
        return
    texts = [texts] if isinstance(texts, str) else texts
    for i, text in enumerate(texts):
        await msg.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=markup if i == len(texts) - 1 else None
        )


def _chat_id(update: Update) -> int:
    assert update.effective_chat is not None
    return update.effective_chat.id


async def access_guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Grup -1'de çalışır; izinsiz sohbetlerde sonraki işleyicileri durdurur."""
    _, settings, _ = _deps(context)
    chat = update.effective_chat
    if chat is not None and chat.id in settings.allowed_chat_ids:
        return
    if chat is not None:
        log.info("İzinsiz erişim denemesi: chat=%s", chat.id)
        if update.callback_query:
            await update.callback_query.answer("Bu bot özel.", show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text(
                f"🔒 Bu bot özel. Chat ID'n: <code>{chat.id}</code>\n"
                ".env dosyasındaki ALLOWED_CHAT_IDS'e (veya ADMIN_CHAT_ID'ye) ekle ve botu "
                "yeniden başlat.",
                parse_mode=ParseMode.HTML,
            )
    raise ApplicationHandlerStop


# ----------------------------------------------------------------- komutlar


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    user, created = await ensure_user(db, settings, _chat_id(update))
    if not user.is_active:
        async with db.session() as s:
            await repo.set_user_active(s, user.chat_id, True)
    context.user_data["wizard"] = True  # type: ignore[index]
    context.user_data["city_page"] = 0  # type: ignore[index]
    hello = "👋 Merhaba!" if created else "👋 Tekrar hoş geldin!"
    await _reply(
        update,
        f"{hello} Seçtiğin şehirlerdeki yazılım stajı ilanlarını, etkinlikleri ve faydalı "
        "haberleri sana bildireceğim.\n\n<b>1/3 · Şehirler</b>: takip etmek istediklerini seç.",
        city_keyboard(_resolver(context).provinces, user.cities, user.include_remote),
    )


async def cmd_cities(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    user, _ = await ensure_user(db, settings, _chat_id(update))
    context.user_data["city_page"] = 0  # type: ignore[index]
    await _reply(
        update,
        "📍 Takip ettiğin şehirler (✓). Dokunarak ekle/çıkar:",
        city_keyboard(_resolver(context).provinces, user.cities, user.include_remote),
    )


async def cmd_types(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    user, _ = await ensure_user(db, settings, _chat_id(update))
    await _reply(update, "📬 Hangi bildirimleri almak istersin?", types_keyboard(user.types))


async def cmd_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    user, _ = await ensure_user(db, settings, _chat_id(update))
    await _reply(update, "⏱ Bildirimler nasıl gelsin?", mode_keyboard(user.mode))


async def cmd_hour(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    await _run_text(update, hour_text(db, settings, _chat_id(update), _args(context)))


async def cmd_prefs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    user, _ = await ensure_user(db, settings, _chat_id(update))
    await _reply(update, format_prefs(user))


async def cmd_filter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    await _run_text(update, filter_text(db, settings, _chat_id(update), _args(context)))


async def cmd_quiet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    await _run_text(update, quiet_text(db, settings, _chat_id(update), _args(context)))


async def cmd_recent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, tz = _deps(context)
    await _reply(update, await recent_text(db, settings, _chat_id(update), utcnow(), tz))


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, _, tz = _deps(context)
    await _reply(update, await search_text(db, _args(context), utcnow(), tz))


async def cmd_saved(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, _, tz = _deps(context)
    await _reply(update, await saved_text(db, _chat_id(update), utcnow(), tz))


async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    await ensure_user(db, settings, _chat_id(update))
    async with db.session() as s:
        await repo.set_user_active(s, _chat_id(update), False)
    await _reply(update, "⏸ Bildirimler durduruldu. Yeniden başlatmak için /devam")


async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, _ = _deps(context)
    await ensure_user(db, settings, _chat_id(update))
    async with db.session() as s:
        await repo.set_user_active(s, _chat_id(update), True)
    await _reply(update, "▶️ Bildirimler yeniden açık.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db, settings, tz = _deps(context)
    if _chat_id(update) != settings.env.admin_chat_id:
        await _reply(update, "Bu komut yalnızca admin içindir.")
        return
    await _reply(update, await status_text(db, settings, tz))


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _reply(update, HELP_TEXT)


async def _run_text(update: Update, coro: Any) -> None:
    try:
        text = await coro
    except UsageError as exc:
        text = f"⚠️ {esc(str(exc))}"
    await _reply(update, text)


# ------------------------------------------------------------------ butonlar


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    cb = parse_callback(query.data)
    if cb is None or cb.kind == "noop":
        await query.answer()
        return
    handler = {"fb": _cb_feedback, "city": _cb_city, "type": _cb_type, "mode": _cb_mode}[cb.kind]
    await handler(update, context, cb)


async def _cb_feedback(update: Update, context: ContextTypes.DEFAULT_TYPE, cb: Callback) -> None:
    db, _, _ = _deps(context)
    query = update.callback_query
    assert query is not None
    chosen = Feedback(cb.action)
    item_id = int(cb.value)
    # Seçili buton tekrar basılırsa geri al (mevcut durum klavyedeki ✓ işaretinden okunur)
    already = _button_checked(query.message, query.data)
    new_fb = None if already else chosen
    async with db.session() as s:
        ok = await repo.set_feedback(s, _chat_id(update), item_id, new_fb)
        item = await repo.get_item(s, item_id) if ok else None
    if not ok or item is None:
        await query.answer("Bu ilan bulunamadı.")
        return
    await query.answer("Geri alındı." if new_fb is None else FEEDBACK_TOASTS[new_fb])
    await query.edit_message_reply_markup(item_keyboard(item, new_fb))


def _button_checked(message: Any, data: str | None) -> bool:
    markup = getattr(message, "reply_markup", None)
    if markup is None:
        return False
    for row in markup.inline_keyboard:
        for btn in row:
            if btn.callback_data == data:
                return btn.text.startswith(CHECK)
    return False


async def _cb_city(update: Update, context: ContextTypes.DEFAULT_TYPE, cb: Callback) -> None:
    db, settings, _ = _deps(context)
    query = update.callback_query
    assert query is not None
    chat_id = _chat_id(update)
    provinces = _resolver(context).provinces
    page = int(context.user_data.get("city_page", 0))  # type: ignore[union-attr]

    if cb.action == "done":
        user, _ = await ensure_user(db, settings, chat_id)
        await query.answer()
        cities = ", ".join(user.cities) or "tüm şehirler"
        remote = " + uzaktan" if user.include_remote else ""
        await query.edit_message_text(f"📍 Şehirler kaydedildi: {esc(cities)}{remote}")
        if context.user_data.get("wizard"):  # type: ignore[union-attr]
            await _reply(update, "<b>2/3 · Türler</b>: neleri almak istersin?",
                         types_keyboard(user.types))  # fmt: skip
        return

    if cb.action == "p":
        page = int(cb.value)
        context.user_data["city_page"] = page  # type: ignore[index]
        user, _ = await ensure_user(db, settings, chat_id)
    elif cb.action == "remote":
        user, _ = await ensure_user(db, settings, chat_id)
        user = await update_user(db, settings, chat_id, include_remote=not user.include_remote)
    else:  # "t"
        index = int(cb.value)
        if not 0 <= index < len(provinces):
            await query.answer()
            return
        user = await toggle_city(db, settings, chat_id, provinces[index])
    await query.answer()
    await query.edit_message_reply_markup(
        city_keyboard(provinces, user.cities, user.include_remote, page)
    )


async def _cb_type(update: Update, context: ContextTypes.DEFAULT_TYPE, cb: Callback) -> None:
    db, settings, _ = _deps(context)
    query = update.callback_query
    assert query is not None
    chat_id = _chat_id(update)
    if cb.action == "done":
        user, _ = await ensure_user(db, settings, chat_id)
        await query.answer()
        names = ", ".join(TYPE_NAMES[t] for t in user.types if t in TYPE_NAMES)
        if not names:
            await query.edit_message_text(
                "⚠️ Hiçbir tür seçili değil; bildirim gelmeyecek. /tur ile açabilirsin."
            )
        else:
            await query.edit_message_text(f"📬 Bildirim türleri: {esc(names)}")
        if context.user_data.get("wizard"):  # type: ignore[union-attr]
            await _reply(update, "<b>3/3 · Mod</b>: bildirimler nasıl gelsin?",
                         mode_keyboard(user.mode))  # fmt: skip
        return
    user = await toggle_type(db, settings, chat_id, ItemType(cb.value))
    await query.answer()
    await query.edit_message_reply_markup(types_keyboard(user.types))


async def _cb_mode(update: Update, context: ContextTypes.DEFAULT_TYPE, cb: Callback) -> None:
    db, settings, _ = _deps(context)
    query = update.callback_query
    assert query is not None
    user = await update_user(db, settings, _chat_id(update), mode=NotifyMode(cb.action))
    await query.answer()
    await query.edit_message_text(mode_confirmation(user), parse_mode=ParseMode.HTML)
    if context.user_data.pop("wizard", False):  # type: ignore[union-attr]
        await _reply(
            update,
            "🎉 Kurulum tamam! Yeni ilanlar bulundukça haber vereceğim.\n\n"
            + format_prefs(user)
            + "\n\nTüm komutlar için /yardim",
        )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Bot işleyicisinde hata", exc_info=context.error)

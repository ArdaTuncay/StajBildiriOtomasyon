"""Telegram mesaj şablonları (parse_mode=HTML).

Kaynaklardan gelen TÜM metinler güvenilmezdir → `esc()` ile kaçışlanır.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from stajbot.models import Item, ItemType, UserPrefs, WorkMode

TELEGRAM_LIMIT = 4096
SAFE_LIMIT = 3800
MAX_TAGS_SHOWN = 5

MONTHS = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]  # fmt: skip
WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]

TYPE_LABELS = {
    ItemType.INTERNSHIP: ("🎓", "STAJ"),
    ItemType.EVENT: ("📢", "ETKİNLİK"),
    ItemType.NEWS: ("📰", "HABER"),
    ItemType.IRRELEVANT: ("•", "DİĞER"),
}
TYPE_NAMES = {
    ItemType.INTERNSHIP: "Staj ilanları",
    ItemType.EVENT: "Etkinlikler",
    ItemType.NEWS: "Haberler",
}
WORK_MODE_LABELS = {
    WorkMode.REMOTE: "Uzaktan",
    WorkMode.HYBRID: "Hibrit",
    WorkMode.ONSITE: "Ofisten",
}
SOURCE_NAMES = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "youthall": "Youthall",
    "kariyernet": "Kariyer.net",
    "toptalent": "Toptalent",
    "anbean": "Anbean",
    "kariyerkapisi": "Kariyer Kapısı",
    "coderspace": "Coderspace",
    "techcareer": "Techcareer",
    "kommunity": "Kommunity",
    "meetup": "Meetup",
    "gdg": "GDG",
    "devpost": "Devpost",
    "rss": "RSS",
    "gmail_alerts": "E-posta alarmı",
}


def esc(text: str | None) -> str:
    return escape(text or "", quote=False)


def source_name(source: str) -> str:
    base = source.split(":", 1)[0]
    return SOURCE_NAMES.get(base, base)


def format_date(dt: datetime, tz: ZoneInfo, *, with_time: bool = False) -> str:
    local = dt.astimezone(tz)
    text = f"{local.day} {MONTHS[local.month - 1]} {local.year}"
    if with_time:
        text += f" {WEEKDAYS[local.weekday()]} {local:%H:%M}"
    return text


def days_left(deadline: datetime, now: datetime, tz: ZoneInfo) -> int:
    return (deadline.astimezone(tz).date() - now.astimezone(tz).date()).days


def _days_text(n: int) -> str:
    if n < 0:
        return "süresi geçti"
    if n == 0:
        return "bugün son gün!"
    if n == 1:
        return "yarın son gün!"
    return f"{n} gün kaldı"


def location_line(item: Item) -> str:
    parts: list[str] = []
    if item.cities:
        parts.append(", ".join(item.cities))
    mode = WORK_MODE_LABELS.get(item.work_mode)
    if mode:
        parts.append(f"({mode})" if parts else mode)
    return " ".join(parts) or "Konum belirtilmemiş"


def format_item(item: Item, now: datetime, tz: ZoneInfo) -> str:
    emoji, label = TYPE_LABELS[item.type]
    lines = [f"{emoji} <b>{label}</b> · {esc(location_line(item))}"]

    title = f"<b>{esc(item.title)}</b>"
    if item.company:
        title += f" — {esc(item.company)}"
    lines.append(title)

    if item.type is ItemType.EVENT and item.event_start:
        lines.append(f"🗓 {format_date(item.event_start, tz, with_time=True)}")
    if item.deadline:
        n = days_left(item.deadline, now, tz)
        lines.append(f"📅 Son başvuru: {format_date(item.deadline, tz)} ({_days_text(n)})")

    tags: list[str] = []
    if item.is_mandatory_internship:
        tags.append("zorunlu staj ✓")
    if item.is_long_term:
        tags.append("uzun dönem / part-time ✓")
    if item.tags:
        tags.append(", ".join(item.tags[:MAX_TAGS_SHOWN]))
    if tags:
        lines.append(f"🏷 {esc(' · '.join(tags))}")

    sources = list(dict.fromkeys(source_name(s) for s in item.sources))
    lines.append(f"🔗 Kaynak: {esc(', '.join(sources))}")
    return "\n".join(lines)


def format_digest_line(item: Item, now: datetime, tz: ZoneInfo) -> str:
    emoji, _ = TYPE_LABELS[item.type]
    line = f'{emoji} <a href="{escape(item.url, quote=True)}">{esc(item.title)}</a>'
    if item.company:
        line += f" — {esc(item.company)}"
    line += f" · {esc(location_line(item))}"
    if item.deadline:
        line += f" · ⏳ {_days_text(days_left(item.deadline, now, tz))}"
    return line


def format_digest(
    items: Sequence[Item], now: datetime, tz: ZoneInfo, *, title: str, more_hint: str = ""
) -> list[str]:
    """Özet mesajı; Telegram sınırını aşarsa birden fazla mesaja böler."""
    header = f"<b>{esc(title)}</b> ({len(items)})\n"
    messages: list[str] = []
    current = header
    for item in items:
        line = format_digest_line(item, now, tz) + "\n"
        if len(current) + len(line) > SAFE_LIMIT:
            messages.append(current.rstrip())
            current = ""
        current += line
    if more_hint:
        if len(current) + len(more_hint) + 1 > SAFE_LIMIT:
            messages.append(current.rstrip())
            current = ""
        current += f"\n{more_hint}"
    if current.strip():
        messages.append(current.rstrip())
    return messages


DIGEST_TYPE_ORDER = (ItemType.INTERNSHIP, ItemType.EVENT, ItemType.NEWS, ItemType.IRRELEVANT)


def format_digest_by_type(
    items: Sequence[Item],
    now: datetime,
    tz: ZoneInfo,
    *,
    title: str,
    limit_per_type: int | None = None,
) -> list[str]:
    """Her tür (staj, etkinlik, haber) ayrı mesajda; tür içinde gelen sıra korunur."""
    messages: list[str] = []
    for item_type in DIGEST_TYPE_ORDER:
        group = [i for i in items if i.type is item_type]
        if not group:
            continue
        shown = group[:limit_per_type] if limit_per_type else group
        hint = f"… ve {len(group) - len(shown)} tane daha." if len(shown) < len(group) else ""
        emoji, _ = TYPE_LABELS[item_type]
        name = TYPE_NAMES.get(item_type, "Diğer")
        messages += format_digest(shown, now, tz, title=f"{title} · {emoji} {name}", more_hint=hint)
    return messages


def format_reminder(item: Item, now: datetime, tz: ZoneInfo) -> str:
    n = days_left(item.deadline, now, tz) if item.deadline else None
    when = _days_text(n) if n is not None else ""
    return f"⏰ <b>Hatırlatma</b> · {esc(when)}\n\n" + format_item(item, now, tz)


def format_prefs(user: UserPrefs) -> str:
    cities = ", ".join(user.cities) if user.cities else "Tüm şehirler"
    remote = "evet" if user.include_remote else "hayır"
    types = ", ".join(TYPE_NAMES[t] for t in user.types if t in TYPE_NAMES) or "hiçbiri"
    mode = {
        "instant": "Anlık",
        "daily": f"Günlük özet ({user.digest_hour:02d}:00)",
        "weekly": f"Haftalık özet (Pazartesi {user.digest_hour:02d}:00)",
    }[user.mode.value]
    quiet = (
        f"{user.quiet_start:02d}:00–{user.quiet_end:02d}:00"
        if user.quiet_start is not None and user.quiet_end is not None
        else "kapalı"
    )
    lines = [
        "<b>Ayarların</b>",
        f"📍 Şehirler: {esc(cities)} · Uzaktan: {remote}",
        f"📬 Bildirim türleri: {esc(types)}",
        f"⏱ Mod: {esc(mode)}",
        f"🌙 Sessiz saatler: {quiet}",
        f"➕ Aranan kelimeler: {esc(', '.join(user.include_keywords) or '-')}",
        f"➖ Hariç kelimeler: {esc(', '.join(user.exclude_keywords) or '-')}",
        f"📊 Puan eşiği: {user.score_threshold:.0f}",
        f"Durum: {'✅ aktif' if user.is_active else '⏸ durduruldu'}",
    ]
    return "\n".join(lines)

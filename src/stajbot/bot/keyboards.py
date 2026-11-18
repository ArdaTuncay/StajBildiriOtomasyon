"""Inline klavyeler ve callback_data biçimi.

callback_data (Telegram sınırı 64 bayt):
    fb:<saved|applied|dismissed>:<item_id>    ilan geri bildirimi
    city:t:<il_index>  city:p:<sayfa>  city:remote  city:done
    type:t:<internship|event|news>  type:done
    mode:<instant|daily|weekly>
    noop                                      tıklanınca bir şey yapmayan etiket butonu

`il_index`, `LocationResolver.provinces` listesindeki sıradır.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from stajbot.bot.formatting import TYPE_NAMES
from stajbot.models import Feedback, Item, ItemType, NotifyMode
from stajbot.pipeline.normalize import tr_fold

CALLBACK_LIMIT = 64
POPULAR_CITIES = ["İstanbul", "Ankara", "İzmir", "Kocaeli", "Bursa", "Antalya", "Eskişehir"]
CITY_PAGE_SIZE = 18
CITY_COLUMNS = 3
CHECK = "✓ "

FEEDBACK_LABELS = {
    Feedback.SAVED: "⭐ Kaydet",
    Feedback.APPLIED: "✅ Başvurdum",
    Feedback.DISMISSED: "🚫 İlgilenmiyorum",
}
SELECTABLE_TYPES = [ItemType.INTERNSHIP, ItemType.EVENT, ItemType.NEWS]
MODE_LABELS = {
    NotifyMode.INSTANT: "⚡ Anlık",
    NotifyMode.DAILY: "📅 Günlük özet",
    NotifyMode.WEEKLY: "🗓 Haftalık özet",
}


def _button(text: str, data: str) -> InlineKeyboardButton:
    if len(data.encode()) > CALLBACK_LIMIT:
        raise ValueError(f"callback_data 64 baytı aşıyor: {data!r}")
    return InlineKeyboardButton(text, callback_data=data)


# ------------------------------------------------------------------ ilan


def item_keyboard(item: Item, feedback: Feedback | None = None) -> InlineKeyboardMarkup:
    if item.id is None:
        raise ValueError("Kaydedilmemiş item için klavye oluşturulamaz")
    fb_buttons = [
        _button((CHECK if fb is feedback else "") + label, f"fb:{fb.value}:{item.id}")
        for fb, label in FEEDBACK_LABELS.items()
    ]
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🔗 İlana Git", url=item.url)],
            fb_buttons[:2],
            fb_buttons[2:],
        ]
    )


# ----------------------------------------------------------------- şehir


def other_provinces(provinces: Sequence[str]) -> list[str]:
    popular = {tr_fold(c) for c in POPULAR_CITIES}
    return [p for p in provinces if tr_fold(p) not in popular]


def city_page_count(provinces: Sequence[str]) -> int:
    n = len(other_provinces(provinces))
    return max(1, -(-n // CITY_PAGE_SIZE))


def city_keyboard(
    provinces: Sequence[str],
    selected: Collection[str],
    include_remote: bool,
    page: int = 0,
) -> InlineKeyboardMarkup:
    """Popüler şehirler üstte, diğer iller sayfalı. Seçili olanlar ✓ ile işaretli."""
    index = {p: i for i, p in enumerate(provinces)}
    chosen = {tr_fold(c) for c in selected}

    def city_btn(name: str) -> InlineKeyboardButton:
        mark = CHECK if tr_fold(name) in chosen else ""
        return _button(mark + name, f"city:t:{index[name]}")

    popular = [p for p in provinces if tr_fold(p) in {tr_fold(c) for c in POPULAR_CITIES}]
    rows: list[list[InlineKeyboardButton]] = _chunk([city_btn(p) for p in popular], CITY_COLUMNS)

    others = other_provinces(provinces)
    pages = city_page_count(provinces)
    page = min(max(page, 0), pages - 1)
    chunk = others[page * CITY_PAGE_SIZE : (page + 1) * CITY_PAGE_SIZE]
    rows.append([_button("— diğer iller —", "noop")])
    rows.extend(_chunk([city_btn(p) for p in chunk], CITY_COLUMNS))

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(_button("◀️", f"city:p:{page - 1}"))
    nav.append(_button(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        nav.append(_button("▶️", f"city:p:{page + 1}"))
    rows.append(nav)

    remote = (CHECK if include_remote else "") + "🏠 Uzaktan"
    rows.append([_button(remote, "city:remote"), _button("✅ Tamam", "city:done")])
    return InlineKeyboardMarkup(rows)


# ------------------------------------------------------------ tür / mod


def types_keyboard(selected: Collection[ItemType]) -> InlineKeyboardMarkup:
    rows = [
        [_button((CHECK if t in selected else "") + TYPE_NAMES[t], f"type:t:{t.value}")]
        for t in SELECTABLE_TYPES
    ]
    rows.append([_button("✅ Tamam", "type:done")])
    return InlineKeyboardMarkup(rows)


def mode_keyboard(current: NotifyMode | None = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [_button((CHECK if m is current else "") + label, f"mode:{m.value}")]
            for m, label in MODE_LABELS.items()
        ]
    )


# ------------------------------------------------------------ ayrıştırma


@dataclass(frozen=True)
class Callback:
    kind: str  # fb | city | type | mode | noop
    action: str = ""
    value: str = ""


def parse_callback(data: str | None) -> Callback | None:
    """callback_data'yı ayrıştırır; tanınmayan biçim için None döner."""
    if not data:
        return None
    parts = data.split(":")
    kind = parts[0]
    try:
        if kind == "noop" and len(parts) == 1:
            return Callback("noop")
        if kind == "fb" and len(parts) == 3:
            Feedback(parts[1])
            int(parts[2])
            return Callback("fb", parts[1], parts[2])
        if kind == "city":
            if len(parts) == 3 and parts[1] in ("t", "p"):
                int(parts[2])
                return Callback("city", parts[1], parts[2])
            if len(parts) == 2 and parts[1] in ("remote", "done"):
                return Callback("city", parts[1])
        if kind == "type":
            if len(parts) == 3 and parts[1] == "t" and ItemType(parts[2]) in SELECTABLE_TYPES:
                return Callback("type", "t", parts[2])
            if len(parts) == 2 and parts[1] == "done":
                return Callback("type", "done")
        if kind == "mode" and len(parts) == 2:
            NotifyMode(parts[1])
            return Callback("mode", parts[1])
    except ValueError:
        return None
    return None


def _chunk(buttons: list[InlineKeyboardButton], n: int) -> list[list[InlineKeyboardButton]]:
    return [buttons[i : i + n] for i in range(0, len(buttons), n)]

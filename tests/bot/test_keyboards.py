import pytest

from stajbot.bot.keyboards import (
    CALLBACK_LIMIT,
    POPULAR_CITIES,
    Callback,
    city_keyboard,
    city_page_count,
    item_keyboard,
    mode_keyboard,
    other_provinces,
    parse_callback,
    types_keyboard,
)
from stajbot.models import Feedback, ItemType, NotifyMode
from stajbot.pipeline.location import default_resolver

PROVINCES = default_resolver().provinces


def _all_buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


def _assert_callbacks_fit(markup):
    for b in _all_buttons(markup):
        if b.callback_data is not None:
            assert len(b.callback_data.encode()) <= CALLBACK_LIMIT


def test_item_keyboard_layout_and_check(make_item):
    item = make_item(id=987654321)
    markup = item_keyboard(item, Feedback.SAVED)
    buttons = _all_buttons(markup)
    assert buttons[0].url == item.url
    datas = [b.callback_data for b in buttons[1:]]
    assert datas == ["fb:saved:987654321", "fb:applied:987654321", "fb:dismissed:987654321"]
    assert buttons[1].text.startswith("✓ ")
    assert not buttons[2].text.startswith("✓ ")
    _assert_callbacks_fit(markup)


def test_item_keyboard_requires_id(make_item):
    with pytest.raises(ValueError):
        item_keyboard(make_item())


def test_provinces_are_81():
    assert len(PROVINCES) == 81
    assert all(c in PROVINCES for c in POPULAR_CITIES)


def test_city_keyboard_pages_cover_all_provinces():
    seen = set()
    for page in range(city_page_count(PROVINCES)):
        markup = city_keyboard(PROVINCES, [], include_remote=True, page=page)
        _assert_callbacks_fit(markup)
        for b in _all_buttons(markup):
            if b.callback_data and b.callback_data.startswith("city:t:"):
                seen.add(PROVINCES[int(b.callback_data.split(":")[2])])
    assert seen == set(PROVINCES)
    assert len(other_provinces(PROVINCES)) == 81 - len(POPULAR_CITIES)


def test_city_keyboard_marks_selected_and_remote():
    markup = city_keyboard(PROVINCES, ["istanbul", "Kütahya"], include_remote=True, page=2)
    texts = [b.text for b in _all_buttons(markup)]
    assert "✓ İstanbul" in texts
    assert "Ankara" in texts
    assert "✓ 🏠 Uzaktan" in texts
    assert any(b.callback_data == "city:done" for b in _all_buttons(markup))


def test_city_keyboard_nav_and_page_clamp():
    first = city_keyboard(PROVINCES, [], include_remote=False, page=-5)
    datas = [b.callback_data for b in _all_buttons(first)]
    assert "city:p:1" in datas and not any(d and d.startswith("city:p:-") for d in datas)
    last_page = city_page_count(PROVINCES) - 1
    last = city_keyboard(PROVINCES, [], include_remote=False, page=99)
    datas = [b.callback_data for b in _all_buttons(last)]
    assert f"city:p:{last_page - 1}" in datas
    assert f"city:p:{last_page + 1}" not in datas


def test_types_and_mode_keyboards():
    types = types_keyboard([ItemType.EVENT])
    texts = [b.text for b in _all_buttons(types)]
    assert "✓ Etkinlikler" in texts and "Staj ilanları" in texts
    mode = mode_keyboard(NotifyMode.DAILY)
    datas = [b.callback_data for b in _all_buttons(mode)]
    assert datas == ["mode:instant", "mode:daily", "mode:weekly"]
    assert _all_buttons(mode)[1].text.startswith("✓ ")


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("fb:saved:12", Callback("fb", "saved", "12")),
        ("city:t:5", Callback("city", "t", "5")),
        ("city:p:2", Callback("city", "p", "2")),
        ("city:remote", Callback("city", "remote")),
        ("city:done", Callback("city", "done")),
        ("type:t:news", Callback("type", "t", "news")),
        ("type:done", Callback("type", "done")),
        ("mode:weekly", Callback("mode", "weekly")),
        ("noop", Callback("noop")),
    ],
)
def test_parse_callback_valid(data, expected):
    assert parse_callback(data) == expected


@pytest.mark.parametrize(
    "data",
    [None, "", "fb:liked:1", "fb:saved:x", "city:t:abc", "city:x", "type:t:irrelevant",
     "mode:hourly", "bilinmeyen:1", "fb:saved"],
)  # fmt: skip
def test_parse_callback_invalid(data):
    assert parse_callback(data) is None

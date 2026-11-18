import pytest

from stajbot.pipeline.normalize import (
    canonical_url,
    clean_text,
    find_keywords,
    has_keyword,
    keyword_pattern,
    tr_fold,
    tr_lower,
    url_host,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("İSTANBUL", "istanbul"),
        ("ISPARTA", "ısparta"),
        ("Iğdır", "ığdır"),
        ("Çağrı ŞİMŞEK", "çağrı şimşek"),
    ],
)
def test_tr_lower(text, expected):
    assert tr_lower(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("İSTANBUL / Kadıköy", "istanbul kadikoy"),
        ("ISTANBUL", "istanbul"),
        ("Istanbul, Turkey", "istanbul turkey"),
        ("Yazılım Geliştirme Stajyeri (Zorunlu)", "yazilim gelistirme stajyeri zorunlu"),
        ("Back-End Developer", "back end developer"),
        ("Ar-Ge   Mühendisi", "ar ge muhendisi"),
        ("café naïve", "cafe naive"),
        ("", ""),
    ],
)
def test_tr_fold(text, expected):
    assert tr_fold(text) == expected


def test_clean_text_strips_html_and_entities():
    html = "<div><p>Python &amp; Django</p><script>alert(1)</script><br/>  bilgisi</div>"
    assert clean_text(html) == "Python & Django bilgisi"
    assert clean_text("  düz   metin \n") == "düz metin"
    assert clean_text("") is None
    assert clean_text(None) is None
    assert clean_text("a < b ve c > d") == "a < b ve c > d"  # etiket değil
    # kaçışlı HTML (Greenhouse)
    assert clean_text("&lt;p&gt;Python &amp;amp; Go&lt;/p&gt;") == "Python & Go"


def test_canonical_url_drops_tracking():
    url = "HTTPS://Www.Example.com/ilan/42?utm_source=x&id=7&fbclid=abc&UTM_medium=y#apply"
    assert canonical_url(url) == "https://www.example.com/ilan/42?id=7"
    assert canonical_url("https://example.com") == "https://example.com/"


def test_url_host():
    assert url_host("https://www.kariyer.net/is-ilani/1") == "kariyer.net"


def test_keyword_pattern_prefix_and_whole_word():
    p = keyword_pattern(["staj*", "intern", "back end"])
    assert has_keyword(p, tr_fold("Yazılım Stajyeri"))
    assert has_keyword(p, tr_fold("Summer Intern"))
    assert has_keyword(p, tr_fold("Back-End Developer"))
    assert not has_keyword(p, tr_fold("International Sales"))
    assert not has_keyword(p, tr_fold("Internal Audit"))
    assert not has_keyword(p, tr_fold("Backend"))  # "back end" iki kelime


def test_keyword_pattern_regex_and_empty():
    p = keyword_pattern([r"re:haftada\s+[1-4]\s+gun"])
    assert has_keyword(p, tr_fold("Haftada 3 gün çalışabilecek"))
    assert not has_keyword(p, tr_fold("Haftada 5 gün"))
    assert keyword_pattern([]) is None
    assert not has_keyword(None, "x")


def test_find_keywords_unique_in_order():
    p = keyword_pattern(["python", "django", "react"])
    assert find_keywords(p, "python django python react") == ["python", "django", "react"]

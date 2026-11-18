"""Metin ve URL normalizasyonu.

Türkçe metin karşılaştırırken `str.lower()` KULLANMA: "İ".lower() → "i̇" (noktalı), "I".lower() → "i"
(Türkçede "ı" olmalı). Bunun yerine `tr_lower()` / `tr_fold()` kullan.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from selectolax.lexbor import LexborHTMLParser

_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_FOLD = str.maketrans(
    {"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"}
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_WS = re.compile(r"\s+")
_TAG_HINT = re.compile(r"<[a-zA-Z/!][^>]*>")

_TRACKING_PARAMS = frozenset(
    {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "trk", "trackingid", "refid"}
)


def tr_lower(text: str) -> str:
    """Türkçe kurallarıyla küçük harf: I → ı, İ → i."""
    return text.translate(_TR_LOWER).lower()


def tr_fold(text: str) -> str:
    """Karşılaştırma anahtarı: Türkçe-duyarlı küçük harf, aksansız, yalnızca [a-z0-9 ].

    "İSTANBUL / Kadıköy" → "istanbul kadikoy", "ISTANBUL" → "istanbul"
    """
    s = tr_lower(text).translate(_FOLD)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return _NON_ALNUM.sub(" ", s).strip()


def clean_text(text: str | None) -> str | None:
    """HTML etiketlerini ve entity'leri temizler, boşlukları tekleştirir."""
    if not text:
        return None
    # Bazı API'ler (ör. Greenhouse) HTML'i kaçışlı gönderir: "&lt;p&gt;..." → önce çöz
    if "&lt;" in text and not _TAG_HINT.search(text):
        text = html.unescape(text)
    if _TAG_HINT.search(text):
        tree = LexborHTMLParser(text)
        for node in tree.css("script, style, noscript"):
            node.decompose()
        text = tree.text(separator=" ")
    text = _WS.sub(" ", html.unescape(text)).strip()
    return text or None


def canonical_url(url: str) -> str:
    """İzleme parametrelerini (utm_*, fbclid ...) ve #fragment'ı atar."""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(query), "")
    )


def url_host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host.removeprefix("www.")


def keyword_pattern(keywords: Iterable[str]) -> re.Pattern[str] | None:
    """Anahtar kelime listesinden, `tr_fold` edilmiş metinde arama yapan regex üretir.

    - "staj*"  → önek eşleşmesi (staj, stajyer, stajyeri ...)
    - "intern" → tam kelime (international EŞLEŞMEZ)
    - "re:..." → ham regex
    """
    return _keyword_pattern_cached(tuple(keywords))


@lru_cache(maxsize=512)
def _keyword_pattern_cached(keywords: tuple[str, ...]) -> re.Pattern[str] | None:
    parts: list[str] = []
    for kw in keywords:
        kw = kw.strip()
        if not kw:
            continue
        if kw.startswith("re:"):
            parts.append(kw[3:])
            continue
        prefix = kw.endswith("*")
        folded = tr_fold(kw.rstrip("*"))
        if not folded:
            continue
        body = r"\s+".join(re.escape(w) for w in folded.split())
        parts.append(body + (r"[a-z0-9]*" if prefix else ""))
    if not parts:
        return None
    # uzun kalıplar önce denensin
    parts.sort(key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])")


def find_keywords(pattern: re.Pattern[str] | None, folded_text: str) -> list[str]:
    """Eşleşen ifadeleri (tekrarsız, sırayla) döner."""
    if pattern is None or not folded_text:
        return []
    seen: dict[str, None] = {}
    for m in pattern.finditer(folded_text):
        seen.setdefault(m.group(0), None)
    return list(seen)


def has_keyword(pattern: re.Pattern[str] | None, folded_text: str) -> bool:
    return bool(pattern and folded_text and pattern.search(folded_text))

"""İş alarmı e-postalarını ayrıştırıcılar (gmail_alerts.py kullanır).

Yaklaşım: E-postadaki bağlantılar taranır; bilinen ilan adresi kalıplarına uyanlar ilan sayılır.
Başlık, bağlantının metninden (ya da "Başvur/Apply" gibi genel bir metinse içinde bulunduğu
bloğun ilk satırından) alınır; aynı bloktaki sonraki satırlar şirket ve konumdur.

- Takip (tracking) bağlantıları: Hedef adres sorgu dizesinde URL-kodlu duruyorsa çözülür
  (ör. ...?url=https%3A%2F%2Fwww.kariyer.net%2Fis-ilani%2F...). Takip sunucusuna istek
  ATILMAZ; hedefi gizli bağlantılar atlanır.
- Gönderen tanınmazsa (ör. kişisel hesaptan yönlendirilmiş e-posta) tüm kurallar denenir.
- ⚠️ Kalıplar, sitelerin herkese açık ilan adreslerine göre yazıldı (2026-11-18). Gerçek alarm
  e-postaları geldikçe örnekleri tests/fixtures/news/ altına eklenip kurallar iyileştirilmeli.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage, Message
from email.utils import parseaddr, parsedate_to_datetime
from html import unescape
from urllib.parse import unquote

from selectolax.lexbor import LexborHTMLParser, LexborNode

from stajbot.collectors.jobboards.common import squash
from stajbot.models import RawItem
from stajbot.pipeline.normalize import tr_fold

GENERIC_LINK_TEXTS = {
    "basvur", "hemen basvur", "basvuru yap", "apply", "apply now", "easy apply", "view job",
    "view", "see job", "ilani gor", "ilana git", "ilani incele", "incele", "detay", "detaylar",
    "goruntule", "ilani goruntule", "daha fazla", "devamini oku", "see more", "more",
}  # fmt: skip
MAX_BLOCK_LINES = 6
_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"')]+")


@dataclass(frozen=True)
class SenderRule:
    name: str  # kaynak adı: "gmail_alerts:<name>"
    domains: tuple[str, ...]
    pattern: re.Pattern[str]
    canonical: str  # pattern gruplarıyla doldurulur

    def find(self, url: str) -> str | None:
        """URL (veya içine gömülü hedef) ilan adresiyse kanonik halini döner."""
        for candidate in (url, unquote(url), unquote(unquote(url))):
            m = self.pattern.search(candidate)
            if m:
                return self.canonical.format(*m.groups())
        return None


RULES: tuple[SenderRule, ...] = (
    SenderRule(
        "linkedin",
        ("linkedin.com",),
        re.compile(r"https?://(?:[a-z]+\.)?linkedin\.com/(?:comm/)?jobs/view/(\d+)"),
        "https://www.linkedin.com/jobs/view/{}/",
    ),
    SenderRule(
        "kariyernet",
        ("kariyer.net",),
        re.compile(r"https?://(?:www\.)?kariyer\.net/is-ilani/([a-z0-9-]+-\d+)"),
        "https://www.kariyer.net/is-ilani/{}",
    ),
    SenderRule(
        "youthall",
        ("youthall.com",),
        re.compile(r"https?://(?:www\.)?youthall\.com/(?:tr|en)/([^/?#\s]+)/([^/?#\s]+_\d+)"),
        "https://www.youthall.com/tr/{}/{}/",
    ),
    SenderRule(
        "indeed",
        ("indeed.com", "indeed.com.tr"),
        re.compile(
            r"https?://(?:[a-z]+\.)?indeed\.com(?:\.tr)?/(?:viewjob|rc/clk|pagead/clk)\?\S*?\bjk=([0-9a-f]+)"
        ),
        "https://tr.indeed.com/viewjob?jk={}",
    ),
)


def rules_for(sender: str) -> tuple[SenderRule, ...]:
    domain = parseaddr(sender)[1].rsplit("@", 1)[-1].lower()
    matched = tuple(
        r for r in RULES if any(domain == d or domain.endswith("." + d) for d in r.domains)
    )
    return matched or RULES


def _body(msg: Message) -> tuple[str | None, str | None]:
    html = text = None
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        ctype = part.get_content_type()
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            decoded = payload.decode(charset, errors="replace")
        except LookupError:
            decoded = payload.decode("utf-8", errors="replace")
        if ctype == "text/html" and html is None:
            html = decoded
        elif ctype == "text/plain" and text is None:
            text = decoded
    return html, text


def _is_generic(text: str) -> bool:
    return not text or tr_fold(text) in GENERIC_LINK_TEXTS or len(text) < 3


def _block_lines(node: LexborNode, title: str) -> list[str]:
    """Bağlantının içinde bulunduğu en küçük anlamlı bloğun satırları."""
    current = node
    for _ in range(6):
        parent = current.parent
        if parent is None:
            break
        lines = [squash(x) for x in parent.text(separator="\n").split("\n")]
        lines = [x for x in lines if x and not _is_generic(x)]
        if len(lines) > MAX_BLOCK_LINES:
            break
        current = parent
        if len(lines) >= 2 and (not title or title in lines):
            return lines
    return []


@dataclass
class _Found:
    url: str
    rule: SenderRule
    title: str = ""
    company: str | None = None
    location: str | None = None


def _from_html(html: str, rules: Iterable[SenderRule]) -> list[_Found]:
    found: dict[str, _Found] = {}
    for a in LexborHTMLParser(html).css("a[href]"):
        href = unescape(a.attributes.get("href") or "")
        for rule in rules:
            url = rule.find(href)
            if url is None:
                continue
            text = squash(a.text())
            item = found.setdefault(url, _Found(url=url, rule=rule))
            if not _is_generic(text) and len(text) > len(item.title):
                item.title = text
            if item.company is None:
                lines = _block_lines(a, item.title)
                if lines:
                    if not item.title:
                        item.title = lines[0]
                    rest = [x for x in lines if x != item.title]
                    if rest:
                        first = rest[0]
                        if " · " in first:  # "Şirket · Şehir"
                            item.company, item.location = (s.strip() for s in first.split(" · ", 1))
                        else:
                            item.company = first
                            item.location = rest[1] if len(rest) > 1 else None
            break
    return [f for f in found.values() if f.title]


def _from_text(text: str, rules: Iterable[SenderRule]) -> list[_Found]:
    found: dict[str, _Found] = {}
    lines = [squash(x) for x in text.splitlines()]
    for i, line in enumerate(lines):
        for raw_url in _URL_IN_TEXT.findall(line):
            for rule in rules:
                url = rule.find(raw_url)
                if url is None or url in found:
                    continue
                before = line.replace(raw_url, "").strip(" :-–|")
                prev = [x for x in lines[max(0, i - 3) : i] if x and not _URL_IN_TEXT.search(x)]
                title = before if not _is_generic(before) else (prev[0] if prev else "")
                if title:
                    company = prev[1] if len(prev) > 1 and prev[0] == title else None
                    found[url] = _Found(url=url, rule=rule, title=title, company=company)
                break
    return list(found.values())


def message_date(msg: Message) -> datetime | None:
    try:
        dt = parsedate_to_datetime(msg.get("Date", ""))
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def parse_alert_email(msg: EmailMessage | Message) -> list[RawItem]:
    rules = rules_for(str(msg.get("From", "")))
    html, text = _body(msg)
    found = _from_html(html, rules) if html else []
    if not found and text:
        found = _from_text(text, rules)
    posted = message_date(msg)
    subject = squash(str(msg.get("Subject", "")))
    items: list[RawItem] = []
    for f in found:
        items.append(
            RawItem(
                source=f"gmail_alerts:{f.rule.name}",
                external_id=f.url,
                url=f.url,
                title=f.title,
                company=f.company or None,
                location_text=f.location or None,
                posted_at=posted,
                raw={"subject": subject},
            )
        )
    return items

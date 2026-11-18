"""anbean KAMPÜS staj ilanları toplayıcısı.

Kaynak notu (kontrol: 2026-11-18)
- Adres: https://anbeankampus.co (anbean.com.tr artık bir oyun stüdyosu, anbean.co bir ajans).
- Yöntem: HTML. GET https://anbeankampus.co/ilanlar/staj-ilanlari/?page=N, kartlar
  `.joblistings-jobItem`. Sıralama son başvuru tarihine göre yeniden eskiye; içinde hiç açık
  ilan olmayan ilk sayfada durulur (sezon dışında tüm sayfalar "Başvurular Tamamlandı").
- robots.txt: /ilanlar/ serbest (/panel, /accounts/*, */api/... vb. kapalı).
- Kullanıcı sözleşmesi (/kullanicisozlesmesi): bot/scraping yasağı yok; genel madde var
  ("Site dahilindeki ... verilerin kopyalanması, dağıtılması, işlenmesi ... yasaktır") →
  "gri" site: yalnızca başlık, şirket, tür etiketi, son başvuru ve link alınır; kartın alt
  başlığı (tanıtım metni) alınmaz.
- Kartta şehir yok (pipeline başlıktan bulmaya çalışır; bulamazsa şehri bilinmeyen sayılır).
- Son başvuru yılsız gelir ("13 Kasım") → açık ilanlarda gelecekteki ilk tarih kabul edilir.
"""

from __future__ import annotations

from selectolax.lexbor import LexborHTMLParser, LexborNode

from stajbot.collectors.base import register_collector
from stajbot.collectors.jobboards.common import (
    JobBoardCollector,
    StructureError,
    parse_tr_date,
    squash,
)
from stajbot.models import ItemType, RawItem
from stajbot.pipeline.normalize import tr_fold

LIST_URL = "https://anbeankampus.co/ilanlar/{category}/?page={page}"
CLOSED_MARKERS = ("tamamlandi", "kapandi", "sona erdi", "suresi doldu")


@register_collector
class AnbeanCollector(JobBoardCollector):
    name = "anbean"
    base_url = "https://anbeankampus.co/"
    default_interval_minutes = 360

    @property
    def max_pages(self) -> int:
        return int(self.options.get("max_pages", 3))

    async def fetch(self) -> list[RawItem]:
        categories = self.options.get("categories") or ["staj-ilanlari"]
        items: dict[str, RawItem] = {}
        for category in categories:
            for page in range(1, self.max_pages + 1):
                html = await self.http.get_text(LIST_URL.format(category=category, page=page))
                cards = parse_page(html, self)
                if cards is None:
                    if page == 1:
                        raise StructureError(f"anbean: {category} sayfasında ilan kartı yok")
                    break  # son sayfadan sonrası
                open_items = [c for c in cards if c is not None]
                for raw in open_items:
                    items.setdefault(raw.url, raw)
                if not open_items:
                    break
        return list(items.values())


def parse_page(html: str, collector: JobBoardCollector) -> list[RawItem | None] | None:
    """Sayfadaki kartlar (kapalı ilanlar için None). Hiç kart yoksa None."""
    cards = LexborHTMLParser(html).css(".joblistings-jobItem")
    if not cards:
        return None
    return [parse_card(card, collector) for card in cards]


def parse_card(card: LexborNode, collector: JobBoardCollector) -> RawItem | None:
    button = card.css_first("button")
    if button is not None and any(m in tr_fold(button.text()) for m in CLOSED_MARKERS):
        return None
    link = card.css_first("a[href]")
    heading = card.css_first("h6")
    if link is None or heading is None:
        return None
    title = squash(heading.attributes.get("title") or heading.text())
    if not title:
        return None

    labels = _labels(card)
    kind = labels.get("tur")
    logo = next(
        (img for img in card.css("img") if (img.attributes.get("alt") or "").endswith(" logo")),
        None,
    )
    company = squash((logo.attributes.get("alt") or "")[: -len(" logo")]) if logo else ""
    return RawItem(
        source="anbean",
        url=collector.absolute(link.attributes.get("href") or ""),
        title=title,
        company=company or None,
        # Tür etiketi sitenin kategori bilgisidir (ilan metni değil); uzun dönem tespiti için
        description=f"Tür: {kind}" if kind else None,
        deadline=parse_tr_date(labels.get("son basvuru")),
        hint_type=ItemType.INTERNSHIP,
        tags=[kind] if kind else [],
    )


def _labels(card: LexborNode) -> dict[str, str]:
    """`<div class="mini-eventCard-dateItem"><span>Tür</span><span>Staj</span></div>` → sözlük."""
    out: dict[str, str] = {}
    for item in card.css(".mini-eventCard-dateItem"):
        spans = [squash(s.text()) for s in item.css("span")]
        if len(spans) >= 2 and spans[0]:
            out[tr_fold(spans[0])] = spans[1]
    return out

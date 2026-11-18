"""Toptalent.co staj ilanları toplayıcısı.

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: HTML. İlk sayfa GET https://toptalent.co/is-ilanlari/staj-ilanlari (sunucuda
  oluşturulmuş kartlar). Sayfa doluysa sonraki sayfalar, sitenin kendi "daha fazla yükle"
  isteğiyle: POST https://toptalent.co/Job/SearchJob (JSON gövde → HTML parçası döner).
  Staj filtresi `PositionLevelIds`, staj sayfasındaki `_positionLevelIds` değişkeninden okunur.
- robots.txt: /is-ilanlari ve /Job/ serbest (yalnızca /Account/, /Areas/, */feed/ vb. kapalı).
- Kullanım şartları (/sartlar-ve-kosullar): bot/scraping yasağı yok; genel telif maddesi var
  ("içerikler izinsiz kopyalanamaz, çoğaltılamaz") → "gri" site: açıklama metni alınmaz.
- Kartta: başlık, şirket, şehir, "Son N Gün" (→ son başvuru tarihi). Yayın tarihi yok.
- 18 Kasım 2026: staj sayfasında 4 ilan (sayfa boyutu 9).
"""

from __future__ import annotations

import json
import re
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

from stajbot.collectors.base import register_collector
from stajbot.collectors.jobboards.common import (
    JobBoardCollector,
    StructureError,
    parse_tr_date,
    squash,
    trailing_id,
)
from stajbot.models import ItemType, RawItem

LIST_URL = "https://toptalent.co/is-ilanlari/staj-ilanlari"
SEARCH_URL = "https://toptalent.co/Job/SearchJob"
PAGE_SIZE = 9
DEFAULT_LEVEL_IDS = [3, 5, 6, 7, 8, 9, 10]
_LEVELS = re.compile(r"_positionLevelIds\s*=\s*(\[[\d,\s]*\])")
_JOB_HREF = re.compile(r"-\d{4,}/?$")


@register_collector
class ToptalentCollector(JobBoardCollector):
    name = "toptalent"
    base_url = "https://toptalent.co/"
    default_interval_minutes = 360

    async def fetch(self) -> list[RawItem]:
        html = await self.http.get_text(LIST_URL)
        if 'id="jobs"' not in html:
            raise StructureError("toptalent: ilan listesi (#jobs) sayfada bulunamadı")
        level_ids = parse_level_ids(html)
        items = parse_cards(html, self)
        page_items = items
        page = 1
        while len(page_items) >= PAGE_SIZE and page < self.max_pages:
            page += 1
            resp = await self.http.post(SEARCH_URL, json=search_body(page, level_ids))
            page_items = parse_cards(resp.text, self)
            items.extend(page_items)
        # aynı ilan iki sayfada görünürse tekilleştir
        return list({i.url: i for i in items}.values())


def parse_level_ids(html: str) -> list[int]:
    m = _LEVELS.search(html)
    if not m:
        return list(DEFAULT_LEVEL_IDS)
    ids = json.loads(m.group(1))
    return ids or list(DEFAULT_LEVEL_IDS)


def search_body(page: int, level_ids: list[int]) -> dict[str, Any]:
    return {
        "PageSize": PAGE_SIZE,
        "PageNumber": page,
        "IsCardView": False,
        "SearchKey": "",
        "DepartmentIds": [],
        "CityIds": [],
        "PositionLevelIds": level_ids,
        "OrderBy": "newests",
        "FilterTags": [],
    }


def parse_cards(html: str, collector: JobBoardCollector) -> list[RawItem]:
    tree = LexborHTMLParser(html)
    items: list[RawItem] = []
    for card in tree.css("a.position"):
        href = card.attributes.get("href") or ""
        title_node = card.css_first(".card-title")
        if not _JOB_HREF.search(href) or title_node is None:
            continue
        title = squash(title_node.text())
        company, city = _company_and_city(card.css_first("p.card-text"))
        badge = card.css_first(".badge-circle-orange")
        url = collector.absolute(href)
        if not title:
            continue
        items.append(
            RawItem(
                source="toptalent",
                external_id=trailing_id(url),
                url=url,
                title=title,
                company=company or None,
                location_text=city or None,
                deadline=parse_tr_date(badge.text() if badge else None),
                hint_type=ItemType.INTERNSHIP,
            )
        )
    return items


def _company_and_city(node: LexborNode | None) -> tuple[str, str]:
    if node is None:
        return "", ""
    span = node.css_first("span")
    city = squash(span.text()) if span else ""
    full = squash(node.text())
    company = full[: -len(city)].strip() if city and full.endswith(city) else full
    return company, city

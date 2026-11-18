"""Techcareer.net staj ilanları toplayıcısı (teknoloji odaklı iş ilanları).

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: Next.js sayfasının gömülü verisi. GET https://www.techcareer.net/jobs/stajyer?page=N
  → <script id="__NEXT_DATA__"> → props.pageProps.initialJobList {jobListItems, pagination}.
  HTML kartlarını ayrıştırmaya gerek yok; alanlar yapılandırılmış.
- ⚠️ `page` > pageCount olduğunda site hata yerine 1. sayfayı döndürüyor → pageCount'ta dur.
- robots.txt: /jobs serbest (yalnızca */clkn/*, */clkg/*, *?lpt=* kapalı). Site ayrıca
  sitemap-jobs.xml yayımlıyor.
- Hizmet sözleşmesi (/hizmet-sozlesmesi): bot, scraping veya kopyalama kısıtı yok.
- Not: İlanların bir kısmı Kariyer.net kaynaklı (logolar kariyer.net CDN'inden). Kariyer.net'in
  kendisi otomatik istekleri 403 ile engellediği için kullanılmıyor; Techcareer'in kendi şartları
  ve robots.txt'i izin veriyor.
- Listede yayın/son başvuru tarihi ve açıklama yok.
- 18 Kasım 2026: "stajyer" filtresinde 1 ilan, tüm ilanlarda 118.
"""

from __future__ import annotations

import json
import re
from typing import Any

from stajbot.collectors.base import register_collector
from stajbot.collectors.jobboards.common import JobBoardCollector, StructureError, squash
from stajbot.models import ItemType, RawItem

LIST_URL = "https://www.techcareer.net/jobs/{slug}?page={page}"
DETAIL_URL = "https://www.techcareer.net/jobs/detail/{slug}"
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


@register_collector
class TechcareerJobsCollector(JobBoardCollector):
    name = "techcareer_jobs"  # "techcareer" anahtarı etkinlik toplayıcısına (A4) ayrıldı
    base_url = "https://www.techcareer.net/"
    default_interval_minutes = 240

    async def fetch(self) -> list[RawItem]:
        slugs = self.options.get("filters") or ["stajyer"]
        items: dict[str, RawItem] = {}
        for slug in slugs:
            page, page_count = 1, 1
            while page <= min(page_count, self.max_pages):
                html = await self.http.get_text(LIST_URL.format(slug=slug, page=page))
                job_list = extract_job_list(html)
                page_count = int((job_list.get("pagination") or {}).get("pageCount") or 1)
                for job in job_list.get("jobListItems") or []:
                    raw = to_raw(job)
                    if raw is not None:
                        items.setdefault(raw.url, raw)
                page += 1
        return list(items.values())


def extract_job_list(html: str) -> dict[str, Any]:
    m = _NEXT_DATA.search(html)
    if not m:
        raise StructureError("techcareer: __NEXT_DATA__ bulunamadı")
    try:
        data = json.loads(m.group(1))
        job_list = data["props"]["pageProps"]["initialJobList"]
    except (ValueError, KeyError, TypeError) as exc:
        raise StructureError(f"techcareer: initialJobList okunamadı ({exc})") from exc
    if not isinstance(job_list, dict) or "jobListItems" not in job_list:
        raise StructureError("techcareer: initialJobList beklenen yapıda değil")
    return job_list


def to_raw(job: dict[str, Any]) -> RawItem | None:
    slug = job.get("slug")
    title = squash(job.get("title"))
    if not slug or not title or job.get("isDisabledJob"):
        return None
    owner = job.get("owner") or {}
    hidden = bool(job.get("isCompanyHidden") or owner.get("isCompanyHidden"))
    company = squash(job.get("hiddenCompanyInfo")) if hidden else squash(owner.get("name"))
    places = [squash(p) for p in job.get("workPlaces") or [] if p]
    location = squash(job.get("location"))
    location_text = " / ".join(x for x in [location, *places] if x) or None
    return RawItem(
        source="techcareer:jobs",
        external_id=str(job.get("id")) if job.get("id") is not None else None,
        url=DETAIL_URL.format(slug=slug),
        title=title,
        company=company or None,
        location_text=location_text,
        hint_type=ItemType.INTERNSHIP,
        tags=[squash(job.get("jobTitle"))] if job.get("jobTitle") else [],
        raw={"jobTitleId": job.get("jobTitleId"), "otherLocations": job.get("otherLocations")},
    )

"""Greenhouse Job Board API toplayıcısı.

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: resmî, herkese açık JSON API
  GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
- robots.txt: boards-api.greenhouse.io için erişime izin veriyor
- Açıklama (`content`) kaçışlı HTML olarak gelir (&lt;p&gt;); `clean_text` çözer.
- `application_deadline` alanı varsa son başvuru tarihi olarak kullanılır.
- Dikkat: slug'lar şirket adıyla aynı olmayabilir; "insider" = Business Insider,
  "peak" = Peak Physical Therapy çıktı. Her slug doğrulanarak eklenmeli (pano adı + konum).
"""

from __future__ import annotations

from stajbot.collectors.ats.common import (
    ATSCollector,
    CompanyEntry,
    from_iso,
    with_default_location,
)
from stajbot.collectors.base import register_collector
from stajbot.models import ItemType, RawItem
from stajbot.pipeline.normalize import clean_text

API = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"


@register_collector
class GreenhouseCollector(ATSCollector):
    name = "greenhouse"
    ats = "greenhouse"

    async def fetch_company(self, company: CompanyEntry) -> list[RawItem]:
        data = await self.http.get_json(API.format(slug=company.slug))
        items: list[RawItem] = []
        for job in data.get("jobs") or []:
            title = (job.get("title") or "").strip()
            location = (job.get("location") or {}).get("name")
            offices = [o.get("location") or o.get("name") for o in job.get("offices") or []]
            departments = [d.get("name") for d in job.get("departments") or [] if d.get("name")]
            metadata = [
                str(m["value"]) for m in job.get("metadata") or [] if m.get("value") is not None
            ]
            if not title or not job.get("absolute_url"):
                continue
            if not self.keep(company, [title, *departments, *metadata], [location, *offices]):
                continue
            items.append(
                RawItem(
                    source=f"greenhouse:{company.slug}",
                    external_id=str(job.get("id")),
                    url=job["absolute_url"],
                    title=title,
                    company=company.name,
                    location_text=with_default_location(location, company),
                    description=clean_text(job.get("content")),
                    posted_at=from_iso(job.get("first_published") or job.get("updated_at")),
                    deadline=from_iso(job.get("application_deadline")),
                    hint_type=ItemType.INTERNSHIP,
                    raw={"departments": departments, "offices": offices},
                )
            )
        return items

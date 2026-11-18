"""Lever Postings API toplayıcısı.

Kaynak notu (kontrol: 2026-11-18)
- Yöntem: resmî, herkese açık JSON API
  GET https://api.lever.co/v0/postings/{slug}?mode=json   (AB: api.eu.lever.co)
- robots.txt: api.lever.co ve api.eu.lever.co için erişime izin veriyor
- Yararlı alanlar: `country` (ISO kodu, "TR"), `workplaceType` (remote/hybrid/onsite),
  `categories.commitment` ("Intern", "Internship", "New Grad" ...).
- Bazı şirketler `categories.location` alanını yanlış dolduruyor (Peak Games: "Full-time");
  bu yüzden companies.yaml'da `default_location` verilebilir.
"""

from __future__ import annotations

from stajbot.collectors.ats.common import (
    ATSCollector,
    CompanyEntry,
    from_millis,
    is_turkey_location,
    looks_like_internship,
    with_default_location,
)
from stajbot.collectors.base import register_collector
from stajbot.models import ItemType, RawItem
from stajbot.pipeline.normalize import clean_text

HOSTS = {"global": "https://api.lever.co", "eu": "https://api.eu.lever.co"}
WORKPLACE_LABELS = {
    "remote": "Remote",
    "hybrid": "Hibrit",
    "onsite": "Ofisten",
    "on-site": "Ofisten",
}


@register_collector
class LeverCollector(ATSCollector):
    name = "lever"
    ats = "lever"

    async def fetch_company(self, company: CompanyEntry) -> list[RawItem]:
        host = HOSTS.get(company.region, HOSTS["global"])
        jobs = await self.http.get_json(f"{host}/v0/postings/{company.slug}?mode=json")
        if not isinstance(jobs, list):
            raise ValueError(f"beklenmeyen Lever yanıtı: {type(jobs).__name__}")

        items: list[RawItem] = []
        for job in jobs:
            cats = job.get("categories") or {}
            title = (job.get("text") or "").strip()
            url = job.get("hostedUrl")
            if not title or not url:
                continue
            commitment = cats.get("commitment")
            texts = [title, commitment, cats.get("team"), cats.get("department")]
            if not looks_like_internship(*texts):
                continue
            locations = [cats.get("location"), *(cats.get("allLocations") or [])]
            if not company.tr_only and not self._in_turkey(job.get("country"), locations):
                continue

            location = cats.get("location")
            workplace = WORKPLACE_LABELS.get((job.get("workplaceType") or "").lower())
            location_text = with_default_location(location, company)
            if workplace:
                location_text = f"{location_text} ({workplace})" if location_text else workplace

            items.append(
                RawItem(
                    source=f"lever:{company.slug}",
                    external_id=str(job.get("id")),
                    url=url,
                    title=title,
                    company=company.name,
                    location_text=location_text,
                    description=_description(job),
                    posted_at=from_millis(job.get("createdAt")),
                    hint_type=ItemType.INTERNSHIP,
                    tags=["new grad"] if commitment and "grad" in commitment.lower() else [],
                    raw={"commitment": commitment, "team": cats.get("team")},
                )
            )
        return items

    @staticmethod
    def _in_turkey(country: str | None, locations: list[str | None]) -> bool:
        if country:
            return country.upper() == "TR"
        return is_turkey_location(*locations)


def _description(job: dict) -> str | None:
    parts = [job.get("descriptionPlain") or ""]
    for block in job.get("lists") or []:
        parts.append(block.get("text") or "")
        parts.append(clean_text(block.get("content")) or "")
    parts.append(job.get("additionalPlain") or "")
    return clean_text(" ".join(p for p in parts if p))

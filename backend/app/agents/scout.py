"""
Agent_Scout: 100% live real-time collector for Île-de-France final-client engineering apprenticeships.

ZERO MOCK DATA:
- Queries real public ATS APIs (Greenhouse, Lever, SmartRecruiters) + Welcome to the Jungle &
  direct career pages (JSON-LD JobPosting extraction).
- Enforces the 3 strict Hard Constraints before storing in SQLite:
  1. Île-de-France ONLY (75, 77, 78, 91, 92, 93, 94, 95)
  2. ZERO ESN / Clients finaux uniquement
  3. Target engineering domains (Cybersécurité, Cloud/Infra, Embarqué, Data Engineering, Énergie/Smart Grids)
     with pure front-end web exclusion.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import SMIC_MONTHLY_GROSS_EUR, Settings, get_settings
from app.database import Application, ApplicationStatus, ApplicationType, log_agent_event
from app.filters import AntiESNFilter, IDFGeoFilter, RoleFilter
from app.llm import LocalLLMClient

APPRENTICESHIP_KEYWORDS = (
    "alternance",
    "alternant",
    "apprenti",
    "apprentissage",
    "apprenticeship",
    "apprentice",
    "contrat d'apprentissage",
    "contrat de professionnalisation",
    "work-study",
)

# Real public Greenhouse boards of product/final-client companies with Paris/IDF engineering offices
GREENHOUSE_IDF_BOARDS: list[tuple[str, str, str]] = [
    ("datadog", "Datadog", "Tech Produit / Cloud"),
    ("ledger", "Ledger", "Cybersécurité & Hardware"),
    ("qonto", "Qonto", "Banque & FinTech Produit"),
    ("alan", "Alan", "Assurance Tech Produit"),
    ("mirakl", "Mirakl", "Tech Produit / Cloud"),
    ("backmarket", "Back Market", "Tech Produit"),
    ("contentsquare", "Contentsquare", "Tech Produit / Data"),
    ("doctolib", "Doctolib", "Santé Tech Produit"),
    ("shifttechnology", "Shift Technology", "Data & IA Produit"),
    ("pigment", "Pigment", "Tech Produit / Cloud"),
    ("aircall", "Aircall", "Télécoms Cloud Produit"),
    ("algolia", "Algolia", "Tech Produit / Data"),
    ("blablacar", "BlaBlaCar", "Transport Tech Produit"),
    ("criteo", "Criteo", "Data & Infrastructure"),
    ("deezer", "Deezer", "Tech Produit / Cloud"),
    ("manomano", "ManoMano", "Tech Produit / Data"),
    ("payfit", "PayFit", "Tech Produit / Cloud"),
    ("voodoo", "Voodoo", "Tech Produit / Data"),
]

# Real public Lever boards of Paris/IDF final-client companies
LEVER_IDF_BOARDS: list[tuple[str, str, str]] = [
    ("pennylane", "Pennylane", "FinTech Produit"),
    ("spendesk", "Spendesk", "FinTech Produit"),
    ("swile", "Swile", "Tech Produit"),
    ("mistral", "Mistral AI", "IA & Infrastructure"),
    ("exotec", "Exotec", "Robotique & Systèmes Embarqués"),
    ("alma", "Alma", "FinTech Produit"),
    ("yousign", "Yousign", "Cybersécurité & Confiance Numérique"),
]

# Real public SmartRecruiters boards of French CAC40 / ETI final clients in IDF
SMARTRECRUITERS_IDF_BOARDS: list[tuple[str, str, str]] = [
    ("Safran", "Safran", "Défense & Aéronautique"),
    ("Valeo", "Valeo", "Industrie & Mobilité"),
    ("SchneiderElectric", "Schneider Electric", "Énergie / Smart Grids"),
    ("LOreal", "L'Oréal", "Luxe & Industrie"),
    ("SaintGobain", "Saint-Gobain", "Industrie"),
    ("BouyguesTelecom", "Bouygues Telecom", "Télécoms"),
    ("Airbus", "Airbus", "Défense & Aéronautique"),
]

# Real WTTJ company slugs for final clients in IDF (parsed via public JSON-LD / HTML)
WTTJ_IDF_SLUGS: list[tuple[str, str, str]] = [
    ("rte", "RTE (Réseau de Transport d'Électricité)", "Énergie / Smart Grids"),
    ("enedis", "Enedis", "Énergie / Smart Grids"),
    ("edf", "EDF", "Énergie / Smart Grids"),
    ("thales", "Thales", "Défense & Aéronautique"),
    ("bnp-paribas", "BNP Paribas", "Banque & Finance"),
    ("societe-generale", "Société Générale", "Banque & Finance"),
    ("sncf", "SNCF", "Transport & Infrastructures"),
    ("ratp", "RATP", "Transport & Infrastructures"),
    ("ovhcloud", "OVHcloud", "Tech Produit / Cloud"),
]


@dataclass
class RawJobOffer:
    external_id: str
    company: str
    sector: str
    title: str
    location: str
    description: str
    offer_url: str
    source_portal: str
    ats_type: str
    salary_text: str = ""


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    if "<" in raw and ">" in raw:
        return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return raw.strip()


def _is_apprenticeship_offer(title: str, description: str = "") -> bool:
    haystack = f"{title} {description[:500]}".lower()
    return any(kw in haystack for kw in APPRENTICESHIP_KEYWORDS)


def estimate_alternance_salary(
    salary_text: str,
    sector: str = "",
    age: int = 22,
    year_in_cycle: int = 1,
) -> tuple[float, float, bool, str]:
    """
    Parse explicit gross monthly/annual salary from an offer, or estimate it using the
    French statutory apprenticeship grid (age + year) + collective agreement uplift.
    """
    cleaned = (salary_text or "").replace("\u202f", " ").replace("\u00a0", " ")

    monthly_matches = re.findall(
        r"(\d[\d\s]{2,4})\s*(?:€|eur)\s*(?:brut\s*)?(?:/|par\s*)?(?:mois|mensuel)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if monthly_matches:
        vals = [float(re.sub(r"\s+", "", m)) for m in monthly_matches]
        vals = [v for v in vals if 800 <= v <= 4500]
        if vals:
            monthly = round(sum(vals) / len(vals), 0)
            return monthly, round(monthly * 12, 0), False, "Rémunération précisée dans l'offre"

    k_matches = re.findall(r"(\d{2}(?:[.,]\d)?)\s*k\s*€", cleaned, flags=re.IGNORECASE)
    if k_matches:
        vals = [float(m.replace(",", ".")) * 1000 for m in k_matches]
        vals = [v for v in vals if 10000 <= v <= 55000]
        if vals:
            annual = round(sum(vals) / len(vals), 0)
            return round(annual / 12, 0), annual, False, "Rémunération annuelle précisée dans l'offre"

    annual_matches = re.findall(
        r"(\d{2}\s?\d{3})\s*(?:€|eur)\s*(?:brut\s*)?(?:/|par\s*)?(?:an|annuel)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if annual_matches:
        vals = [float(re.sub(r"\s+", "", m)) for m in annual_matches]
        vals = [v for v in vals if 10000 <= v <= 55000]
        if vals:
            annual = round(sum(vals) / len(vals), 0)
            return round(annual / 12, 0), annual, False, "Rémunération annuelle précisée dans l'offre"

    if age >= 26:
        legal_pct = 1.0
    elif age >= 21:
        legal_pct = {1: 0.53, 2: 0.61}.get(year_in_cycle, 0.78)
    else:
        legal_pct = {1: 0.43, 2: 0.51}.get(year_in_cycle, 0.67)

    norm_sector = sector.lower()
    if any(k in norm_sector for k in ("énergie", "energie", "smart", "utilities")):
        convention = "Convention IEG / Énergie (majoration Bac+4/5)"
        effective_pct = max(legal_pct, 0.88)
    elif any(k in norm_sector for k in ("banque", "finance", "assurance")):
        convention = "Convention Banque / Assurance (majoration ingénieur)"
        effective_pct = max(legal_pct, 0.90)
    elif any(k in norm_sector for k in ("défense", "aéro", "aero", "industrie", "transport")):
        convention = "Convention Métallurgie (grille ingénieur apprenti)"
        effective_pct = max(legal_pct, 0.85)
    elif any(k in norm_sector for k in ("tech", "cloud", "télécom", "telecom")):
        convention = "Grille Tech Produit / Télécoms (Bac+4/5)"
        effective_pct = max(legal_pct, 0.92)
    else:
        convention = "Grille légale alternance + majoration grand groupe"
        effective_pct = max(legal_pct, 0.80)

    monthly = round(SMIC_MONTHLY_GROSS_EUR * effective_pct, 0)
    annual = round(monthly * 12, 0)
    return monthly, annual, True, f"Estimé — {convention}"


class AgentScout:
    """Live real-time job collector enforcing IDF + Zero-ESN + Engineering Role constraints (zero mock data)."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
        anti_esn_filter: AntiESNFilter | None = None,
        geo_filter: IDFGeoFilter | None = None,
        role_filter: RoleFilter | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)
        self.anti_esn = anti_esn_filter or AntiESNFilter(llm_client=self.llm, settings=self.settings)
        self.geo_filter = geo_filter or IDFGeoFilter()
        self.role_filter = role_filter or RoleFilter()
        self._headers = {
            "User-Agent": "AlternanceCareerHunter/2.0 (Personal Engineering Apprenticeship Research; +https://github.com)",
            "Accept": "application/json, text/html;q=0.9",
        }

    def fetch_live_offers(self, db: Session | None = None) -> list[RawJobOffer]:
        """Query all live public ATS APIs and job boards. Never injects fake/mock offers."""
        collected: list[RawJobOffer] = []
        sources_stats: dict[str, int] = {}

        gh = self._scrape_greenhouse_public_boards()
        sources_stats["Greenhouse"] = len(gh)
        collected.extend(gh)

        lv = self._scrape_lever_public_boards()
        sources_stats["Lever"] = len(lv)
        collected.extend(lv)

        sr = self._scrape_smartrecruiters_public_boards()
        sources_stats["SmartRecruiters"] = len(sr)
        collected.extend(sr)

        wttj = self._scrape_wttj_public_pages()
        sources_stats["WTTJ"] = len(wttj)
        collected.extend(wttj)

        if db is not None:
            summary_str = ", ".join(f"{k}: {v}" for k, v in sources_stats.items())
            log_agent_event(
                db,
                "Agent_Scout",
                f"Collecte en direct terminée ({len(collected)} annonces d'alternance brutes trouvées — {summary_str}).",
                level="INFO",
            )
        return collected

    def _scrape_greenhouse_public_boards(self) -> list[RawJobOffer]:
        results: list[RawJobOffer] = []
        with httpx.Client(headers=self._headers, timeout=8.0, follow_redirects=True) as client:
            for token, company_name, sector in GREENHOUSE_IDF_BOARDS:
                try:
                    resp = client.get(
                        f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
                    )
                    if resp.status_code != 200:
                        continue
                    for job in resp.json().get("jobs", []):
                        title = job.get("title") or ""
                        desc = _strip_html(job.get("content") or "")
                        if not _is_apprenticeship_offer(title, desc):
                            continue
                        loc = (job.get("location") or {}).get("name") or ""
                        results.append(
                            RawJobOffer(
                                external_id=f"gh-{token}-{job.get('id')}",
                                company=company_name,
                                sector=sector,
                                title=title,
                                location=loc,
                                description=desc[:4000],
                                offer_url=job.get("absolute_url")
                                or f"https://boards.greenhouse.io/{token}",
                                source_portal="Greenhouse",
                                ats_type="greenhouse",
                                salary_text=desc[:1500],
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_lever_public_boards(self) -> list[RawJobOffer]:
        results: list[RawJobOffer] = []
        with httpx.Client(headers=self._headers, timeout=8.0, follow_redirects=True) as client:
            for slug, company_name, sector in LEVER_IDF_BOARDS:
                try:
                    resp = client.get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
                    if resp.status_code != 200:
                        continue
                    postings = resp.json()
                    if not isinstance(postings, list):
                        continue
                    for post in postings:
                        title = post.get("text") or ""
                        desc = _strip_html(post.get("descriptionPlain") or post.get("description") or "")
                        if not _is_apprenticeship_offer(title, desc):
                            continue
                        loc = (post.get("categories") or {}).get("location") or ""
                        results.append(
                            RawJobOffer(
                                external_id=f"lever-{slug}-{post.get('id')}",
                                company=company_name,
                                sector=sector,
                                title=title,
                                location=loc,
                                description=desc[:4000],
                                offer_url=post.get("hostedUrl") or f"https://jobs.lever.co/{slug}",
                                source_portal="Lever",
                                ats_type="lever",
                                salary_text=desc[:1500],
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_smartrecruiters_public_boards(self) -> list[RawJobOffer]:
        results: list[RawJobOffer] = []
        with httpx.Client(headers=self._headers, timeout=8.0, follow_redirects=True) as client:
            for slug, company_name, sector in SMARTRECRUITERS_IDF_BOARDS:
                try:
                    resp = client.get(
                        f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                        params={"q": "alternance", "limit": 25},
                    )
                    if resp.status_code != 200:
                        continue
                    for post in resp.json().get("content", []):
                        title = post.get("name") or ""
                        if not _is_apprenticeship_offer(title):
                            continue
                        loc_obj = post.get("location") or {}
                        city = loc_obj.get("city") or ""
                        postal = loc_obj.get("postalCode") or ""
                        region = loc_obj.get("region") or ""
                        loc = " ".join(p for p in (city, postal, region) if p).strip()
                        pid = post.get("id") or hashlib.md5(title.encode()).hexdigest()[:10]
                        results.append(
                            RawJobOffer(
                                external_id=f"sr-{slug.lower()}-{pid}",
                                company=company_name,
                                sector=sector,
                                title=title,
                                location=loc,
                                description=title,
                                offer_url=f"https://jobs.smartrecruiters.com/{slug}/{pid}",
                                source_portal="SmartRecruiters",
                                ats_type="smartrecruiters",
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_wttj_public_pages(self) -> list[RawJobOffer]:
        """Parse public Welcome to the Jungle company jobs pages via embedded JSON-LD JobPosting tags."""
        results: list[RawJobOffer] = []
        with httpx.Client(headers=self._headers, timeout=7.0, follow_redirects=True) as client:
            for slug, company_name, sector in WTTJ_IDF_SLUGS:
                try:
                    url = f"https://www.welcometothejungle.com/fr/companies/{slug}/jobs"
                    resp = client.get(url)
                    if resp.status_code != 200:
                        continue
                    soup = BeautifulSoup(resp.text, "html.parser")
                    for script in soup.find_all("script", type="application/ld+json"):
                        try:
                            payload = json.loads(script.string or "")
                        except Exception:
                            continue
                        items = payload if isinstance(payload, list) else [payload]
                        for item in items:
                            if not isinstance(item, dict) or item.get("@type") != "JobPosting":
                                continue
                            title = item.get("title") or ""
                            desc = _strip_html(item.get("description") or "")
                            if not _is_apprenticeship_offer(title, desc):
                                continue
                            loc_obj = item.get("jobLocation") or {}
                            if isinstance(loc_obj, list):
                                loc_obj = loc_obj[0] if loc_obj else {}
                            addr = loc_obj.get("address") or {}
                            loc = " ".join(
                                p
                                for p in (
                                    addr.get("addressLocality", ""),
                                    addr.get("postalCode", ""),
                                    addr.get("addressRegion", ""),
                                )
                                if p
                            )
                            job_url = item.get("url") or url
                            jid = hashlib.md5(f"{slug}-{title}-{job_url}".encode()).hexdigest()[:12]
                            results.append(
                                RawJobOffer(
                                    external_id=f"wttj-{slug}-{jid}",
                                    company=company_name,
                                    sector=sector,
                                    title=title,
                                    location=loc,
                                    description=desc[:4000],
                                    offer_url=job_url,
                                    source_portal="Welcome to the Jungle",
                                    ats_type="wttj",
                                    salary_text=desc[:1500],
                                )
                            )
                except Exception:
                    continue
        return results

    def run(
        self,
        db: Session,
        raw_offers: list[RawJobOffer] | None = None,
    ) -> dict[str, Any]:
        """Execute live scouting, enforce all 3 hard constraints, and store ONLY genuine verified offers."""
        self.anti_esn.reload()
        offers = raw_offers if raw_offers is not None else self.fetch_live_offers(db=db)

        log_agent_event(
            db,
            "Agent_Scout",
            f"Filtrage strict en cours sur {len(offers)} offre(s) en direct (IDF 75-95 + Zéro ESN + 5 domaines ingénieur).",
        )

        discovered_ids: list[int] = []
        rejected: list[dict[str, str]] = []
        skipped_existing = 0

        for offer in offers:
            # 1. Hard Constraint #1: Geographic Île-de-France filter
            geo = self.geo_filter.check(offer.location, offer.description)
            if not geo.is_valid_idf:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "GEO_IDF", "reason": geo.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET GEO] {offer.company} — {offer.title} ({geo.reason})",
                    level="WARN",
                )
                continue

            # 2. Hard Constraint #2: Zero-ESN filter
            esn = self.anti_esn.evaluate(offer.company, offer.title, offer.description)
            if not esn.is_allowed:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "ANTI_ESN", "reason": esn.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET ANTI-ESN] {offer.company} — {offer.title} ({esn.reason})",
                    level="WARN",
                )
                continue

            # 3. Hard Constraint #3: Role & target domain filter
            role = self.role_filter.check(offer.title, offer.description)
            if not role.is_allowed:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "ROLE", "reason": role.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET RÔLE] {offer.company} — {offer.title} ({role.reason})",
                    level="WARN",
                )
                continue

            existing = db.execute(
                select(Application).where(Application.external_id == offer.external_id)
            ).scalar_one_or_none()
            if existing is not None:
                skipped_existing += 1
                continue

            monthly, annual, is_est, salary_note = estimate_alternance_salary(
                offer.salary_text, sector=offer.sector
            )

            app_row = Application(
                external_id=offer.external_id,
                application_type=ApplicationType.OFFRE.value,
                company=offer.company,
                company_badge=esn.company_badge,
                sector=offer.sector,
                title=offer.title,
                domain=role.domain,
                city=geo.city,
                department_code=geo.department_code,
                department_name=geo.department_name,
                salary_monthly_gross=monthly,
                salary_annual_gross=annual,
                salary_is_estimated=is_est,
                salary_note=salary_note,
                source_portal=offer.source_portal,
                ats_type=offer.ats_type,
                offer_url=offer.offer_url,
                description=offer.description,
                status=ApplicationStatus.DISCOVERED.value,
            )
            db.add(app_row)
            db.commit()
            db.refresh(app_row)
            discovered_ids.append(app_row.id)

            log_agent_event(
                db,
                "Agent_Scout",
                f"[OFFRE LIVE RETENUE] {offer.company} ({geo.city} {geo.department_code}) — {role.domain} — {int(monthly)} €/mois brut",
                level="SUCCESS",
            )

        summary = {
            "scanned": len(offers),
            "accepted_new": len(discovered_ids),
            "skipped_existing": skipped_existing,
            "rejected_count": len(rejected),
            "discovered_ids": discovered_ids,
            "rejected": rejected,
        }
        log_agent_event(
            db,
            "Agent_Scout",
            f"Cycle Scout live terminé : {len(discovered_ids)} nouvelle(s) offre(s) retenue(s), {len(rejected)} rejetée(s), {skipped_existing} déjà suivie(s).",
            level="INFO",
        )
        return summary

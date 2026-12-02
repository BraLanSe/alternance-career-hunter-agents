"""
Agent_Scout: Deep multi-site live collector & ProfileMatcher scorer for Île-de-France
final-client engineering apprenticeships (Zero ESN, Zero mock data).

Live sources queried:
  - Greenhouse public JSON boards (`?content=true` full descriptions)
  - Lever public JSON boards (`?mode=json` full descriptions + requirement lists)
  - SmartRecruiters public API + per-posting detail fetch (full descriptions)
  - Workday public CXS API for CAC40 / ETI Île-de-France final clients
  - Welcome to the Jungle (WTTJ) public JSON-LD JobPosting parser

Every offer is scored 0–100 via `ProfileMatcher` against `data/my_cv.pdf` and only offers
passing all 4 hard constraints AND `match_score >= MIN_MATCH_SCORE` are saved for application.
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

from app.agents.tailor import AgentTailor
from app.config import SMIC_MONTHLY_GROSS_EUR, Settings, get_settings
from app.database import Application, ApplicationStatus, ApplicationType, log_agent_event
from app.filters import AntiESNFilter, IDFGeoFilter, RoleFilter
from app.llm import LocalLLMClient
from app.services.cv_parser import ParsedCV
from app.services.profile_matcher import ProfileMatcher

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

LEVER_IDF_BOARDS: list[tuple[str, str, str]] = [
    ("pennylane", "Pennylane", "FinTech Produit"),
    ("spendesk", "Spendesk", "FinTech Produit"),
    ("swile", "Swile", "Tech Produit"),
    ("mistral", "Mistral AI", "IA & Infrastructure"),
    ("exotec", "Exotec", "Robotique & Systèmes Embarqués"),
    ("alma", "Alma", "FinTech Produit"),
    ("yousign", "Yousign", "Cybersécurité & Confiance Numérique"),
]

SMARTRECRUITERS_IDF_BOARDS: list[tuple[str, str, str]] = [
    ("Safran", "Safran", "Défense & Aéronautique"),
    ("Valeo", "Valeo", "Industrie & Mobilité"),
    ("SchneiderElectric", "Schneider Electric", "Énergie / Smart Grids"),
    ("LOreal", "L'Oréal", "Luxe & Industrie"),
    ("SaintGobain", "Saint-Gobain", "Industrie"),
    ("BouyguesTelecom", "Bouygues Telecom", "Télécoms"),
    ("Airbus", "Airbus", "Défense & Aéronautique"),
]

# Real public Workday CXS endpoints for major French CAC40 final-client employers in IDF
WORKDAY_IDF_TENANTS: list[tuple[str, str, str, str, str]] = [
    # (host, tenant, site, company_name, sector)
    ("ag.wd3.myworkdayjobs.com", "ag", "Airbus", "Airbus", "Défense & Aéronautique"),
    ("thales.wd3.myworkdayjobs.com", "thales", "Careers", "Thales", "Défense & Aéronautique"),
    ("airliquidehr.wd3.myworkdayjobs.com", "airliquidehr", "AirLiquideExternalCareer", "Air Liquide", "Industrie & Énergie"),
    ("michelinhr.wd3.myworkdayjobs.com", "michelinhr", "Michelin", "Michelin", "Industrie"),
    ("valeo.wd3.myworkdayjobs.com", "valeo", "valeo_jobs", "Valeo", "Industrie & Mobilité"),
]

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

# Live HelloWork public search queries for engineering apprenticeships in Île-de-France
HELLOWORK_IDF_QUERIES: list[tuple[str, str]] = [
    ("alternance ingenieur cybersecurite", "Cybersécurité"),
    ("alternance ingenieur cloud reseau", "Cloud & Infrastructure Réseau"),
    ("alternance data engineer", "Data Engineering"),
    ("alternance systemes embarques", "Systèmes Embarqués"),
    ("alternance smart grid energie", "Énergie / Smart Grids"),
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
    haystack = f"{title} {description[:600]}".lower()
    return any(kw in haystack for kw in APPRENTICESHIP_KEYWORDS)


def estimate_alternance_salary(
    salary_text: str,
    sector: str = "",
    age: int = 22,
    year_in_cycle: int = 1,
) -> tuple[float, float, bool, str]:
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
    """Deep multi-site live collector + ProfileMatcher filter/scorer (zero mock data)."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
        anti_esn_filter: AntiESNFilter | None = None,
        geo_filter: IDFGeoFilter | None = None,
        role_filter: RoleFilter | None = None,
        profile_matcher: ProfileMatcher | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)
        self.anti_esn = anti_esn_filter or AntiESNFilter(llm_client=self.llm, settings=self.settings)
        self.geo_filter = geo_filter or IDFGeoFilter()
        self.role_filter = role_filter or RoleFilter()
        self.matcher = profile_matcher or ProfileMatcher(
            settings=self.settings,
            llm_client=self.llm,
            geo_filter=self.geo_filter,
            anti_esn_filter=self.anti_esn,
            role_filter=self.role_filter,
        )
        self._headers = {
            "User-Agent": "AlternanceCareerHunter/2.2 (Engineering Apprenticeship Research)",
            "Accept": "application/json, text/html;q=0.9",
        }

    def fetch_live_offers(self, db: Session | None = None) -> list[RawJobOffer]:
        """Query all live public ATS APIs (Greenhouse, Lever, SmartRecruiters, Workday, WTTJ) with full page content."""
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

        wd = self._scrape_workday_public_boards()
        sources_stats["Workday"] = len(wd)
        collected.extend(wd)

        wttj = self._scrape_wttj_public_pages()
        sources_stats["WTTJ"] = len(wttj)
        collected.extend(wttj)

        hw = self._scrape_hellowork_public_search()
        sources_stats["HelloWork"] = len(hw)
        collected.extend(hw)

        if db is not None:
            summary_str = ", ".join(f"{k}: {v}" for k, v in sources_stats.items())
            log_agent_event(
                db,
                "Agent_Scout",
                f"Analyse multi-sites terminée ({len(collected)} offres d'alternance brutes collectées — {summary_str}).",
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
                                description=desc[:6000],
                                offer_url=job.get("absolute_url")
                                or f"https://boards.greenhouse.io/{token}",
                                source_portal="Greenhouse",
                                ats_type="greenhouse",
                                salary_text=desc[:2000],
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
                        extra_lists = " ".join(
                            f"{lst.get('text', '')} {_strip_html(lst.get('content', ''))}"
                            for lst in post.get("lists", [])
                            if isinstance(lst, dict)
                        )
                        desc = (
                            f"{_strip_html(post.get('descriptionPlain') or post.get('description') or '')} "
                            f"{extra_lists}"
                        ).strip()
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
                                description=desc[:6000],
                                offer_url=post.get("hostedUrl") or f"https://jobs.lever.co/{slug}",
                                source_portal="Lever",
                                ats_type="lever",
                                salary_text=desc[:2000],
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_smartrecruiters_public_boards(self) -> list[RawJobOffer]:
        """Fetch SmartRecruiters postings AND enrich each apprenticeship with its full detail description."""
        results: list[RawJobOffer] = []
        with httpx.Client(headers=self._headers, timeout=8.0, follow_redirects=True) as client:
            for slug, company_name, sector in SMARTRECRUITERS_IDF_BOARDS:
                try:
                    resp = client.get(
                        f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                        params={"q": "alternance", "limit": 20},
                    )
                    if resp.status_code != 200:
                        continue
                    for post in resp.json().get("content", []):
                        title = post.get("name") or ""
                        if not _is_apprenticeship_offer(title):
                            continue
                        loc_obj = post.get("location") or {}
                        loc = " ".join(
                            p
                            for p in (
                                loc_obj.get("city") or "",
                                loc_obj.get("postalCode") or "",
                                loc_obj.get("region") or "",
                            )
                            if p
                        ).strip()
                        pid = post.get("id") or hashlib.md5(title.encode()).hexdigest()[:10]

                        # Fetch full SmartRecruiters job description (missions + qualifications)
                        full_desc = title
                        apply_url = f"https://jobs.smartrecruiters.com/{slug}/{pid}"
                        try:
                            det = client.get(
                                f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}",
                                timeout=6.0,
                            )
                            if det.status_code == 200:
                                dj = det.json()
                                apply_url = dj.get("applyUrl") or dj.get("postingUrl") or apply_url
                                sections = (dj.get("jobAd") or {}).get("sections") or {}
                                parts = [
                                    _strip_html((sections.get(k) or {}).get("text", ""))
                                    for k in ("jobDescription", "qualifications", "additionalInformation")
                                ]
                                joined = " ".join(p for p in parts if p).strip()
                                if joined:
                                    full_desc = joined
                        except Exception:
                            pass

                        results.append(
                            RawJobOffer(
                                external_id=f"sr-{slug.lower()}-{pid}",
                                company=company_name,
                                sector=sector,
                                title=title,
                                location=loc,
                                description=full_desc[:6000],
                                offer_url=apply_url,
                                source_portal="SmartRecruiters",
                                ats_type="smartrecruiters",
                                salary_text=full_desc[:2000],
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_workday_public_boards(self) -> list[RawJobOffer]:
        """Query public Workday CXS JSON job search + full posting details for CAC40 IDF final clients."""
        results: list[RawJobOffer] = []
        wd_headers = {
            **self._headers,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        with httpx.Client(headers=wd_headers, timeout=8.0, follow_redirects=True) as client:
            for host, tenant, site, company_name, sector in WORKDAY_IDF_TENANTS:
                try:
                    search_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
                    resp = client.post(
                        search_url,
                        json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "alternance"},
                    )
                    if resp.status_code != 200:
                        continue
                    for post in resp.json().get("jobPostings", []):
                        title = post.get("title") or ""
                        ext_path = post.get("externalPath") or ""
                        loc = post.get("locationsText") or ""
                        if not _is_apprenticeship_offer(title):
                            continue

                        full_desc = title
                        if ext_path:
                            try:
                                det = client.get(
                                    f"https://{host}/wday/cxs/{tenant}/{site}{ext_path}",
                                    timeout=6.0,
                                )
                                if det.status_code == 200:
                                    info = det.json().get("jobPostingInfo") or {}
                                    full_desc = _strip_html(info.get("jobDescription") or title)
                                    loc = info.get("location") or loc
                            except Exception:
                                pass

                        offer_url = f"https://{host}/fr-FR/{site}{ext_path}" if ext_path else f"https://{host}/{site}"
                        jid = hashlib.md5(f"{tenant}-{ext_path or title}".encode()).hexdigest()[:12]
                        results.append(
                            RawJobOffer(
                                external_id=f"wd-{tenant}-{jid}",
                                company=company_name,
                                sector=sector,
                                title=title,
                                location=loc,
                                description=full_desc[:6000],
                                offer_url=offer_url,
                                source_portal="Workday",
                                ats_type="workday",
                                salary_text=full_desc[:2000],
                            )
                        )
                except Exception:
                    continue
        return results

    def _scrape_wttj_public_pages(self) -> list[RawJobOffer]:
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
                                    description=desc[:6000],
                                    offer_url=job_url,
                                    source_portal="Welcome to the Jungle",
                                    ats_type="wttj",
                                    salary_text=desc[:2000],
                                )
                            )
                except Exception:
                    continue
        return results

    def _scrape_hellowork_public_search(self) -> list[RawJobOffer]:
        """
        Query HelloWork public IDF apprenticeship search pages and parse embedded JSON-LD
        JobPosting data (plus individual job detail pages when linked).
        """
        results: list[RawJobOffer] = []
        seen_urls: set[str] = set()
        hw_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "fr-FR,fr;q=0.9",
        }
        with httpx.Client(headers=hw_headers, timeout=8.0, follow_redirects=True) as client:
            for query_text, default_sector in HELLOWORK_IDF_QUERIES:
                try:
                    resp = client.get(
                        "https://www.hellowork.com/fr-fr/emploi/recherche.html",
                        params={"k": query_text, "l": "Île-de-France", "c": "Alternance"},
                    )
                    if resp.status_code != 200:
                        continue
                    soup = BeautifulSoup(resp.text, "html.parser")
                    job_links: list[str] = []
                    for a in soup.find_all("a", href=re.compile(r"/fr-fr/emplois/\d+\.html")):
                        href = str(a.get("href") or "")
                        full_url = href if href.startswith("http") else f"https://www.hellowork.com{href}"
                        full_url = full_url.split("?")[0]
                        if full_url not in seen_urls:
                            seen_urls.add(full_url)
                            job_links.append(full_url)
                        if len(job_links) >= 6:
                            break

                    for job_url in job_links:
                        try:
                            jresp = client.get(job_url, timeout=6.0)
                            if jresp.status_code != 200:
                                continue
                            jsoup = BeautifulSoup(jresp.text, "html.parser")
                            for script in jsoup.find_all("script", type="application/ld+json"):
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
                                    org = item.get("hiringOrganization") or {}
                                    company = (
                                        org.get("name")
                                        if isinstance(org, dict)
                                        else str(org or "Entreprise")
                                    ) or "Entreprise"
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
                                    ).strip()
                                    m_id = re.search(r"/(\d+)\.html", job_url)
                                    jid = m_id.group(1) if m_id else hashlib.md5(job_url.encode()).hexdigest()[:10]
                                    results.append(
                                        RawJobOffer(
                                            external_id=f"hw-{jid}",
                                            company=company,
                                            sector=default_sector,
                                            title=title,
                                            location=loc,
                                            description=desc[:6000],
                                            offer_url=job_url,
                                            source_portal="HelloWork",
                                            ats_type="hellowork",
                                            salary_text=desc[:2000],
                                        )
                                    )
                        except Exception:
                            continue
                except Exception:
                    continue
        return results

    def run(
        self,
        db: Session,
        raw_offers: list[RawJobOffer] | None = None,
        source_cv: ParsedCV | None = None,
    ) -> dict[str, Any]:
        """Execute live multi-site scouting, score every offer via ProfileMatcher, and save offers >= MIN_MATCH_SCORE."""
        self.anti_esn.reload()
        offers = raw_offers if raw_offers is not None else self.fetch_live_offers(db=db)
        cv = source_cv or AgentTailor(settings=self.settings, llm_client=self.llm).get_source_cv()

        log_agent_event(
            db,
            "Agent_Scout",
            f"Scoring ProfileMatcher sur {len(offers)} offre(s) en direct (seuil MIN_MATCH_SCORE={self.settings.min_match_score}%).",
        )

        discovered_ids: list[int] = []
        rejected: list[dict[str, Any]] = []
        below_threshold: list[dict[str, Any]] = []
        skipped_existing = 0

        for offer in offers:
            match = self.matcher.evaluate(
                company=offer.company,
                title=offer.title,
                location=offer.location,
                description=offer.description,
                source_cv=cv,
            )

            if not match.is_eligible:
                rejected.append(
                    {
                        "company": offer.company,
                        "title": offer.title,
                        "filter": match.rejected_by or "FILTER",
                        "reason": match.match_reason,
                    }
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET {match.rejected_by}] {offer.company} — {offer.title} ({match.match_reason})",
                    level="WARN",
                )
                continue

            if not match.passes_threshold:
                below_threshold.append(
                    {
                        "company": offer.company,
                        "title": offer.title,
                        "match_score": match.match_score,
                        "reason": match.match_reason,
                    }
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[SCORE INSUFFISANT {match.match_score}% < {self.settings.min_match_score}%] {offer.company} — {offer.title}",
                    level="INFO",
                )
                continue

            existing = db.execute(
                select(Application).where(Application.external_id == offer.external_id)
            ).scalar_one_or_none()
            if existing is not None:
                # Refresh match score/reason on existing row if missing
                if existing.match_score is None:
                    existing.match_score = match.match_score
                    existing.match_reason = match.match_reason
                    existing.contract_duration = match.contract_duration
                    existing.start_date_detected = match.start_date_detected
                    db.commit()
                skipped_existing += 1
                continue

            monthly, annual, is_est, salary_note = estimate_alternance_salary(
                offer.salary_text or offer.description, sector=offer.sector
            )

            assert match.geo is not None and match.esn is not None and match.role is not None
            app_row = Application(
                external_id=offer.external_id,
                application_type=ApplicationType.OFFRE.value,
                company=offer.company,
                company_badge=match.esn.company_badge,
                sector=offer.sector,
                title=offer.title,
                domain=match.role.domain,
                city=match.geo.city,
                department_code=match.geo.department_code,
                department_name=match.geo.department_name,
                salary_monthly_gross=monthly,
                salary_annual_gross=annual,
                salary_is_estimated=is_est,
                salary_note=salary_note,
                source_portal=offer.source_portal,
                ats_type=offer.ats_type,
                offer_url=offer.offer_url,
                description=offer.description,
                match_score=match.match_score,
                match_reason=match.match_reason,
                contract_duration=match.contract_duration,
                start_date_detected=match.start_date_detected,
                status=ApplicationStatus.DISCOVERED.value,
            )
            db.add(app_row)
            db.commit()
            db.refresh(app_row)
            discovered_ids.append(app_row.id)

            log_agent_event(
                db,
                "Agent_Scout",
                f"[MATCH {match.match_score}% RETENU] {offer.company} ({match.geo.city} {match.geo.department_code}) — {match.role.domain} — {int(monthly)} €/mois",
                level="SUCCESS",
            )

        summary = {
            "scanned": len(offers),
            "accepted_new": len(discovered_ids),
            "below_threshold_count": len(below_threshold),
            "skipped_existing": skipped_existing,
            "rejected_count": len(rejected),
            "discovered_ids": discovered_ids,
            "rejected": rejected,
            "below_threshold": below_threshold,
        }
        log_agent_event(
            db,
            "Agent_Scout",
            f"Cycle Scout terminé : {len(discovered_ids)} offre(s) >= {self.settings.min_match_score}%, {len(below_threshold)} sous le seuil, {len(rejected)} rejetée(s), {skipped_existing} déjà suivie(s).",
            level="INFO",
        )
        return summary

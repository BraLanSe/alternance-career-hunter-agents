"""
OSINT public search & corporate page crawler for professional HR / Campus Manager / IT Manager
contact discovery in Île-de-France.

STRICT RGPD RULE:
- Collects ONLY professional corporate-domain email addresses.
- Strictly rejects ALL personal/consumer webmail domains (@gmail.com, @outlook.com, @yahoo.fr,
  @hotmail.com, @free.fr, @orange.fr, @sfr.fr, @laposte.net, @icloud.com, @proton.me, etc.).
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.services.cv_parser import normalize_text

# Strictly forbidden consumer/personal email domains (RGPD corporate-only rule)
PERSONAL_EMAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "outlook.fr",
        "hotmail.com",
        "hotmail.fr",
        "live.com",
        "live.fr",
        "msn.com",
        "yahoo.com",
        "yahoo.fr",
        "ymail.com",
        "orange.fr",
        "wanadoo.fr",
        "free.fr",
        "sfr.fr",
        "neuf.fr",
        "bbox.fr",
        "laposte.net",
        "icloud.com",
        "me.com",
        "mac.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "gmx.fr",
        "gmx.com",
        "aol.com",
        "yandex.com",
        "mail.com",
        "tutanota.com",
        "zoho.com",
    }
)

# Known official corporate domains for major IDF enterprises (avoids consumer domains like orange.fr)
KNOWN_CORPORATE_DOMAINS: dict[str, str] = {
    "edf": "edf.fr",
    "rte": "rte-france.com",
    "enedis": "enedis.fr",
    "air liquide": "airliquide.com",
    "thales": "thalesgroup.com",
    "safran": "safrangroup.com",
    "airbus": "airbus.com",
    "dassault systemes": "3ds.com",
    "ratp": "ratp.fr",
    "sncf": "sncf.fr",
    "aeroports de paris": "adp.fr",
    "societe generale": "socgen.com",
    "bnp paribas": "bnpparibas.com",
    "orange": "orange.com",
    "bouygues telecom": "bouyguestelecom.fr",
    "lvmh": "lvmh.com",
    "l'oreal": "loreal.com",
    "schneider electric": "se.com",
    "valeo": "valeo.com",
    "stellantis": "stellantis.com",
    "michelin": "michelin.com",
    "totalenergies": "totalenergies.com",
    "engie": "engie.com",
    "datadog": "datadoghq.com",
    "ovhcloud": "ovhcloud.com",
    "scaleway": "scaleway.com",
    "doctolib": "doctolib.com",
    "ledger": "ledger.fr",
    "mistral ai": "mistral.ai",
    "capgemini": "capgemini.com",
    "sopra steria": "soprasteria.com",
    "alten": "alten.fr",
    "devoteam": "devoteam.com",
    "wavestone": "wavestone.com",
    "accenture": "accenture.com",
    "cgi": "cgi.com",
    "eviden / atos": "eviden.com",
    "eviden": "eviden.com",
    "atos": "atos.net",
    "inetum": "inetum.com",
    "aubay": "aubay.com",
    "onepoint": "groupeonepoint.com",
    "octo technology": "octo.com",
    "sfeir": "sfeir.com",
}

GENERIC_RECRUITING_PREFIXES: tuple[str, ...] = (
    "alternance",
    "apprentissage",
    "campus",
    "relations-ecoles",
    "relationsecoles",
    "ecoles",
    "recrutement",
    "recruitment",
    "talent",
    "talents",
    "careers",
    "carriere",
    "carrieres",
    "jobs",
    "rh",
    "hr",
    "stages",
    "stage",
)

IGNORED_EMAIL_PREFIXES: tuple[str, ...] = (
    "noreply",
    "no-reply",
    "donotreply",
    "dpo",
    "privacy",
    "rgpd",
    "gdpr",
    "legal",
    "abuse",
    "postmaster",
    "webmaster",
    "security",
    "support",
    "billing",
    "facturation",
    "sav",
    "newsletter",
    "unsubscribe",
)

HR_ROLE_KEYWORDS = (
    "campus manager",
    "relations ecoles",
    "relation ecole",
    "charge de recrutement",
    "chargee de recrutement",
    "talent acquisition",
    "responsable alternance",
    "recruteur",
    "recruteuse",
    "recrutement",
    "hr ",
    "rh ",
    "ressources humaines",
)

IT_MANAGER_KEYWORDS = (
    "rssi",
    "ciso",
    "dsi",
    "cio",
    "cto",
    "head of cloud",
    "engineering manager",
    "responsable infrastructure",
    "head of infrastructure",
    "lead data",
    "head of data",
    "responsable cyber",
    "responsable si",
    "directeur technique",
    "vp engineering",
    "it manager",
    "devops manager",
)

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]{2,64}@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,12}\b")


def is_personal_email(email: str) -> bool:
    """Strictly return True if email belongs to a consumer/personal webmail provider."""
    raw = (email or "").strip().lower()
    if "@" not in raw:
        return True
    domain = raw.split("@", 1)[1].strip()
    if domain in PERSONAL_EMAIL_DOMAINS:
        return True
    # Also reject subdomains of consumer providers (e.g. mail.gmail.com)
    return any(domain.endswith(f".{p}") for p in PERSONAL_EMAIL_DOMAINS)


def is_generic_hr_email(email: str) -> bool:
    raw = (email or "").strip().lower()
    if "@" not in raw or is_personal_email(raw):
        return False
    local = raw.split("@", 1)[0]
    return any(local == pref or local.startswith(f"{pref}.") or local.startswith(f"{pref}-") or local.startswith(f"{pref}_") for pref in GENERIC_RECRUITING_PREFIXES)


def is_ignored_system_email(email: str) -> bool:
    raw = (email or "").strip().lower()
    if "@" not in raw:
        return True
    local = raw.split("@", 1)[0]
    return any(local == pref or local.startswith(f"{pref}.") or local.startswith(f"{pref}-") for pref in IGNORED_EMAIL_PREFIXES)


def extract_company_domain(company_name: str, website_url: str = "") -> str:
    """Resolve the official corporate email domain for a company (never a consumer webmail domain)."""
    norm_comp = normalize_text(company_name)
    # Strip parenthetical subtitles e.g. "RTE (Réseau de Transport...)" -> "rte"
    primary = norm_comp.split("(")[0].strip()
    for key, dom in KNOWN_CORPORATE_DOMAINS.items():
        if key == primary or key in norm_comp:
            return dom

    if website_url:
        parsed = urlparse(website_url if "://" in website_url else f"https://{website_url}")
        host = (parsed.netloc or "").lower().split(":")[0]
        # Strip subdomains like careers., jobs., www., group., ag.wd3.myworkdayjobs.com
        if host and not any(ats in host for ats in ("myworkdayjobs.com", "greenhouse.io", "lever.co", "smartrecruiters.com", "welcometothejungle.com")):
            parts = host.split(".")
            if len(parts) >= 2:
                candidate = ".".join(parts[-2:])
                if candidate not in PERSONAL_EMAIL_DOMAINS:
                    return candidate

    slug = re.sub(r"[^a-z0-9]", "", primary)
    return f"{slug}.com" if slug else "company.com"


@dataclass
class RawDiscoveredPerson:
    full_name: str
    role: str
    department_target: str  # "RH / Campus" | "Manager IT"
    linkedin_url: str | None = None
    source_url: str | None = None
    found_email: str | None = None


@dataclass
class PublicCrawlResult:
    domain: str
    generic_hr_emails: list[tuple[str, str]]  # (email, source_url)
    nominative_emails: list[tuple[str, str]]  # (email, source_url)


def _classify_role_category(text: str) -> tuple[str, str]:
    norm = normalize_text(text)
    for kw in HR_ROLE_KEYWORDS:
        if kw in norm:
            return "RH / Campus", text.strip()[:160]
    for kw in IT_MANAGER_KEYWORDS:
        if kw in norm:
            return "Manager IT", text.strip()[:160]
    return "RH / Campus", text.strip()[:160]


def _extract_person_from_search_title(title: str, snippet: str, company: str) -> tuple[str, str] | None:
    """
    Parse public LinkedIn/web search result titles like:
      'Claire Martin - Campus Manager - EDF | LinkedIn'
      'Julien Bernard – Head of Cloud & Infrastructure – Thales'
    Returns (full_name, role) or None if not a valid human profile.
    """
    clean_title = re.sub(r"\s*\|\s*LinkedIn.*$", "", title or "", flags=re.IGNORECASE).strip()
    parts = re.split(r"\s*[-–—|]\s*", clean_title)
    if len(parts) < 2:
        return None
    raw_name = parts[0].strip()
    # Validate realistic human name: 2 to 4 capitalized words, no digits, no company name
    tokens = raw_name.split()
    if not (2 <= len(tokens) <= 4):
        return None
    if any(re.search(r"\d", t) for t in tokens):
        return None
    if normalize_text(company.split("(")[0].strip()) in normalize_text(raw_name):
        return None
    if any(bad in normalize_text(raw_name) for bad in ("offre", "emploi", "alternance", "recrutement", "stage", "linkedin", "top ", "best ")):
        return None

    role = parts[1].strip() if len(parts) >= 2 else ""
    if not role or normalize_text(role) == normalize_text(company):
        # Try extracting role from snippet
        role = snippet[:100].strip()
    return raw_name, role or "Recrutement / Management IT"


def search_public_decision_makers(
    company: str,
    domain: str,
    max_results: int = 6,
    enable_delay: bool = True,
) -> list[RawDiscoveredPerson]:
    """
    Query DuckDuckGo public search using targeted dorks to discover public HR / Campus Managers
    and IT Managers (RSSI, DSI, Head of Cloud, Engineering Manager, Lead Data) in Île-de-France.
    """
    ddgs_cls = None
    try:
        from duckduckgo_search import DDGS as ddgs_cls  # type: ignore
    except ImportError:
        try:
            from ddgs import DDGS as ddgs_cls  # type: ignore
        except ImportError:
            return []

    clean_company = company.split("(")[0].strip()
    dorks = [
        f'site:linkedin.com/in "{clean_company}" ("Campus Manager" OR "Relations Écoles" OR "Chargé de recrutement alternance" OR "Talent Acquisition" OR "Responsable alternance") ("Paris" OR "Île-de-France")',
        f'site:linkedin.com/in "{clean_company}" ("RSSI" OR "DSI" OR "Head of Cloud" OR "Engineering Manager" OR "Responsable Infrastructure" OR "Lead Data") ("Paris" OR "Île-de-France")',
        f'"{clean_company}" "@{domain}" ("recrutement" OR "alternance" OR "campus" OR "talent")',
    ]

    discovered: list[RawDiscoveredPerson] = []
    seen_names: set[str] = set()

    for query in dorks:
        if len(discovered) >= max_results:
            break
        try:
            with ddgs_cls() as ddgs:
                hits = list(ddgs.text(query, region="fr-fr", max_results=5))
        except Exception:
            hits = []

        for hit in hits:
            title = str(hit.get("title") or "")
            body = str(hit.get("body") or "")
            href = str(hit.get("href") or "")

            # Check for any publicly indexed corporate email on the exact company domain
            for found_mail in EMAIL_RE.findall(f"{title} {body}"):
                low_mail = found_mail.lower()
                if is_personal_email(low_mail) or is_ignored_system_email(low_mail):
                    continue
                if low_mail.endswith(f"@{domain}"):
                    cat = "RH / Campus" if is_generic_hr_email(low_mail) else "RH / Campus"
                    if low_mail not in seen_names:
                        seen_names.add(low_mail)
                        discovered.append(
                            RawDiscoveredPerson(
                                full_name="" if is_generic_hr_email(low_mail) else low_mail.split("@")[0].replace(".", " ").title(),
                                role="Contact Recrutement / Alternance (public)",
                                department_target=cat,
                                linkedin_url=href if "linkedin.com/in/" in href.lower() else None,
                                source_url=href or None,
                                found_email=low_mail,
                            )
                        )

            parsed = _extract_person_from_search_title(title, body, clean_company)
            if parsed is None:
                continue
            full_name, role = parsed
            norm_name = normalize_text(full_name)
            if norm_name in seen_names:
                continue
            seen_names.add(norm_name)
            dept_target, clean_role = _classify_role_category(f"{role} {body[:120]}")
            discovered.append(
                RawDiscoveredPerson(
                    full_name=full_name,
                    role=clean_role[:160],
                    department_target=dept_target,
                    linkedin_url=href if "linkedin.com/in/" in href.lower() else None,
                    source_url=href or None,
                )
            )
            if len(discovered) >= max_results:
                break

        if enable_delay:
            time.sleep(random.uniform(0.4, 1.1))

    return discovered


def crawl_public_company_pages(
    domain: str,
    base_url: str = "",
    timeout: float = 6.0,
) -> PublicCrawlResult:
    """
    Politely inspect public company pages (/carriere, /recrutement, /contact, /mentions-legales, /presse)
    to extract ONLY corporate-domain emails (generic HR boxes + published nominative emails for pattern inference).
    """
    generic_hr: list[tuple[str, str]] = []
    nominative: list[tuple[str, str]] = []
    seen_emails: set[str] = set()

    root = f"https://www.{domain}"
    candidate_urls: list[str] = []
    if base_url and domain in base_url.lower():
        candidate_urls.append(base_url)
    for path in ("/carrieres", "/carriere", "/recrutement", "/contact", "/mentions-legales", "/presse"):
        candidate_urls.append(f"{root}{path}")

    headers = {
        "User-Agent": "AlternanceCareerHunter/2.4 (Public Corporate Contact Research)",
        "Accept": "text/html,application/xhtml+xml;q=0.9",
    }

    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
        for url in candidate_urls[:6]:
            try:
                resp = client.get(url)
                if resp.status_code != 200 or "text/html" not in (resp.headers.get("content-type") or "").lower():
                    continue
                soup = BeautifulSoup(resp.text, "html.parser")
                # Extract from mailto: links and visible text
                raw_candidates: list[str] = []
                for a in soup.find_all("a", href=re.compile(r"^mailto:", flags=re.IGNORECASE)):
                    raw_candidates.append(str(a["href"]).replace("mailto:", "").split("?")[0].strip())
                raw_candidates.extend(EMAIL_RE.findall(soup.get_text(" ", strip=True)[:25000]))

                for raw_email in raw_candidates:
                    email = raw_email.strip().lower().rstrip(".,;:")
                    if not email or email in seen_emails:
                        continue
                    if is_personal_email(email) or is_ignored_system_email(email):
                        continue
                    # Strictly require email on the company's official corporate domain (or subdomain)
                    mail_dom = email.split("@", 1)[1]
                    if mail_dom != domain and not mail_dom.endswith(f".{domain}"):
                        continue
                    seen_emails.add(email)
                    if is_generic_hr_email(email):
                        generic_hr.append((email, url))
                    else:
                        nominative.append((email, url))
            except Exception:
                continue

    return PublicCrawlResult(
        domain=domain,
        generic_hr_emails=generic_hr,
        nominative_emails=nominative,
    )

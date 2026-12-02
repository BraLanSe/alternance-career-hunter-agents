"""
Email format inference, French accent/compound-name normalization, and optional freemium
API enrichment (Hunter.io, Apollo.io, Snov.io) for corporate contacts ONLY.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.services.osint_search import is_personal_email

# French noble/compound particles frequently attached to last names
COMPOUND_PARTICLES = {"de", "du", "des", "la", "le", "les", "van", "von", "da", "dos", "das", "d"}


def normalize_name_part(raw: str) -> str:
    """Strip French/European accents, lowercase, and keep ASCII letters and hyphens."""
    nfkd = unicodedata.normalize("NFKD", raw or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    cleaned = re.sub(r"[^a-zA-Z\s\-']", " ", ascii_only).lower()
    cleaned = cleaned.replace("'", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -")
    return cleaned


def split_full_name(full_name: str) -> tuple[str, str]:
    """
    Split a full name into (first_name, last_name), cleanly handling French accents and
    compound surnames (e.g. 'Élodie De La Fontaine' -> ('elodie', 'delafontaine'),
    'Jean-Baptiste François-Martin' -> ('jean-baptiste', 'francois-martin')).
    """
    norm = normalize_name_part(full_name)
    tokens = [t for t in norm.split() if t]
    if not tokens:
        return "", ""
    if len(tokens) == 1:
        return tokens[0], ""
    first = tokens[0]
    rest = tokens[1:]
    # Join multi-word surnames without spaces (standard French corporate email convention)
    last = "".join(rest) if any(t in COMPOUND_PARTICLES for t in rest[:-1]) else "-".join(rest)
    return first, last


def infer_domain_pattern(sample_emails: list[str], domain: str) -> tuple[str, bool]:
    """
    Infer the corporate email pattern from publicly published nominative emails on `domain`.
    Supported patterns: 'first.last', 'f.last', 'first-last', 'first_last', 'flast', 'firstlast'.
    Returns (pattern, is_confirmed).
    """
    votes: dict[str, int] = {
        "first.last": 0,
        "f.last": 0,
        "first-last": 0,
        "first_last": 0,
        "flast": 0,
    }
    dom_low = (domain or "").strip().lower()
    for mail in sample_emails:
        m = (mail or "").strip().lower()
        if "@" not in m or is_personal_email(m):
            continue
        local, mdom = m.split("@", 1)
        if dom_low and mdom != dom_low and not mdom.endswith(f".{dom_low}"):
            continue
        if "." in local:
            parts = local.split(".")
            if len(parts) == 2 and len(parts[0]) == 1 and len(parts[1]) >= 2:
                votes["f.last"] += 1
            elif len(parts) == 2 and len(parts[0]) >= 2 and len(parts[1]) >= 2:
                votes["first.last"] += 1
        elif "-" in local:
            parts = local.split("-")
            if len(parts) == 2 and len(parts[0]) >= 2 and len(parts[1]) >= 2:
                votes["first-last"] += 1
        elif "_" in local:
            parts = local.split("_")
            if len(parts) == 2 and len(parts[0]) >= 2 and len(parts[1]) >= 2:
                votes["first_last"] += 1

    best_pattern, best_count = max(votes.items(), key=lambda kv: kv[1])
    if best_count > 0:
        return best_pattern, True
    return "first.last", False


def generate_candidate_email(
    full_name: str,
    domain: str,
    pattern: str = "first.last",
) -> str | None:
    """
    Generate a normalized professional corporate email address from a full name, domain, and pattern.
    Strictly returns None if domain is a personal webmail provider or name is incomplete.
    """
    dom = (domain or "").strip().lower()
    if not dom or "." not in dom or is_personal_email(f"test@{dom}"):
        return None

    first, last = split_full_name(full_name)
    if not first or not last:
        return None

    # Clean compact versions without hyphens when pattern prefers alphanumeric
    first_compact = first.replace("-", "")
    last_compact = last.replace("-", "")

    if pattern == "f.last":
        local = f"{first_compact[0]}.{last_compact}"
    elif pattern == "first-last":
        local = f"{first}-{last}"
    elif pattern == "first_last":
        local = f"{first_compact}_{last_compact}"
    elif pattern == "flast":
        local = f"{first_compact[0]}{last_compact}"
    elif pattern == "firstlast":
        local = f"{first_compact}{last_compact}"
    else:
        # Standard French corporate default: prenom.nom@domaine
        local = f"{first}.{last}"

    local = re.sub(r"[^a-z0-9._-]", "", local).strip(".-_")
    if not local:
        return None
    email = f"{local}@{dom}"
    if is_personal_email(email):
        return None
    return email


def enrich_via_hunter_api(
    domain: str,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Optional Hunter.io domain-search enrichment (only executed when HUNTER_API_KEY is configured)."""
    cfg = settings or get_settings()
    api_key = (cfg.hunter_api_key or "").strip()
    if not api_key or not domain:
        return None

    try:
        resp = httpx.get(
            "https://api.hunter.io/v2/domain-search",
            params={"domain": domain, "api_key": api_key, "limit": 10},
            timeout=8.0,
        )
        if resp.status_code != 200:
            return None
        data = resp.json().get("data") or {}
        hunter_pat = (data.get("pattern") or "").lower()
        pat_map = {
            "{first}.{last}": "first.last",
            "{f}.{last}": "f.last",
            "{first}-{last}": "first-last",
            "{first}_{last}": "first_last",
            "{f}{last}": "flast",
            "{first}{last}": "firstlast",
        }
        mapped_pattern = pat_map.get(hunter_pat)
        emails = []
        for entry in data.get("emails", []):
            val = (entry.get("value") or "").strip().lower()
            if not val or is_personal_email(val):
                continue
            emails.append(
                {
                    "email": val,
                    "full_name": f"{entry.get('first_name') or ''} {entry.get('last_name') or ''}".strip(),
                    "role": entry.get("position") or "Recrutement / Tech",
                    "confidence": int(entry.get("confidence") or 80),
                    "linkedin_url": entry.get("linkedin") or None,
                }
            )
        return {"pattern": mapped_pattern, "emails": emails}
    except Exception:
        return None


def enrich_via_apollo_api(
    domain: str,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Optional Apollo.io people enrichment (only executed when APOLLO_API_KEY is configured)."""
    cfg = settings or get_settings()
    api_key = (cfg.apollo_api_key or "").strip()
    if not api_key or not domain:
        return []

    try:
        resp = httpx.post(
            "https://api.apollo.io/v1/mixed_people/search",
            headers={"X-Api-Key": api_key, "Content-Type": "application/json"},
            json={
                "q_organization_domains": domain,
                "person_titles": [
                    "Campus Manager",
                    "Talent Acquisition",
                    "Recrutement",
                    "Engineering Manager",
                    "Head of Cloud",
                    "RSSI",
                ],
                "person_locations": ["France"],
                "per_page": 8,
            },
            timeout=8.0,
        )
        if resp.status_code != 200:
            return []
        results: list[dict[str, Any]] = []
        for p in resp.json().get("people", []):
            email = (p.get("email") or "").strip().lower()
            if not email or is_personal_email(email):
                continue
            results.append(
                {
                    "email": email,
                    "full_name": (p.get("name") or "").strip(),
                    "role": (p.get("title") or "Contact RH / IT").strip(),
                    "confidence": 88 if p.get("email_status") == "verified" else 74,
                    "linkedin_url": p.get("linkedin_url") or None,
                }
            )
        return results
    except Exception:
        return []

"""
ProfileMatcher: Intelligent offer-to-candidate compatibility scorer (0–100) anchored on the
candidate's verified CV (`data/my_cv.pdf`) and strict hard-constraint filters.

Hard Rejections (score = 0, accepted = False):
  1. Outside Île-de-France (only 75, 77, 78, 91, 92, 93, 94, 95 accepted).
  2. Any ESN / consulting / staffing / prestation firm.
  3. Pure web front-end / integrator roles.
  4. PhD / Doctorat or senior CDI (+5 years experience) roles incompatible with a 3-year
     ESME engineering apprenticeship (Bac+3 -> Bac+5).

Score breakdown (0–100):
  - Target engineering domain alignment (0–32 pts)
  - Verified technical stack intersection with `data/my_cv.pdf` (0–38 pts)
  - Apprenticeship 24–36 months / Rentrée 2027 / Engineering cycle fit (0–20 pts)
  - Verified final-client IDF quality bonus (0–10 pts)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.config import Settings, get_settings
from app.filters import AntiESNFilter, ESNCheckResult, GeoCheckResult, IDFGeoFilter, RoleCheckResult, RoleFilter
from app.llm import LocalLLMClient
from app.services.cv_parser import KNOWN_TECHNOLOGIES, ParsedCV, normalize_text

# Reject senior CDI / PhD roles that are clearly NOT Bac+3 -> Bac+5 engineering apprenticeships
SENIOR_OR_PHD_PATTERNS = [
    r"\b(?:doctorat|ph\.?d\.?|post[\s-]?doc|chercheur\s+confirm[ée])\b",
    r"\b(?:[5-9]|1\d)\s*\+?\s*(?:ans|years?)\s+d['’]?exp[ée]rience",
    r"\bminimum\s+(?:[5-9]|1\d)\s*(?:ans|years?)",
    r"\b(?:staff|principal|lead\s+architect|head\s+of|vp\s+of|directeur|director)\b",
]

APPRENTICESHIP_PATTERNS = (
    "alternance",
    "alternant",
    "apprenti",
    "apprentissage",
    "apprentice",
    "apprenticeship",
    "contrat d'apprentissage",
    "work-study",
)


def extract_contract_metadata(title: str, description: str) -> tuple[str | None, str | None]:
    """Extract contract duration (e.g. '24-36 mois') and target start date (e.g. 'Septembre 2027') from full text."""
    text = f"{title} {description}"
    norm = normalize_text(text)

    duration: str | None = None
    if re.search(r"\b(?:36\s*mois|3\s*ans|24\s*[àa-]\s*36\s*mois|2\s*[àa-]\s*3\s*ans)\b", norm):
        duration = "36 mois (3 ans)"
    elif re.search(r"\b(?:24\s*mois|2\s*ans)\b", norm):
        duration = "24 mois (2 ans)"
    elif re.search(r"\b(?:12\s*mois|1\s*an)\b", norm):
        duration = "12 mois (1 an)"

    start_date: str | None = None
    m_date = re.search(
        r"\b(septembre|octobre|janvier|f[ée]vrier|mars|avril|mai|juin|rentr[ée]e)\s*(202[6-8])\b",
        text,
        flags=re.IGNORECASE,
    )
    if m_date:
        start_date = f"{m_date.group(1).capitalize()} {m_date.group(2)}"
    elif "2027" in norm:
        start_date = "2027"
    elif "2026" in norm:
        start_date = "2026"

    return duration, start_date


def _extract_techs(text: str) -> list[str]:
    norm = normalize_text(text)
    found: list[str] = []
    for tech in KNOWN_TECHNOLOGIES:
        nt = normalize_text(tech)
        if nt and re.search(rf"(?<![a-z0-9]){re.escape(nt)}(?![a-z0-9])", norm):
            found.append(tech)
    return found


@dataclass
class ProfileMatchResult:
    is_eligible: bool
    passes_threshold: bool
    match_score: int
    match_reason: str
    rejected_by: str | None = None
    geo: GeoCheckResult | None = None
    esn: ESNCheckResult | None = None
    role: RoleCheckResult | None = None
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    contract_duration: str | None = None
    start_date_detected: str | None = None


class ProfileMatcher:
    """Evaluates raw offers against hard constraints and computes a 0-100 profile compatibility score."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
        geo_filter: IDFGeoFilter | None = None,
        anti_esn_filter: AntiESNFilter | None = None,
        role_filter: RoleFilter | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client
        self.geo_filter = geo_filter or IDFGeoFilter()
        self.anti_esn = anti_esn_filter or AntiESNFilter(llm_client=self.llm, settings=self.settings)
        self.role_filter = role_filter or RoleFilter()

    def evaluate(
        self,
        company: str,
        title: str,
        location: str,
        description: str,
        source_cv: ParsedCV,
        min_score: int | None = None,
    ) -> ProfileMatchResult:
        threshold = self.settings.min_match_score if min_score is None else min_score
        norm_title = normalize_text(title)
        norm_full = normalize_text(f"{title} {description}")

        # 1. Hard Constraint #1: Île-de-France ONLY
        geo = self.geo_filter.check(location, description)
        if not geo.is_valid_idf:
            return ProfileMatchResult(
                is_eligible=False,
                passes_threshold=False,
                match_score=0,
                match_reason=f"Rejet géographique : {geo.reason}",
                rejected_by="GEO_IDF",
                geo=geo,
            )

        # 2. Hard Constraint #2: ZERO ESN / Consulting / Prestation
        esn = self.anti_esn.evaluate(company, title, description)
        if not esn.is_allowed:
            return ProfileMatchResult(
                is_eligible=False,
                passes_threshold=False,
                match_score=0,
                match_reason=f"Rejet Anti-ESN : {esn.reason}",
                rejected_by="ANTI_ESN",
                geo=geo,
                esn=esn,
            )

        # 3. Hard Constraint #3: Senior CDI (+5 ans) or PhD rejection
        is_apprenticeship = any(kw in norm_full for kw in APPRENTICESHIP_PATTERNS)
        for pat in SENIOR_OR_PHD_PATTERNS:
            if re.search(pat, norm_title) or (not is_apprenticeship and re.search(pat, norm_full)):
                return ProfileMatchResult(
                    is_eligible=False,
                    passes_threshold=False,
                    match_score=0,
                    match_reason="Rejet niveau : poste Senior (+5 ans d'expérience CDI) ou Doctorat/PhD incompatible avec une alternance ingénieur ESME.",
                    rejected_by="SENIOR_OR_PHD",
                    geo=geo,
                    esn=esn,
                )

        # 4. Hard Constraint #4: Role exclusion (no pure front-end web) & 5 target domains
        role = self.role_filter.check(title, description)
        if not role.is_allowed:
            return ProfileMatchResult(
                is_eligible=False,
                passes_threshold=False,
                match_score=0,
                match_reason=f"Rejet rôle/domaine : {role.reason}",
                rejected_by="ROLE",
                geo=geo,
                esn=esn,
                role=role,
            )

        # 5. Compute transparent 0-100 compatibility score
        duration, start_date = extract_contract_metadata(title, description)
        offer_techs = _extract_techs(f"{title} {description}")
        verified_norm = {normalize_text(t): t for t in source_cv.verified_technologies}

        matched_skills: list[str] = []
        missing_skills: list[str] = []
        for tech in offer_techs:
            nt = normalize_text(tech)
            if nt in verified_norm:
                if verified_norm[nt] not in matched_skills:
                    matched_skills.append(verified_norm[nt])
            elif tech not in missing_skills:
                missing_skills.append(tech)

        # (a) Domain alignment (0-32 pts): extra weight for domains strongest on candidate's CV
        strong_domains = {
            "Cloud & Infrastructure Réseau": 32,
            "Cybersécurité": 31,
            "Data Engineering": 29,
            "Énergie / Smart Grids": 30,
            "Systèmes Embarqués": 27,
        }
        domain_pts = strong_domains.get(role.domain, 26)

        # (b) Technical skills overlap with real CV (0-38 pts)
        if offer_techs:
            overlap_ratio = len(matched_skills) / len(offer_techs)
            # Reward both ratio and absolute matched count so rich descriptions aren't unfairly penalized
            tech_pts = min(38, round(overlap_ratio * 26 + min(len(matched_skills), 6) * 2.5))
        else:
            tech_pts = 24  # Offer description didn't list explicit stack keywords

        # (c) Apprenticeship / 24-36 mois / Rentrée 2027 / Engineering fit (0-20 pts)
        contract_pts = 0
        if is_apprenticeship:
            contract_pts += 12
        if duration in ("36 mois (3 ans)", "24 mois (2 ans)"):
            contract_pts += 5
        elif duration == "12 mois (1 an)":
            contract_pts -= 4  # Less ideal than 2-3 year engineering apprenticeship
        if "2027" in norm_full:
            contract_pts += 3
        if any(k in norm_full for k in ("ingenieur", "bac+3", "bac+4", "bac+5", "master", "cycle ingenieur")):
            contract_pts += 2
        contract_pts = max(0, min(20, contract_pts))

        # (d) Verified Final Client & IDF hub quality (0-10 pts)
        client_pts = 10 if "Grand Groupe" in esn.company_badge else 8

        total_score = max(0, min(100, int(domain_pts + tech_pts + contract_pts + client_pts)))

        # Build human-readable justification for the dashboard tooltip
        positives: list[str] = [f"Domaine cible : {role.domain} ({domain_pts}/32)"]
        if matched_skills:
            positives.append(f"Compétences CV alignées : {', '.join(matched_skills[:6])}")
        if is_apprenticeship:
            dur_txt = f" ({duration})" if duration else ""
            start_txt = f" · {start_date}" if start_date else ""
            positives.append(f"Format alternance validé{dur_txt}{start_txt}")
        positives.append(f"{esn.company_badge} ({geo.city} {geo.department_code})")

        gaps_txt = (
            f" | Écarts à préparer : {', '.join(missing_skills[:4])}"
            if missing_skills
            else " | Aucun écart technique majeur détecté"
        )
        reason = " · ".join(positives) + gaps_txt

        return ProfileMatchResult(
            is_eligible=True,
            passes_threshold=(total_score >= threshold),
            match_score=total_score,
            match_reason=reason,
            geo=geo,
            esn=esn,
            role=role,
            matched_skills=matched_skills,
            missing_skills=missing_skills,
            contract_duration=duration,
            start_date_detected=start_date,
        )

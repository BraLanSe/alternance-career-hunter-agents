"""
Technical email verification & confidence scoring service using `dnspython` (RFC syntax,
DNS MX resolution, catch-all heuristics, and strict RGPD personal-email rejection).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.services.osint_search import is_generic_hr_email, is_personal_email

RFC_EMAIL_RE = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z]{2,12})+$"
)

# Statuses
STATUS_VERIFIED = "VERIFIED"
STATUS_LIKELY_PATTERN = "LIKELY_PATTERN"
STATUS_GENERIC_HR = "GENERIC_HR"
STATUS_UNVERIFIED = "UNVERIFIED"


@dataclass(frozen=True)
class EmailVerificationResult:
    email: str
    is_valid_syntax: bool
    is_corporate: bool
    has_mx: bool
    mx_hosts: list[str]
    is_catch_all_suspected: bool
    confidence_score: int
    verification_status: str
    reason: str


@lru_cache(maxsize=256)
def resolve_mx_records(domain: str, timeout: float = 3.5) -> tuple[bool, tuple[str, ...]]:
    """Resolve DNS MX records for `domain` via dnspython. Returns (has_mx, mx_hosts)."""
    dom = (domain or "").strip().lower()
    if not dom:
        return False, ()
    try:
        import dns.resolver

        resolver = dns.resolver.Resolver()
        resolver.timeout = timeout
        resolver.lifetime = timeout
        answers = resolver.resolve(dom, "MX")
        hosts = tuple(
            sorted(str(r.exchange).rstrip(".").lower() for r in answers if getattr(r, "exchange", None))
        )
        return (len(hosts) > 0), hosts
    except Exception:
        return False, ()


def detect_catch_all_hint(mx_hosts: tuple[str, ...] | list[str]) -> bool:
    """Heuristic check for enterprise gateways that frequently accept-all at RCPT time (Proofpoint/Mimecast)."""
    joined = " ".join(mx_hosts).lower()
    return any(gw in joined for gw in ("pphosted.com", "mimecast.com", "messagelabs.com"))


def compute_priority_rank(
    department_target: str,
    verification_status: str,
    is_generic: bool = False,
) -> int:
    """
    Priority ranking per company:
      1 = Nominative HR / Campus Manager (VERIFIED or LIKELY_PATTERN)
      2 = Nominative IT Manager (Cloud/Cyber/Data/SI) (VERIFIED or LIKELY_PATTERN)
      3 = Verified dedicated Generic HR inbox (GENERIC_HR)
      4 = Unverified (never used for auto-send)
    """
    if verification_status == STATUS_UNVERIFIED:
        return 4
    if is_generic or verification_status == STATUS_GENERIC_HR:
        return 3
    if "rh" in (department_target or "").lower() or "campus" in (department_target or "").lower():
        return 1
    return 2


def verify_corporate_email(
    email: str,
    evidence: str = "inferred",  # "public_page" | "api_verified" | "confirmed_pattern" | "inferred"
    mx_checker=resolve_mx_records,
) -> EmailVerificationResult:
    """
    Verify syntax, enforce corporate-only RGPD rule, check DNS MX records via `dnspython`,
    and compute a 0–100 confidence score + verification status.
    """
    clean_email = (email or "").strip().lower()

    if not RFC_EMAIL_RE.match(clean_email):
        return EmailVerificationResult(
            email=clean_email,
            is_valid_syntax=False,
            is_corporate=False,
            has_mx=False,
            mx_hosts=[],
            is_catch_all_suspected=False,
            confidence_score=0,
            verification_status=STATUS_UNVERIFIED,
            reason="Syntaxe RFC invalide.",
        )

    if is_personal_email(clean_email):
        return EmailVerificationResult(
            email=clean_email,
            is_valid_syntax=True,
            is_corporate=False,
            has_mx=False,
            mx_hosts=[],
            is_catch_all_suspected=False,
            confidence_score=0,
            verification_status=STATUS_UNVERIFIED,
            reason="Rejet RGPD strict : adresse personnelle / webmail grand public interdite.",
        )

    domain = clean_email.split("@", 1)[1]
    has_mx, mx_hosts_tuple = mx_checker(domain)
    mx_hosts = list(mx_hosts_tuple)
    catch_all = detect_catch_all_hint(mx_hosts)

    if not has_mx:
        return EmailVerificationResult(
            email=clean_email,
            is_valid_syntax=True,
            is_corporate=True,
            has_mx=False,
            mx_hosts=[],
            is_catch_all_suspected=False,
            confidence_score=20,
            verification_status=STATUS_UNVERIFIED,
            reason=f"Aucun enregistrement DNS MX valide trouvé pour '{domain}'.",
        )

    generic = is_generic_hr_email(clean_email)

    if evidence == "api_verified":
        score = 92 if not catch_all else 86
        status = STATUS_GENERIC_HR if generic else STATUS_VERIFIED
        reason = f"Adresse confirmée via API d'enrichissement + MX valide ({mx_hosts[0]})."
    elif evidence == "public_page":
        score = 88 if not generic else 82
        status = STATUS_GENERIC_HR if generic else STATUS_VERIFIED
        reason = f"Adresse publiée sur page publique officielle + MX valide ({mx_hosts[0]})."
    elif evidence == "confirmed_pattern":
        score = 78 if not catch_all else 74
        status = STATUS_GENERIC_HR if generic else STATUS_LIKELY_PATTERN
        reason = f"Format de domaine confirmé + MX valide ({mx_hosts[0]})."
    else:
        # Unconfirmed guessed pattern -> kept below 70 threshold so it is NEVER auto-sent!
        score = 52
        status = STATUS_UNVERIFIED
        reason = f"Schéma de domaine non confirmé publiquement (MX présent : {mx_hosts[0]}) — bloqué en envoi auto."

    return EmailVerificationResult(
        email=clean_email,
        is_valid_syntax=True,
        is_corporate=True,
        has_mx=True,
        mx_hosts=mx_hosts,
        is_catch_all_suspected=catch_all,
        confidence_score=score,
        verification_status=status,
        reason=reason,
    )

"""Backend services package (CV ingestion, ATS fidelity fact-checker)."""

from app.services.cv_parser import (
    FactCheckResult,
    ParsedCV,
    extract_text_from_file,
    fact_check_cv,
    load_source_cv,
    parse_cv_file,
    parse_cv_text,
)
from app.services.email_enricher import generate_candidate_email, infer_domain_pattern, normalize_name_part
from app.services.email_verifier import EmailVerificationResult, resolve_mx_records, verify_corporate_email
from app.services.osint_search import extract_company_domain, is_generic_hr_email, is_personal_email
from app.services.profile_matcher import ProfileMatcher, ProfileMatchResult

__all__ = [
    "EmailVerificationResult",
    "FactCheckResult",
    "ParsedCV",
    "ProfileMatcher",
    "ProfileMatchResult",
    "extract_company_domain",
    "extract_text_from_file",
    "fact_check_cv",
    "generate_candidate_email",
    "infer_domain_pattern",
    "is_generic_hr_email",
    "is_personal_email",
    "load_source_cv",
    "normalize_name_part",
    "parse_cv_file",
    "parse_cv_text",
    "resolve_mx_records",
    "verify_corporate_email",
]

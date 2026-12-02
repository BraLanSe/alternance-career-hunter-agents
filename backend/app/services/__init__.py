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
from app.services.profile_matcher import ProfileMatcher, ProfileMatchResult

__all__ = [
    "FactCheckResult",
    "ParsedCV",
    "ProfileMatcher",
    "ProfileMatchResult",
    "extract_text_from_file",
    "fact_check_cv",
    "load_source_cv",
    "parse_cv_file",
    "parse_cv_text",
]

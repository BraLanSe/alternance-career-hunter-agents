"""Central configuration and domain constants (100% live production mode by default)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

IDF_DEPARTMENTS: dict[str, str] = {
    "75": "Paris",
    "77": "Seine-et-Marne",
    "78": "Yvelines",
    "91": "Essonne",
    "92": "Hauts-de-Seine",
    "93": "Seine-Saint-Denis",
    "94": "Val-de-Marne",
    "95": "Val-d'Oise",
}

TARGET_DOMAINS: list[str] = [
    "Cybersécurité",
    "Cloud & Infrastructure Réseau",
    "Systèmes Embarqués",
    "Data Engineering",
    "Énergie / Smart Grids",
]

SMIC_MONTHLY_GROSS_EUR = 1802.0


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_mode: str = "live"  # Production live mode by default — zero mock seeding!
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    database_path: str = str(PROJECT_ROOT / "applications.db")

    # Single source of truth CV paths (gitignored)
    my_cv_pdf_path: str = str(PROJECT_ROOT / "data" / "my_cv.pdf")
    my_cv_docx_path: str = str(PROJECT_ROOT / "data" / "my_cv.docx")
    master_profile_path: str = str(PROJECT_ROOT / "data" / "master_profile.json")
    master_profile_fallback_path: str = str(PROJECT_ROOT / "data" / "master_profile.example.json")

    esn_blacklist_path: str = str(PROJECT_ROOT / "data" / "esn_blacklist.json")
    target_companies_idf_path: str = str(PROJECT_ROOT / "data" / "target_companies_idf.json")
    esme_school_info_path: str = str(PROJECT_ROOT / "data" / "esme_school_info.json")
    output_dir: str = str(PROJECT_ROOT / "output")

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout_seconds: int = 25

    # Local persistent Chromium profile (gitignored — stores user's authenticated cookies)
    browser_profile_dir: str = str(PROJECT_ROOT / "browser_profile")
    playwright_headless: bool = True
    playwright_auto_submit: bool = True

    # Gmail API OAuth2 settings (never commit credentials.json or token.json!)
    gmail_credentials_path: str = str(PROJECT_ROOT / "credentials.json")
    gmail_token_path: str = str(PROJECT_ROOT / "token.json")
    gmail_followup_days: int = 14
    auto_send_emails: bool = False
    max_daily_emails: int = 20
    email_min_delay_seconds: int = 15
    email_max_delay_seconds: int = 45

    # Academic target profile (ESME — 3-year engineering apprenticeship starting September 2027)
    academic_school_short: str = "ESME"
    academic_school_full: str = "ESME (École Spéciale de Mécanique et d'Électricité)"
    academic_program: str = "Cycle Ingénieur — Alternance 3 ans — Rentrée Septembre 2027"

    # Intelligent Profile Matcher threshold (only auto-apply when match_score >= min_match_score)
    min_match_score: int = 70
    confirmations_dir: str = str(PROJECT_ROOT / "output" / "confirmations")

    # Agent_ContactFinder OSINT & anti-bounce verification thresholds
    min_email_confidence: int = 70
    hunter_api_key: str = ""
    apollo_api_key: str = ""
    snov_api_key: str = ""

    scout_interval_minutes: int = 360
    mail_sync_interval_minutes: int = 30
    enable_scheduler: bool = True

    def resolve_path(self, raw: str) -> Path:
        p = Path(raw)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        return p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def load_master_profile(settings: Settings | None = None) -> dict[str, Any]:
    """
    Load candidate profile using data/my_cv.pdf or data/my_cv.docx as the single source of truth.
    Falls back to data/master_profile.json or anonymized master_profile.example.json only if no CV file exists.
    """
    from app.services.cv_parser import load_source_cv

    cfg = settings or get_settings()
    parsed = load_source_cv(cfg)
    if parsed is not None:
        return parsed.to_profile_dict()

    primary = cfg.resolve_path(cfg.master_profile_path)
    fallback = cfg.resolve_path(cfg.master_profile_fallback_path)
    target = primary if primary.exists() else fallback
    if not target.exists():
        raise FileNotFoundError(
            f"Aucun CV trouvé ({cfg.my_cv_pdf_path} / {cfg.my_cv_docx_path}) ni profil ({primary})."
        )
    with target.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
        data["_source_file"] = str(target)
        return data


def ensure_output_dir(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    out = cfg.resolve_path(cfg.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    return out


def load_esme_school_info(settings: Settings | None = None) -> dict[str, Any]:
    """Load official ESME engineering school metadata and 3-year apprenticeship calendar."""
    cfg = settings or get_settings()
    path = cfg.resolve_path(cfg.esme_school_info_path)
    if not path.exists():
        return {
            "school_name": "ESME (École Spéciale de Mécanique et d'Électricité)",
            "short_name": "ESME",
            "display_name": "ESME – École d'Ingénieurs Généraliste",
            "campus": "Paris / Ivry-sur-Seine",
            "target_period": "09/2027 – 06/2030 (Prévu)",
            "specialization": "Développement des SI, Cloud, Data, Cybersécurité et Réseau",
            "accreditation": "Diplôme d'Ingénieur (Bac+5, Grade de Master) habilité par la CTI",
            "funding": "Prise en charge par l'OPCO",
        }
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)

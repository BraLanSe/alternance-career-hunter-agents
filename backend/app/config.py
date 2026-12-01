"""Central configuration and domain constants."""

from __future__ import annotations

import json
import os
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

# French statutory apprenticeship minimums (base SMIC ~1801.80 EUR brut/month, 2025-2026)
# Plus typical large-enterprise collective agreement uplift (Metallurgie / Syntec / Banque / IEG)
SMIC_MONTHLY_GROSS_EUR = 1802.0


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_mode: str = "demo"  # "demo" | "live"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    database_path: str = str(PROJECT_ROOT / "applications.db")
    master_profile_path: str = str(PROJECT_ROOT / "data" / "master_profile.json")
    master_profile_fallback_path: str = str(PROJECT_ROOT / "data" / "master_profile.example.json")
    esn_blacklist_path: str = str(PROJECT_ROOT / "data" / "esn_blacklist.json")
    output_dir: str = str(PROJECT_ROOT / "output")

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout_seconds: int = 20

    playwright_headless: bool = True
    playwright_auto_submit: bool = False

    gmail_credentials_path: str = str(PROJECT_ROOT / "credentials.json")
    gmail_token_path: str = str(PROJECT_ROOT / "token.json")
    gmail_followup_days: int = 14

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
    """Load local master_profile.json or gracefully fall back to master_profile.example.json."""
    cfg = settings or get_settings()
    primary = cfg.resolve_path(cfg.master_profile_path)
    fallback = cfg.resolve_path(cfg.master_profile_fallback_path)
    target = primary if primary.exists() else fallback
    if not target.exists():
        raise FileNotFoundError(
            f"Neither master profile ({primary}) nor fallback ({fallback}) exists."
        )
    with target.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def ensure_output_dir(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    out = cfg.resolve_path(cfg.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    return out

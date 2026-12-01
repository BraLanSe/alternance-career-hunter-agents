"""Zero-ESN filter: evolutive blacklist + prestation phrase detector + Ollama AI classifier."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.llm import LocalLLMClient


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


@dataclass(frozen=True)
class ESNCheckResult:
    is_allowed: bool
    is_esn: bool
    classification: str  # "FINAL_CLIENT" | "ESN_BLACKLIST" | "ESN_PRESTATION_MARKER" | "ESN_AI_CLASSIFIED"
    company_badge: str
    reason: str
    matched_rule: str | None = None


class AntiESNFilter:
    """Blocks ESN, consulting firms, and staffing/prestation offers with deterministic + LLM layers."""

    def __init__(
        self,
        blacklist_path: str | Path | None = None,
        llm_client: LocalLLMClient | None = None,
        use_llm: bool = True,
        settings: Settings | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.blacklist_path = (
            Path(blacklist_path) if blacklist_path else cfg.resolve_path(cfg.esn_blacklist_path)
        )
        self.llm = llm_client
        self.use_llm = use_llm
        self._data: dict[str, list[str]] = self._load_file()

    def _load_file(self) -> dict[str, list[str]]:
        if not self.blacklist_path.exists():
            return {
                "blacklisted_companies": [],
                "prestation_phrases": [],
                "whitelist_final_clients": [],
            }
        with self.blacklist_path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return {
            "blacklisted_companies": list(raw.get("blacklisted_companies", [])),
            "prestation_phrases": list(raw.get("prestation_phrases", [])),
            "whitelist_final_clients": list(raw.get("whitelist_final_clients", [])),
        }

    def reload(self) -> dict[str, list[str]]:
        self._data = self._load_file()
        return self._data

    def get_config(self) -> dict[str, list[str]]:
        return {
            "blacklisted_companies": list(self._data["blacklisted_companies"]),
            "prestation_phrases": list(self._data["prestation_phrases"]),
            "whitelist_final_clients": list(self._data["whitelist_final_clients"]),
        }

    def save_config(
        self,
        blacklisted_companies: list[str] | None = None,
        prestation_phrases: list[str] | None = None,
        whitelist_final_clients: list[str] | None = None,
    ) -> dict[str, list[str]]:
        if blacklisted_companies is not None:
            self._data["blacklisted_companies"] = sorted(
                {c.strip() for c in blacklisted_companies if c.strip()}, key=str.lower
            )
        if prestation_phrases is not None:
            self._data["prestation_phrases"] = sorted(
                {p.strip() for p in prestation_phrases if p.strip()}, key=str.lower
            )
        if whitelist_final_clients is not None:
            self._data["whitelist_final_clients"] = sorted(
                {w.strip() for w in whitelist_final_clients if w.strip()}, key=str.lower
            )
        self.blacklist_path.parent.mkdir(parents=True, exist_ok=True)
        with self.blacklist_path.open("w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, ensure_ascii=False)
        return self.get_config()

    def add_blacklisted_company(self, company_name: str) -> dict[str, list[str]]:
        companies = list(self._data["blacklisted_companies"])
        if company_name.strip():
            companies.append(company_name.strip())
        return self.save_config(blacklisted_companies=companies)

    def remove_blacklisted_company(self, company_name: str) -> dict[str, list[str]]:
        target = _normalize(company_name)
        companies = [
            c for c in self._data["blacklisted_companies"] if _normalize(c) != target
        ]
        return self.save_config(blacklisted_companies=companies)

    def evaluate(
        self,
        company: str,
        title: str = "",
        description: str = "",
    ) -> ESNCheckResult:
        norm_company = _normalize(company)
        norm_text = _normalize(f"{title} {description}")

        # 1. Exact/token match against evolutive ESN blacklist
        for blocked in self._data["blacklisted_companies"]:
            norm_blocked = _normalize(blocked)
            if not norm_blocked:
                continue
            # Use word boundary matching so short names like "Open" or "SII" don't false-positive on "OpenAI"
            pattern = rf"(?:^|\b){re.escape(norm_blocked)}(?:\b|$)"
            if re.search(pattern, norm_company):
                return ESNCheckResult(
                    is_allowed=False,
                    is_esn=True,
                    classification="ESN_BLACKLIST",
                    company_badge="ESN / Conseil (Bloquée)",
                    reason=f"Entreprise présente sur la liste noire ESN : '{blocked}'.",
                    matched_rule=blocked,
                )

        # 2. Check consulting / staffing company name suffixes (e.g. "XYZ Consulting", "ABC ESN")
        if re.search(
            r"\b(consulting|advisory|esn|ssii|staffing|interim|recrutement)\b",
            norm_company,
        ):
            # Unless explicitly whitelisted as a final client
            if not self._is_whitelisted(norm_company):
                return ESNCheckResult(
                    is_allowed=False,
                    is_esn=True,
                    classification="ESN_BLACKLIST",
                    company_badge="Cabinet / Conseil (Bloqué)",
                    reason=f"Nom d'entreprise contenant un marqueur de conseil/prestation : '{company}'.",
                    matched_rule="company_suffix",
                )

        # 3. Check prestation / outsourcing phrases in offer title + description
        for phrase in self._data["prestation_phrases"]:
            norm_phrase = _normalize(phrase)
            if norm_phrase and norm_phrase in norm_text:
                return ESNCheckResult(
                    is_allowed=False,
                    is_esn=True,
                    classification="ESN_PRESTATION_MARKER",
                    company_badge="Prestation / Régie (Bloquée)",
                    reason=f"Marqueur de prestation détecté dans l'annonce : « {phrase} ».",
                    matched_rule=phrase,
                )

        # 4. Known final clients / CAC40 / ETI whitelist shortcut
        if self._is_whitelisted(norm_company):
            return ESNCheckResult(
                is_allowed=True,
                is_esn=False,
                classification="FINAL_CLIENT",
                company_badge="Client Final / Grand Groupe",
                reason=f"Client final vérifié : '{company}'.",
            )

        # 5. Optional AI classification via local Ollama for unknown companies
        if self.use_llm and self.llm is not None and self.llm.is_available():
            ai_verdict = self._classify_with_ollama(company, title, description)
            if ai_verdict is not None:
                is_esn = bool(ai_verdict.get("is_esn", False))
                confidence = float(ai_verdict.get("confidence", 0.5))
                reason = str(ai_verdict.get("reason", "Analyse IA Ollama"))
                if is_esn and confidence >= 0.65:
                    return ESNCheckResult(
                        is_allowed=False,
                        is_esn=True,
                        classification="ESN_AI_CLASSIFIED",
                        company_badge="ESN détectée par IA",
                        reason=f"Classifieur IA Ollama : {reason}",
                        matched_rule="ollama_classifier",
                    )

        return ESNCheckResult(
            is_allowed=True,
            is_esn=False,
            classification="FINAL_CLIENT",
            company_badge="Client Final / ETI",
            reason="Aucun signal ESN ou de prestation détecté — entreprise retenue comme client final.",
        )

    def _is_whitelisted(self, norm_company: str) -> bool:
        for allowed in self._data["whitelist_final_clients"]:
            norm_allowed = _normalize(allowed)
            if norm_allowed and re.search(rf"(?:^|\b){re.escape(norm_allowed)}(?:\b|$)", norm_company):
                return True
        return False

    def _classify_with_ollama(
        self, company: str, title: str, description: str
    ) -> dict[str, Any] | None:
        if self.llm is None:
            return None
        prompt = (
            "Détermine si cette offre d'alternance est publiée par une ESN, un cabinet de conseil, "
            "un cabinet de recrutement ou une société de prestation en régie (is_esn=true), "
            "ou bien par un client final / grand groupe / ETI / éditeur produit (is_esn=false).\n"
            "Réponds UNIQUEMENT en JSON : {\"is_esn\": bool, \"confidence\": 0.0-1.0, \"reason\": \"...\"}.\n\n"
            f"Entreprise : {company}\n"
            f"Poste : {title}\n"
            f"Description : {description[:1200]}"
        )
        return self.llm.generate_json(
            prompt=prompt,
            system="Tu es un expert RH tech français strict qui bloque toutes les ESN et sociétés de conseil.",
            temperature=0.0,
        )

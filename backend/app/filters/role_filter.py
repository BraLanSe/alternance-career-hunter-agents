"""Role filter: excludes pure web front-end/integrator roles and classifies target engineering domains."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


EXCLUDED_ROLE_PATTERNS = [
    r"\bintegrateur\s+(web|html|css)\b",
    r"\bdeveloppeur\s+front[\s-]?end\b",
    r"\bfront[\s-]?end\s+developer\b",
    r"\bdeveloppeur\s+web\s+(front|junior|wordpress|shopify|prestashop)\b",
    r"\bwebmaster\b",
    r"\bui[\s/]ux\s+designer\b",
    r"\bux[\s/]ui\s+designer\b",
    r"\bwebdesigner\b",
    r"\bdeveloppeur\s+(react|vue|angular|wordpress|drupal|webflow|bubble)\b",
    r"\bcommunity\s+manager\b",
    r"\bcommercial\b",
    r"\bbusiness\s+developer\b",
    r"\bcategory\s+(?:specialist|manager)\b",
    r"\b(?:acheteur|achats|procurement|sourcing)\b",
    r"\b(?:juriste|avocat|legal|compliance\s+officer)\b",
    r"\b(?:comptable|comptabilite|audit\s+financier|controleur\s+de\s+gestion|finance\s+analyst)\b",
    r"\b(?:ressources\s+humaines|charge\s+de\s+recrutement|talent\s+acquisition|hr\s+partner)\b",
    r"\b(?:marketing|communication|relations\s+publiques|brand\s+manager)\b",
    r"\b(?:account\s+executive|account\s+manager|sales\s+representative)\b",
]

DOMAIN_KEYWORDS: dict[str, list[str]] = {
    "Cybersécurité": [
        "cyber",
        "cybersecurite",
        "soc",
        "siem",
        "cert",
        "csirt",
        "pentest",
        "secops",
        "devsecops",
        "iam",
        "securite des systemes",
        "securite reseau",
        "rssi",
        "anssi",
        "iso 27001",
        "zero trust",
        "blue team",
        "red team",
        "edr",
        "firewall",
        "vulnerability",
    ],
    "Énergie / Smart Grids": [
        "smart grid",
        "smart grids",
        "reseau electrique",
        "scada",
        "energie",
        "electrique",
        "nucleaire",
        "renouvelable",
        "photovoltaique",
        "eolien",
        "poste source",
        "microgrid",
        "conduite de reseau",
        "teleconduite",
        "compteur communicant",
        "hydrogene",
        "pilotage energetique",
        "rte",
        "enedis",
    ],
    "Systèmes Embarqués": [
        "embarque",
        "embarques",
        "embedded",
        "firmware",
        "microcontroleur",
        "rtos",
        "freertos",
        "linux embarque",
        "fpga",
        "vhdl",
        "bus can",
        "avionique",
        "temps reel",
        "iot",
        "stm32",
        "arm cortex",
        "yocto",
        "c/c++ embarque",
        "robotique",
    ],
    "Data Engineering": [
        "data engineer",
        "data engineering",
        "ingenieur data",
        "pipeline",
        "etl",
        "elt",
        "spark",
        "airflow",
        "kafka",
        "dbt",
        "snowflake",
        "bigquery",
        "databricks",
        "data warehouse",
        "lakehouse",
        "big data",
        "mlops",
        "plateforme data",
    ],
    "Cloud & Infrastructure Réseau": [
        "cloud",
        "infrastructure",
        "infra",
        "reseau",
        "reseaux",
        "systemes et reseaux",
        "devops",
        "sre",
        "kubernetes",
        "docker",
        "terraform",
        "ansible",
        "linux",
        "aws",
        "azure",
        "gcp",
        "virtualisation",
        "vmware",
        "telecom",
        "5g",
        "backbone",
        "datacenter",
        "plateforme",
    ],
}


@dataclass(frozen=True)
class RoleCheckResult:
    is_allowed: bool
    domain: str
    reason: str


class RoleFilter:
    """Rejects pure web front-end/integrator roles and maps offers to one of the 5 target domains."""

    def check(self, title: str, description: str = "") -> RoleCheckResult:
        norm_title = _normalize(title)
        norm_full = _normalize(f"{title} {description}")

        # 1. Hard exclusion of pure web front-end / integrator roles in title
        for pattern in EXCLUDED_ROLE_PATTERNS:
            if re.search(pattern, norm_title):
                return RoleCheckResult(
                    is_allowed=False,
                    domain="Exclu (Web Front-End)",
                    reason=f"Poste de développement web pur / front-end rejeté : '{title}'.",
                )

        # Also reject if title is strictly "Développeur Web" without any target domain keyword
        if re.search(r"\bdeveloppeur\s+web\b", norm_title) and not any(
            kw in norm_title for kw in ("cyber", "cloud", "data", "embarque", "energie", "devops")
        ):
            return RoleCheckResult(
                is_allowed=False,
                domain="Exclu (Web Pur)",
                reason=f"Poste de développement web pur rejeté : '{title}'.",
            )

        # 2. Score against the 5 target engineering domains (title weighted x3)
        scores: dict[str, int] = {domain: 0 for domain in DOMAIN_KEYWORDS}
        for domain, keywords in DOMAIN_KEYWORDS.items():
            for kw in keywords:
                if kw in norm_title:
                    scores[domain] += 3
                elif kw in norm_full:
                    scores[domain] += 1

        best_domain, best_score = max(scores.items(), key=lambda kv: kv[1])
        if best_score <= 0:
            return RoleCheckResult(
                is_allowed=False,
                domain="Hors périmètre",
                reason="Aucun des 5 domaines cibles (Cyber, Cloud/Infra, Embarqué, Data, Énergie/Smart Grids) détecté.",
            )

        return RoleCheckResult(
            is_allowed=True,
            domain=best_domain,
            reason=f"Domaine cible identifié : {best_domain} (score={best_score}).",
        )

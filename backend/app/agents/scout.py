"""Agent_Scout: Collects engineering apprenticeship offers, estimates salary, and enforces IDF + Zero-ESN + Role filters."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import SMIC_MONTHLY_GROSS_EUR, Settings, get_settings
from app.database import Application, ApplicationStatus, log_agent_event
from app.filters import AntiESNFilter, IDFGeoFilter, RoleFilter
from app.llm import LocalLLMClient


@dataclass
class RawJobOffer:
    external_id: str
    company: str
    sector: str
    title: str
    location: str
    description: str
    offer_url: str
    source_portal: str
    ats_type: str
    salary_text: str = ""


def estimate_alternance_salary(
    salary_text: str,
    sector: str = "",
    age: int = 22,
    year_in_cycle: int = 1,
) -> tuple[float, float, bool, str]:
    """
    Parse explicit gross monthly/annual salary from an offer, or estimate it using the
    French statutory apprenticeship grid (age + year) + collective agreement uplift.
    Returns (monthly_gross, annual_gross, is_estimated, note).
    """
    cleaned = (salary_text or "").replace("\u202f", " ").replace("\u00a0", " ")

    # Try explicit monthly EUR extraction e.g. "1 650 € / mois" or "1550€ - 1750€ brut/mois"
    monthly_matches = re.findall(
        r"(\d[\d\s]{2,4})\s*(?:€|eur)\s*(?:brut\s*)?(?:/|par\s*)?(?:mois|mensuel)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if monthly_matches:
        vals = [float(re.sub(r"\s+", "", m)) for m in monthly_matches]
        vals = [v for v in vals if 800 <= v <= 4500]
        if vals:
            monthly = round(sum(vals) / len(vals), 0)
            return monthly, round(monthly * 12, 0), False, "Rémunération précisée dans l'offre"

    # Try explicit annual EUR extraction e.g. "21 000 € / an" or "21k€"
    k_matches = re.findall(r"(\d{2}(?:[.,]\d)?)\s*k\s*€", cleaned, flags=re.IGNORECASE)
    if k_matches:
        vals = [float(m.replace(",", ".")) * 1000 for m in k_matches]
        vals = [v for v in vals if 10000 <= v <= 55000]
        if vals:
            annual = round(sum(vals) / len(vals), 0)
            return round(annual / 12, 0), annual, False, "Rémunération annuelle précisée dans l'offre"

    annual_matches = re.findall(
        r"(\d{2}\s?\d{3})\s*(?:€|eur)\s*(?:brut\s*)?(?:/|par\s*)?(?:an|annuel)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if annual_matches:
        vals = [float(re.sub(r"\s+", "", m)) for m in annual_matches]
        vals = [v for v in vals if 10000 <= v <= 55000]
        if vals:
            annual = round(sum(vals) / len(vals), 0)
            return round(annual / 12, 0), annual, False, "Rémunération annuelle précisée dans l'offre"

    # Statutory French apprenticeship base rate (21-25 ans: 53% Y1, 61% Y2, 78% Y3; >=26: 100%)
    if age >= 26:
        legal_pct = 1.0
    elif age >= 21:
        legal_pct = {1: 0.53, 2: 0.61}.get(year_in_cycle, 0.78)
    else:
        legal_pct = {1: 0.43, 2: 0.51}.get(year_in_cycle, 0.67)

    # Large-group collective agreement uplift above statutory minimum for Bac+4/5 engineering tracks
    norm_sector = sector.lower()
    if any(k in norm_sector for k in ("énergie", "energie", "smart", "utilities")):
        convention = "Convention IEG / Énergie (majoration Bac+4/5)"
        effective_pct = max(legal_pct, 0.88)
    elif any(k in norm_sector for k in ("banque", "finance", "assurance")):
        convention = "Convention Banque / Assurance (majoration ingénieur)"
        effective_pct = max(legal_pct, 0.90)
    elif any(k in norm_sector for k in ("défense", "aéro", "aero", "industrie", "transport")):
        convention = "Convention Métallurgie (grille ingénieur apprenti)"
        effective_pct = max(legal_pct, 0.85)
    elif any(k in norm_sector for k in ("tech", "cloud", "télécom", "telecom")):
        convention = "Grille Tech Produit / Télécoms (Bac+4/5)"
        effective_pct = max(legal_pct, 0.92)
    else:
        convention = "Grille légale alternance + majoration grand groupe"
        effective_pct = max(legal_pct, 0.80)

    monthly = round(SMIC_MONTHLY_GROSS_EUR * effective_pct, 0)
    annual = round(monthly * 12, 0)
    return monthly, annual, True, f"Estimé — {convention}"


# Curated live-like feed containing BOTH real-world IDF final clients AND noisy traps
# (ESNs, prestation markers, province locations, pure front-end web roles) to verify hard filters in action.
CURATED_FEED_OFFERS: list[RawJobOffer] = [
    RawJobOffer(
        external_id="rte-smartgrid-cyber-92",
        company="RTE (Réseau de Transport d'Électricité)",
        sector="Énergie / Smart Grids",
        title="Alternant Ingénieur Cybersécurité & Réseaux Industriels SCADA (H/F) — Rentrée 2027 (3 ans)",
        location="La Défense (92400) — Hauts-de-Seine",
        salary_text="1 720 € brut/mois + intéressement",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://www.rte-france.com/nous-rejoindre/offres/alternance-cyber-scada-2027",
        description=(
            "Rejoignez la Direction Systèmes d'Information et Télécoms de RTE (opérateur du réseau haute tension) "
            "pour un contrat d'apprentissage de 3 ans dès septembre 2027. Missions : sécurisation des postes "
            "électriques intelligents (Smart Grids), durcissement Linux/Windows, supervision SIEM, segmentation VLAN, "
            "scripts Python/PowerShell d'audit et réponse à incidents en environnement critique OIV."
        ),
    ),
    RawJobOffer(
        external_id="thales-cyber-soc-78",
        company="Thales",
        sector="Défense & Aéronautique",
        title="Apprenti Ingénieur Cybersécurité SOC / Détection & Réponse (H/F) — 24/36 mois",
        location="Élancourt (78990) — Yvelines",
        salary_text="1 680 € brut/mois",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://careers.thalesgroup.com/fr/fr/job/alternance-ingenieur-soc-elancourt-2027",
        description=(
            "Intégré au sein des équipes produits cyber de Thales à Élancourt (78), vous participez au maintien "
            "en condition de sécurité (MCS), à l'écriture de règles de détection SIEM/EDR, à l'automatisation "
            "SOAR en Python et à l'analyse forensique Linux/Active Directory pour nos systèmes critiques."
        ),
    ),
    RawJobOffer(
        external_id="datadog-cloud-infra-75",
        company="Datadog",
        sector="Tech Produit / Cloud",
        title="Apprenti Ingénieur Cloud & Infrastructure Kubernetes / SRE (H/F) — Rentrée Sept 2027",
        location="Paris 9e (75009)",
        salary_text="22 800 € brut/an",
        source_portal="Greenhouse",
        ats_type="greenhouse",
        offer_url="https://careers.datadoghq.com/detail/alternance-cloud-sre-paris-2027",
        description=(
            "Au sein de notre centre R&D produit à Paris (75), vous concevez et exploitez des clusters Linux "
            "et Kubernetes à très grande échelle. Automatisation Terraform/Ansible, observabilité distribuée, "
            "développement d'outillage interne en Python/Go et gestion de la fiabilité réseau."
        ),
    ),
    RawJobOffer(
        external_id="safran-embedded-91",
        company="Safran Electronics & Defense",
        sector="Défense & Aéronautique",
        title="Alternant Ingénieur Systèmes Embarqués Linux & Temps Réel (H/F) — 36 mois",
        location="Massy (91300) — Essonne",
        salary_text="",
        source_portal="SmartRecruiters",
        ats_type="smartrecruiters",
        offer_url="https://www.safran-group.com/fr/offres/alternance-systemes-embarques-massy-2027",
        description=(
            "Pour notre site R&D de Massy (91), vous contribuez au développement de logiciels embarqués critiques "
            "(Linux embarqué Yocto, C/C++, bus CAN/Ethernet temps réel, intégration continue Docker/GitLab CI) "
            "destinés aux calculateurs avioniques et optroniques."
        ),
    ),
    RawJobOffer(
        external_id="bnp-data-eng-93",
        company="BNP Paribas",
        sector="Banque & Finance",
        title="Apprenti Ingénieur Data Engineering & Plateformes Big Data (H/F) — 2 à 3 ans",
        location="Montreuil (93100) — Seine-Saint-Denis",
        salary_text="1 750 € brut/mois",
        source_portal="Welcome to the Jungle",
        ats_type="wttj",
        offer_url="https://www.welcometothejungle.com/fr/companies/bnp-paribas/jobs/alternance-data-engineer-montreuil",
        description=(
            "Au sein de la DSI Groupe BNP Paribas (client final bancaire), vous construisez des pipelines ETL/ELT "
            "robustes en Python, SQL/PostgreSQL, Apache Spark et Airflow conteneurisés sous Docker, avec un fort "
            "enjeu qualité de données et gouvernance sécurisée."
        ),
    ),
    RawJobOffer(
        external_id="enedis-smartgrids-92",
        company="Enedis",
        sector="Énergie / Smart Grids",
        title="Alternant Ingénieur Data & Smart Grids — Pilotage Réseau Électrique (H/F)",
        location="Courbevoie (92400) — Hauts-de-Seine",
        salary_text="",
        source_portal="APEC",
        ats_type="smartrecruiters",
        offer_url="https://www.enedis.fr/recrutement/alternance-ingenieur-smart-grids-courbevoie-2027",
        description=(
            "Rejoignez la Direction Technique d'Enedis pour valoriser les données issues des compteurs "
            "communicants et postes sources. Modélisation de flux énergétiques, Python, PostgreSQL, Docker, "
            "supervision SCADA et automatisation des diagnostics terrain."
        ),
    ),
    RawJobOffer(
        external_id="sncf-reseau-infra-93",
        company="SNCF Réseau",
        sector="Transport & Infrastructures",
        title="Apprenti Ingénieur Infrastructure Réseau & Télécoms Critiques (H/F) — 3 ans",
        location="Saint-Denis (93200)",
        salary_text="1 610 € brut/mois",
        source_portal="HelloWork",
        ats_type="lever",
        offer_url="https://www.emploi.sncf.com/offres/alternance-infra-reseau-telecoms-saint-denis",
        description=(
            "Intégré à la direction Télécoms de SNCF Réseau, vous participez au déploiement et à la "
            "sécurisation des réseaux IP/MPLS, VLAN industriels, supervision Prometheus/Grafana et scripts "
            "d'automatisation Linux/Python pour les infrastructures ferroviaires d'Île-de-France."
        ),
    ),
    RawJobOffer(
        external_id="schneider-embedded-iot-92",
        company="Schneider Electric",
        sector="Énergie / Smart Grids",
        title="Alternant Ingénieur Systèmes Embarqués & IoT Industriel Smart Grid (H/F)",
        location="Rueil-Malmaison (92500)",
        salary_text="1 690 € brut/mois",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://careers.se.com/jobs/alternance-iot-smartgrid-rueil-2027",
        description=(
            "Au siège mondial de Schneider Electric à Rueil-Malmaison, développez des passerelles IoT "
            "énergétiques (Linux embarqué, MQTT, Modbus TCP, Python/Java, cybersécurité embarquée IEC 62443) "
            "pour le pilotage intelligent des bâtiments et microgrids."
        ),
    ),
    RawJobOffer(
        external_id="ovhcloud-sre-75",
        company="OVHcloud",
        sector="Tech Produit / Cloud",
        title="Apprenti Ingénieur Systèmes Linux, Cloud & Automatisation (H/F) — 24/36 mois",
        location="Paris 13e (75013)",
        salary_text="1 700 € brut/mois",
        source_portal="Greenhouse",
        ats_type="greenhouse",
        offer_url="https://careers.ovhcloud.com/jobs/alternance-cloud-linux-paris-2027",
        description=(
            "Participez à l'exploitation et à l'automatisation des infrastructures Cloud souverain OVHcloud. "
            "Stack : Linux Debian/RHEL, Python, Docker, Kubernetes, BGP/TCP-IP, durcissement système et "
            "gestion d'incidents critiques en environnement haute disponibilité."
        ),
    ),
    # ---- INTENTIONAL FILTER TEST TRAPS (must be automatically rejected by Agent_Scout!) ----
    RawJobOffer(
        external_id="trap-capgemini-cyber-92",
        company="Capgemini",
        sector="ESN / Conseil",
        title="Alternant Consultant Cybersécurité SOC (H/F)",
        location="Issy-les-Moulineaux (92130)",
        salary_text="1 500 € brut/mois",
        source_portal="HelloWork",
        ats_type="smartrecruiters",
        offer_url="https://example.com/capgemini-cyber",
        description="Rejoignez notre ESN pour intervenir pour l'un de nos clients grands comptes bancaires.",
    ),
    RawJobOffer(
        external_id="trap-alten-embedded-92",
        company="Alten",
        sector="Conseil Ingénierie",
        title="Alternant Ingénieur Systèmes Embarqués (H/F)",
        location="Boulogne-Billancourt (92100)",
        salary_text="1 480 € brut/mois",
        source_portal="APEC",
        ats_type="workday",
        offer_url="https://example.com/alten-embedded",
        description="Leader du conseil en ingénierie, vous réaliserez une mission chez notre client automobile.",
    ),
    RawJobOffer(
        external_id="trap-stealth-prestation-75",
        company="NovaTech Partners",
        sector="Tech",
        title="Apprenti Ingénieur Cloud DevOps (H/F)",
        location="Paris (75008)",
        salary_text="1 550 € brut/mois",
        source_portal="Welcome to the Jungle",
        ats_type="wttj",
        offer_url="https://example.com/novatech-prestation",
        description=(
            "Cabinet agile en forte croissance, vous interviendrez en régie chez pour l'un de nos clients "
            "grands comptes du secteur énergie sur AWS et Kubernetes."
        ),
    ),
    RawJobOffer(
        external_id="trap-airbus-toulouse-31",
        company="Airbus",
        sector="Défense & Aéronautique",
        title="Alternant Ingénieur Systèmes Embarqués Avionique (H/F)",
        location="Toulouse (31700)",
        salary_text="1 650 € brut/mois",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://example.com/airbus-toulouse",
        description="Poste d'alternance en systèmes embarqués basé sur le site de Blagnac / Toulouse.",
    ),
    RawJobOffer(
        external_id="trap-lvmh-frontend-75",
        company="LVMH",
        sector="Luxe",
        title="Alternant Développeur Front-End React / Intégrateur Web (H/F)",
        location="Paris (75008)",
        salary_text="1 600 € brut/mois",
        source_portal="Welcome to the Jungle",
        ats_type="wttj",
        offer_url="https://example.com/lvmh-frontend",
        description="Intégration HTML/CSS, animations UI React/Next.js pour les vitrines e-commerce.",
    ),
]


class AgentScout:
    """Discovers engineering apprenticeship offers and enforces all 3 hard constraints before saving."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
        anti_esn_filter: AntiESNFilter | None = None,
        geo_filter: IDFGeoFilter | None = None,
        role_filter: RoleFilter | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)
        self.anti_esn = anti_esn_filter or AntiESNFilter(llm_client=self.llm, settings=self.settings)
        self.geo_filter = geo_filter or IDFGeoFilter()
        self.role_filter = role_filter or RoleFilter()

    def fetch_raw_offers(self, mode: str | None = None) -> list[RawJobOffer]:
        """
        Fetch candidate offers from public ATS/job board adapters (Greenhouse, SmartRecruiters, WTTJ/APEC)
        when in live mode, with curated IDF + trap feed fallback in demo mode or when offline.
        """
        effective_mode = (mode or self.settings.app_mode).lower()
        collected: list[RawJobOffer] = []

        if effective_mode == "live":
            collected.extend(self._scrape_greenhouse_public_boards())
            collected.extend(self._scrape_smartrecruiters_public_boards())

        if not collected:
            collected.extend(CURATED_FEED_OFFERS)
        return collected

    def _scrape_greenhouse_public_boards(self) -> list[RawJobOffer]:
        """Query public Greenhouse JSON job boards for known final-client tech companies in Paris/IDF."""
        boards = [
            ("datadog", "Datadog", "Tech Produit / Cloud"),
            ("ledger", "Ledger", "Cybersécurité & Hardware"),
            ("qonto", "Qonto", "Banque & FinTech Produit"),
        ]
        results: list[RawJobOffer] = []
        for token, company_name, sector in boards:
            try:
                resp = httpx.get(
                    f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
                    timeout=5.0,
                )
                if resp.status_code != 200:
                    continue
                for job in resp.json().get("jobs", []):
                    title = job.get("title") or ""
                    if not any(k in title.lower() for k in ("alternan", "apprenti", "apprentice")):
                        continue
                    loc = (job.get("location") or {}).get("name") or ""
                    results.append(
                        RawJobOffer(
                            external_id=f"gh-{token}-{job.get('id')}",
                            company=company_name,
                            sector=sector,
                            title=title,
                            location=loc,
                            description=job.get("content") or "",
                            offer_url=job.get("absolute_url") or f"https://boards.greenhouse.io/{token}",
                            source_portal="Greenhouse",
                            ats_type="greenhouse",
                        )
                    )
            except Exception:
                continue
        return results

    def _scrape_smartrecruiters_public_boards(self) -> list[RawJobOffer]:
        """Query public SmartRecruiters postings API for final-client industrial/energy enterprises."""
        companies = [
            ("Safran", "Safran", "Défense & Aéronautique"),
            ("Valeo", "Valeo", "Industrie & Automobile"),
        ]
        results: list[RawJobOffer] = []
        for slug, company_name, sector in companies:
            try:
                resp = httpx.get(
                    f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                    params={"q": "alternance", "limit": 15},
                    timeout=5.0,
                )
                if resp.status_code != 200:
                    continue
                for post in resp.json().get("content", []):
                    title = post.get("name") or ""
                    loc_obj = post.get("location") or {}
                    loc = f"{loc_obj.get('city', '')} {loc_obj.get('postalCode', '')}".strip()
                    pid = post.get("id") or hashlib.md5(title.encode()).hexdigest()[:10]
                    results.append(
                        RawJobOffer(
                            external_id=f"sr-{slug.lower()}-{pid}",
                            company=company_name,
                            sector=sector,
                            title=title,
                            location=loc,
                            description=title,
                            offer_url=f"https://jobs.smartrecruiters.com/{slug}/{pid}",
                            source_portal="SmartRecruiters",
                            ats_type="smartrecruiters",
                        )
                    )
            except Exception:
                continue
        return results

    def run(
        self,
        db: Session,
        raw_offers: list[RawJobOffer] | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        """Execute scouting, apply all 3 hard constraints, and store accepted offers in SQLite."""
        self.anti_esn.reload()
        offers = raw_offers if raw_offers is not None else self.fetch_raw_offers(mode=mode)

        log_agent_event(
            db,
            "Agent_Scout",
            f"Démarrage de la collecte sur {len(offers)} offres brutes (filtres stricts IDF + Zéro ESN + Rôle).",
        )

        discovered_ids: list[int] = []
        rejected: list[dict[str, str]] = []
        skipped_existing = 0

        for offer in offers:
            # 1. Hard Constraint #1: Geographic Île-de-France filter
            geo = self.geo_filter.check(offer.location, offer.description)
            if not geo.is_valid_idf:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "GEO_IDF", "reason": geo.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET GEO] {offer.company} — {offer.title} ({geo.reason})",
                    level="WARN",
                )
                continue

            # 2. Hard Constraint #2: Zero-ESN filter
            esn = self.anti_esn.evaluate(offer.company, offer.title, offer.description)
            if not esn.is_allowed:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "ANTI_ESN", "reason": esn.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET ANTI-ESN] {offer.company} — {offer.title} ({esn.reason})",
                    level="WARN",
                )
                continue

            # 3. Hard Constraint #3: Role & target domain filter
            role = self.role_filter.check(offer.title, offer.description)
            if not role.is_allowed:
                rejected.append(
                    {"company": offer.company, "title": offer.title, "filter": "ROLE", "reason": role.reason}
                )
                log_agent_event(
                    db,
                    "Agent_Scout",
                    f"[REJET RÔLE] {offer.company} — {offer.title} ({role.reason})",
                    level="WARN",
                )
                continue

            # Deduplicate by external_id
            existing = db.execute(
                select(Application).where(Application.external_id == offer.external_id)
            ).scalar_one_or_none()
            if existing is not None:
                skipped_existing += 1
                continue

            monthly, annual, is_est, salary_note = estimate_alternance_salary(
                offer.salary_text, sector=offer.sector
            )

            app_row = Application(
                external_id=offer.external_id,
                company=offer.company,
                company_badge=esn.company_badge,
                sector=offer.sector,
                title=offer.title,
                domain=role.domain,
                city=geo.city,
                department_code=geo.department_code,
                department_name=geo.department_name,
                salary_monthly_gross=monthly,
                salary_annual_gross=annual,
                salary_is_estimated=is_est,
                salary_note=salary_note,
                source_portal=offer.source_portal,
                ats_type=offer.ats_type,
                offer_url=offer.offer_url,
                description=offer.description,
                status=ApplicationStatus.DISCOVERED.value,
            )
            db.add(app_row)
            db.commit()
            db.refresh(app_row)
            discovered_ids.append(app_row.id)

            log_agent_event(
                db,
                "Agent_Scout",
                f"[RETENUE] {offer.company} ({geo.city} {geo.department_code}) — {role.domain} — {int(monthly)} €/mois brut",
                level="SUCCESS",
            )

        summary = {
            "scanned": len(offers),
            "accepted_new": len(discovered_ids),
            "skipped_existing": skipped_existing,
            "rejected_count": len(rejected),
            "discovered_ids": discovered_ids,
            "rejected": rejected,
        }
        log_agent_event(
            db,
            "Agent_Scout",
            f"Cycle Scout terminé : {len(discovered_ids)} nouvelles offres retenues, {len(rejected)} rejetées (ESN/hors IDF/web pur), {skipped_existing} déjà suivies.",
            level="INFO",
        )
        return summary

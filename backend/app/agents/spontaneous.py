"""
Agent_Spontaneous: Targets configurable Île-de-France final-client enterprises (`data/target_companies_idf.json`)
that do not yet have an open matching offer, generates an ATS-optimized fact-checked PDF CV + personalized
spontaneous pitch from `data/my_cv.pdf`, and submits via Playwright persistent profile or Gmail OAuth2 draft.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.applier import AgentApplier
from app.agents.mail_tracker import AgentMailTracker
from app.agents.scout import estimate_alternance_salary
from app.agents.tailor import AgentTailor
from app.config import IDF_DEPARTMENTS, Settings, get_settings
from app.database import Application, ApplicationStatus, ApplicationType, log_agent_event
from app.filters import AntiESNFilter, IDFGeoFilter
from app.llm import LocalLLMClient
from app.services.cv_parser import ParsedCV, normalize_text


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_text(text)).strip("-")


def _pick_best_domain(company_domains: list[str], source_cv: ParsedCV) -> str:
    """Pick the best-aligned target engineering domain based on the candidate's verified CV content."""
    norm_cv = normalize_text(source_cv.raw_text)
    domain_signals: dict[str, tuple[str, ...]] = {
        "Cybersécurité": ("cyber", "bitlocker", "active directory", "securit", "rgpd", "soc", "siem", "ingenierie sociale"),
        "Cloud & Infrastructure Réseau": ("cloud", "reseau", "tcp/ip", "dns", "dhcp", "vpn", "linux", "docker", "powershell", "servicenow", "mecm"),
        "Data Engineering": ("postgresql", "mariadb", "sql", "python", "fastapi", "chromadb", "rag", "data"),
        "Énergie / Smart Grids": ("edf", "smart", "energie", "grid", "scada", "electri"),
        "Systèmes Embarqués": ("embarque", "c++", "iot", "materiel", "pos", "tpe", "linux"),
    }
    best = company_domains[0] if company_domains else "Cloud & Infrastructure Réseau"
    best_score = -1
    for dom in company_domains:
        signals = domain_signals.get(dom, ())
        score = sum(1 for s in signals if s in norm_cv)
        if score > best_score:
            best_score = score
            best = dom
    return best


class AgentSpontaneous:
    """Manages targeted spontaneous engineering apprenticeship outreach to IDF final clients (Zero ESN)."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
        anti_esn: AntiESNFilter | None = None,
        geo_filter: IDFGeoFilter | None = None,
        tailor: AgentTailor | None = None,
        applier: AgentApplier | None = None,
        mail_tracker: AgentMailTracker | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)
        self.anti_esn = anti_esn or AntiESNFilter(llm_client=self.llm, settings=self.settings)
        self.geo_filter = geo_filter or IDFGeoFilter()
        self.tailor = tailor or AgentTailor(settings=self.settings, llm_client=self.llm)
        self.applier = applier or AgentApplier(settings=self.settings)
        self.mail_tracker = mail_tracker or AgentMailTracker(settings=self.settings, llm_client=self.llm)

    def load_target_companies(self) -> list[dict[str, Any]]:
        path = self.settings.resolve_path(self.settings.target_companies_idf_path)
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []

    def save_target_companies(self, companies: list[dict[str, Any]]) -> list[dict[str, Any]]:
        path = self.settings.resolve_path(self.settings.target_companies_idf_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(companies, fh, indent=2, ensure_ascii=False)
        return companies

    def run(
        self,
        db: Session,
        max_companies: int = 5,
        company_names: list[str] | None = None,
        submit_via_playwright: bool = False,
        create_gmail_drafts: bool = True,
    ) -> dict[str, Any]:
        """
        Launch targeted spontaneous applications for IDF final clients without an existing open offer.
        - Enforces Zero-ESN + IDF filters defensively.
        - Generates an ATS-optimized, fact-checked PDF CV + personalized spontaneous pitch.
        - Prepares Gmail OAuth2 draft (if connected) and/or runs Playwright portal pre-fill.
        """
        self.anti_esn.reload()
        targets = self.load_target_companies()
        if company_names:
            wanted = {normalize_text(n) for n in company_names}
            targets = [t for t in targets if normalize_text(t.get("company", "")) in wanted]

        existing_apps = db.execute(select(Application)).scalars().all()
        existing_companies = {normalize_text(a.company) for a in existing_apps}

        source_cv = self.tailor.get_source_cv()
        gmail_service = self.mail_tracker._get_gmail_service() if create_gmail_drafts else None

        created_ids: list[int] = []
        skipped_existing: list[str] = []
        rejected_filters: list[dict[str, str]] = []

        log_agent_event(
            db,
            "Agent_Spontaneous",
            f"Analyse de {len(targets)} entreprise(s) cible(s) IDF pour candidatures spontanées (max={max_companies}, CV source={Path(source_cv.source_path).name}).",
        )

        for target in targets:
            if len(created_ids) >= max_companies:
                break

            company = (target.get("company") or "").strip()
            if not company:
                continue

            norm_comp = normalize_text(company)
            if any(norm_comp in ec or ec in norm_comp for ec in existing_companies if ec):
                skipped_existing.append(company)
                continue

            # Defensive Zero-ESN check
            esn = self.anti_esn.evaluate(company=company, title="Candidature spontanée alternance")
            if not esn.is_allowed:
                rejected_filters.append({"company": company, "reason": esn.reason})
                log_agent_event(
                    db,
                    "Agent_Spontaneous",
                    f"[REJET ANTI-ESN] {company} ignorée ({esn.reason})",
                    level="WARN",
                )
                continue

            # Defensive IDF check
            dept_code = str(target.get("department_code") or "").strip()
            city = (target.get("city") or "").strip()
            geo = self.geo_filter.check(f"{city} ({dept_code})")
            if not geo.is_valid_idf:
                rejected_filters.append({"company": company, "reason": geo.reason})
                continue

            domains = list(target.get("domains") or ["Cloud & Infrastructure Réseau"])
            best_domain = _pick_best_domain(domains, source_cv)
            sector = target.get("sector") or "Grand Groupe / Client Final"
            monthly, annual, is_est, salary_note = estimate_alternance_salary("", sector=sector)

            ext_id = f"spont-{_slug(company)}-2027"
            title = f"Candidature Spontanée — Alternant Ingénieur {best_domain} (2–3 ans, Sept. 2027)"
            description = (
                f"Candidature spontanée ciblée auprès de {company} ({sector}) en Île-de-France "
                f"({city} {geo.department_code}). Domaines prioritaires : {', '.join(domains)}. "
                f"Canal : {target.get('contact_hint', target.get('spontaneous_url', 'Portail Carrières'))}."
            )

            app_row = Application(
                external_id=ext_id,
                application_type=ApplicationType.SPONTANEE.value,
                company=company,
                company_badge=esn.company_badge,
                sector=sector,
                title=title,
                domain=best_domain,
                city=city or IDF_DEPARTMENTS[geo.department_code],
                department_code=geo.department_code,
                department_name=IDF_DEPARTMENTS[geo.department_code],
                salary_monthly_gross=monthly,
                salary_annual_gross=annual,
                salary_is_estimated=is_est,
                salary_note=salary_note,
                source_portal="Candidature Spontanée",
                ats_type=target.get("ats_type") or "workday",
                offer_url=target.get("spontaneous_url") or "",
                description=description,
                status=ApplicationStatus.DISCOVERED.value,
            )
            db.add(app_row)
            db.commit()
            db.refresh(app_row)

            # 1. Generate ATS-optimized, fact-checked PDF CV + personalized spontaneous message
            self.tailor.tailor_application(db, app_row, source_cv=source_cv)

            # 2. Prepare Gmail OAuth2 draft (if configured) or store local draft text
            subject = f"Candidature spontanée Alternance Ingénieur {best_domain} (2-3 ans, Sept. 2027) — {source_cv.identity.get('full_name', '')}"
            contact_email = (target.get("recruiting_email") or "").strip()
            draft_id = None
            if gmail_service is not None:
                draft_id = self.mail_tracker._create_gmail_draft(
                    gmail_service,
                    to_email=contact_email,
                    subject=subject,
                    body=app_row.cover_letter or "",
                )
            app_row.followup_draft_id = draft_id
            app_row.followup_draft_body = f"Objet : {subject}\n\n{app_row.cover_letter or ''}"

            # 3. Portal Playwright submission OR ACTION_REQUIRED ready for 1-click user review
            if submit_via_playwright and app_row.offer_url:
                self.applier.apply(db, app_row)
            else:
                app_row.status = ApplicationStatus.ACTION_REQUIRED.value
                app_row.action_required_reason = (
                    "Candidature spontanée prête (CV ATS vérifié + brouillon Gmail créé) — "
                    "ouvrez le portail carrières ou validez l'envoi en 1 clic."
                    if draft_id
                    else "Candidature spontanée prête (CV ATS vérifié + message personnalisé) — "
                    "ouvrez le portail carrières pour dépôt final ou connectez Gmail OAuth2."
                )
                db.commit()
                db.refresh(app_row)

            existing_companies.add(norm_comp)
            created_ids.append(app_row.id)
            log_agent_event(
                db,
                "Agent_Spontaneous",
                f"[SPONTANÉE PRÊTE] {company} ({geo.department_code}) — {best_domain} | ATS {app_row.ats_match_score}% | Gmail Draft={'OUI' if draft_id else 'local'}",
                level="SUCCESS",
            )

        return {
            "created_count": len(created_ids),
            "created_ids": created_ids,
            "skipped_existing": skipped_existing,
            "rejected_filters": rejected_filters,
        }

"""
Agent_Spontaneous: Targets ALL IT / digital companies in Île-de-France (`data/target_companies_idf.json`)
— including Grands Groupes / Clients finaux, ETI / Tech, AND ESNs — for ESME 3-year engineering
apprenticeships (September 2027).

NOTE:
- Geographic Île-de-France filter (75, 77, 78, 91, 92, 93, 94, 95) remains strictly enforced.
- Anti-ESN filtering is intentionally NOT applied here (it applies strictly to `Agent_Scout`
  for classic published job offers).
- Preserves each company's real `company_type` badge (`Client Final / Grand Groupe`, `ETI / Tech`, `ESN`).
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.applier import AgentApplier
from app.agents.mail_tracker import AgentMailTracker
from app.agents.scout import estimate_alternance_salary
from app.agents.tailor import AgentTailor, compose_human_application_message
from app.config import IDF_DEPARTMENTS, Settings, get_settings, load_esme_school_info
from app.database import Application, ApplicationStatus, ApplicationType, log_agent_event
from app.filters import AntiESNFilter, IDFGeoFilter
from app.llm import LocalLLMClient
from app.services.cv_parser import ParsedCV, normalize_text


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_text(text)).strip("-")


def _pick_best_domain(company_domains: list[str], source_cv: ParsedCV) -> str:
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
    """Manages targeted spontaneous ESME 3-year engineering apprenticeship outreach to ALL IT firms in IDF (ESN included)."""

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
        # Kept only to infer `company_type` label if omitted in JSON — NEVER blocks ESNs on spontaneous outreach
        self.anti_esn = anti_esn or AntiESNFilter(llm_client=None, use_llm=False, settings=self.settings)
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

    def _resolve_company_type(self, target: dict[str, Any]) -> str:
        explicit = (target.get("company_type") or "").strip()
        if explicit:
            return explicit
        esn_check = self.anti_esn.evaluate(
            company=str(target.get("company") or ""),
            title="",
            description=str(target.get("sector") or ""),
        )
        if esn_check.is_esn:
            return "ESN"
        return esn_check.company_badge

    def run(
        self,
        db: Session,
        max_companies: int = 5,
        company_names: list[str] | None = None,
        custom_targets: list[dict[str, Any]] | None = None,
        submit_via_playwright: bool = False,
        create_gmail_drafts: bool = True,
        gmail_service: Any | None = None,
    ) -> dict[str, Any]:
        """
        Launch targeted spontaneous ESME 3-year applications for IT companies in Île-de-France
        (Grands Groupes, ETI / Tech, AND ESNs). Strictly enforces IDF geography only.
        """
        targets = custom_targets if custom_targets is not None else self.load_target_companies()
        if company_names:
            wanted = {normalize_text(n) for n in company_names}
            targets = [t for t in targets if normalize_text(t.get("company", "")) in wanted]

        existing_apps = db.execute(select(Application)).scalars().all()
        existing_companies = {normalize_text(a.company) for a in existing_apps}

        source_cv = self.tailor.get_source_cv()
        svc = (
            gmail_service
            if gmail_service is not None
            else (
                self.mail_tracker._get_gmail_service()
                if (create_gmail_drafts or self.settings.auto_send_emails)
                else None
            )
        )

        created_ids: list[int] = []
        sent_email_ids: list[int] = []
        skipped_existing: list[str] = []
        rejected_filters: list[dict[str, str]] = []

        log_agent_event(
            db,
            "Agent_Spontaneous",
            f"Analyse de {len(targets)} entreprise(s) IT cible(s) IDF (clients finaux, ETI & ESN incluses — ESME Alternance 3 ans 2027).",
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

            # Strict Île-de-France geographic check ONLY (ESNs are ALLOWED in spontaneous outreach!)
            dept_code = str(target.get("department_code") or "").strip()
            city = (target.get("city") or "").strip()
            geo = self.geo_filter.check(f"{city} ({dept_code})")
            if not geo.is_valid_idf:
                rejected_filters.append({"company": company, "reason": geo.reason})
                log_agent_event(
                    db,
                    "Agent_Spontaneous",
                    f"[REJET GEO IDF] {company} ignorée ({geo.reason})",
                    level="WARN",
                )
                continue

            company_type = self._resolve_company_type(target)
            domains = list(target.get("domains") or ["Cloud & Infrastructure Réseau"])
            best_domain = _pick_best_domain(domains, source_cv)
            sector = target.get("sector") or "Services Numériques & IT"
            monthly, annual, is_est, salary_note = estimate_alternance_salary("", sector=sector)

            ext_id = f"spont-{_slug(company)}-esme-2027"
            title = f"Candidature Spontanée — Alternant Ingénieur ESME {best_domain} (3 ans, Sept. 2027)"
            description = (
                f"Candidature spontanée ciblée (Cycle Ingénieur ESME — Alternance 3 ans rentrée septembre 2027) "
                f"auprès de {company} ({company_type} — {sector}) en Île-de-France ({city} {geo.department_code}). "
                f"Domaines prioritaires : {', '.join(domains)}."
            )

            app_row = Application(
                external_id=ext_id,
                application_type=ApplicationType.SPONTANEE.value,
                company=company,
                company_badge=company_type,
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
                match_score=85 if company_type != "ESN" else 80,
                match_reason=(
                    f"Cible IT Île-de-France ({company_type}) · Domaine aligné : {best_domain} · "
                    f"Format ESME Alternance 3 ans (Rentrée Septembre 2027)"
                ),
                contract_duration="36 mois (3 ans)",
                start_date_detected="Septembre 2027",
                status=ApplicationStatus.DISCOVERED.value,
            )
            db.add(app_row)
            db.commit()
            db.refresh(app_row)

            # 1. Generate clean 2-column A4 PDF CV + 100% human ESME spontaneous message
            esme_info = load_esme_school_info(self.settings)
            self.tailor.tailor_application(db, app_row, source_cv=source_cv)

            subject, human_body = compose_human_application_message(
                source_cv=source_cv,
                company=company,
                sector=sector,
                domain=best_domain,
                city=city or IDF_DEPARTMENTS[geo.department_code],
                esme_info=esme_info,
                is_spontaneous=True,
            )
            app_row.cover_letter = human_body
            db.commit()
            db.refresh(app_row)

            contact_email = (target.get("recruiting_email") or "").strip()

            # 2. Send real email via Gmail API if AUTO_SEND_EMAILS=true & recruiting_email set, else draft
            email_res = self.mail_tracker.send_application_email(
                db=db,
                application=app_row,
                to_email=contact_email,
                subject=subject,
                body=human_body,
                attachment_path=app_row.cv_pdf_path,
                service=svc,
            )

            if email_res.get("sent"):
                sent_email_ids.append(app_row.id)
            elif submit_via_playwright and app_row.offer_url:
                self.applier.apply(db, app_row, fallback_email=contact_email or None)
            else:
                draft_id = email_res.get("draft_id")
                app_row.status = ApplicationStatus.ACTION_REQUIRED.value
                app_row.action_required_reason = (
                    f"Dossier prêt ({company_type} — CV PDF propre + brouillon Gmail avec PJ) — "
                    "renseignez une adresse contact dans la modale CV ou ouvrez le portail carrières."
                    if draft_id
                    else f"Dossier prêt ({company_type} — CV PDF propre + message ESME) — "
                    "ouvrez le portail carrières ou envoyez par Gmail depuis le bouton CV."
                )
                db.commit()
                db.refresh(app_row)

            existing_companies.add(norm_comp)
            created_ids.append(app_row.id)

        return {
            "created_count": len(created_ids),
            "created_ids": created_ids,
            "sent_email_count": len(sent_email_ids),
            "sent_email_ids": sent_email_ids,
            "skipped_existing": skipped_existing,
            "rejected_filters": rejected_filters,
        }

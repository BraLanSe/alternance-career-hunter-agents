"""FastAPI backend — 100% live production mode (empty database by default, zero mock seeding)."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import CareerHunterOrchestrator
from app.config import IDF_DEPARTMENTS, PROJECT_ROOT, TARGET_DOMAINS, get_settings
from app.database import (
    Application,
    ApplicationStatus,
    ApplicationType,
    DiscoveredContact,
    get_db,
    get_recent_logs,
    init_db,
    log_agent_event,
)
from app.filters import AntiESNFilter
from app.llm import LocalLLMClient
from app.scheduler import start_scheduler, stop_scheduler
from app.services.cv_parser import load_source_cv


class RunHuntRequest(BaseModel):
    run_applier: bool = True


class RunSpontaneousRequest(BaseModel):
    max_companies: int = 5
    company_names: list[str] | None = None
    discover_contacts: bool = False
    submit_via_playwright: bool = False
    create_gmail_drafts: bool = True


class FindContactsRequest(BaseModel):
    company_name: str | None = None
    explicit_domain: str = ""
    max_companies: int = 5


class BlacklistUpdateRequest(BaseModel):
    blacklisted_companies: list[str] | None = None
    prestation_phrases: list[str] | None = None
    whitelist_final_clients: list[str] | None = None


class BlacklistItemRequest(BaseModel):
    company: str


class ManualConfirmRequest(BaseModel):
    note: str | None = None


class DirectSendEmailRequest(BaseModel):
    to_email: str
    subject: str | None = None
    body: str | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Strictly initializes schema only — NEVER seeds mock/demo data!
    init_db()
    start_scheduler()
    yield
    stop_scheduler()


settings = get_settings()
app = FastAPI(
    title="Alternance Career Hunter — Production Multi-Agent Platform",
    description="100% live autonomous multi-agent system for engineering apprenticeships in Île-de-France (Zero ESN)",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    cfg = get_settings()
    llm = LocalLLMClient(cfg)
    orchestrator = CareerHunterOrchestrator(cfg)
    source_cv = load_source_cv(cfg)
    return {
        "status": "ok",
        "mode": cfg.app_mode,
        "ollama_model": cfg.ollama_model,
        "ollama_online": llm.is_available(force_check=True),
        "gmail_configured": orchestrator.mail_tracker.has_gmail_credentials(),
        "browser_session_ready": orchestrator.applier.has_persistent_session(),
        "cv_loaded": source_cv is not None,
        "cv_source_file": Path(source_cv.source_path).name if source_cv else None,
        "min_match_score": cfg.min_match_score,
        "min_email_confidence": cfg.min_email_confidence,
        "auto_send_emails": cfg.auto_send_emails,
        "idf_departments": IDF_DEPARTMENTS,
        "target_domains": TARGET_DOMAINS,
    }


@app.get("/api/cv/status")
def get_cv_status() -> dict[str, Any]:
    """Inspect single-source-of-truth CV ingestion & verified anti-hallucination ground truth."""
    cfg = get_settings()
    parsed = load_source_cv(cfg)
    if parsed is None:
        return {
            "loaded": False,
            "expected_paths": ["data/my_cv.pdf", "data/my_cv.docx"],
            "message": "Déposez votre vrai CV dans data/my_cv.pdf (ou data/my_cv.docx) — strictement ignoré par Git.",
        }
    return {
        "loaded": True,
        "source_file": Path(parsed.source_path).name,
        "candidate_name": parsed.identity.get("full_name", ""),
        "verified_companies_count": len(parsed.verified_companies),
        "verified_schools_count": len(parsed.verified_schools),
        "verified_technologies_count": len(parsed.verified_technologies),
        "verified_technologies": sorted(parsed.verified_technologies),
        "verified_companies": sorted(parsed.verified_companies),
        "verified_diplomas": sorted(parsed.verified_diplomas),
    }


@app.get("/api/kpis")
def get_kpis(db: Session = Depends(get_db)) -> dict[str, Any]:
    apps = db.execute(select(Application)).scalars().all()
    sent_statuses = {
        ApplicationStatus.POSTULE_AUTO.value,
        ApplicationStatus.ACTION_REQUIRED.value,
        ApplicationStatus.ACCUSE_RECEPTION.value,
        ApplicationStatus.ENTRETIEN_POSITIF.value,
        ApplicationStatus.REFUS.value,
        ApplicationStatus.RELANCE_REQUISE.value,
    }
    sent_apps = [a for a in apps if a.status in sent_statuses]
    total_sent = len(sent_apps)
    spontaneous_count = sum(
        1 for a in apps if a.application_type == ApplicationType.SPONTANEE.value
    )
    interviews = sum(1 for a in apps if a.status == ApplicationStatus.ENTRETIEN_POSITIF.value)
    action_required = sum(1 for a in apps if a.status == ApplicationStatus.ACTION_REQUIRED.value)
    refusals = sum(1 for a in apps if a.status == ApplicationStatus.REFUS.value)
    followups = sum(1 for a in apps if a.status == ApplicationStatus.RELANCE_REQUISE.value)
    positive_rate = round((interviews / total_sent) * 100, 1) if total_sent > 0 else 0.0
    avg_salary = (
        round(sum(a.salary_monthly_gross for a in apps) / len(apps), 0) if apps else 0.0
    )

    return {
        "total_applications": len(apps),
        "total_sent": total_sent,
        "spontaneous_count": spontaneous_count,
        "positive_rate_pct": positive_rate,
        "interviews_count": interviews,
        "action_required_count": action_required,
        "refusals_count": refusals,
        "followups_count": followups,
        "average_monthly_gross_eur": avg_salary,
    }


@app.get("/api/applications")
def list_applications(
    status: str | None = Query(default=None),
    department: str | None = Query(default=None),
    domain: str | None = Query(default=None),
    application_type: str | None = Query(default=None),
    sort_by: str | None = Query(default="match_score"),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Application)
    if status and status != "ALL":
        stmt = stmt.where(Application.status == status)
    if department and department != "ALL":
        stmt = stmt.where(Application.department_code == department)
    if domain and domain != "ALL":
        stmt = stmt.where(Application.domain == domain)
    if application_type and application_type != "ALL":
        stmt = stmt.where(Application.application_type == application_type)

    if sort_by == "recent":
        order = (Application.priority_alert.desc(), Application.id.desc())
    else:
        order = (
            Application.priority_alert.desc(),
            Application.match_score.desc().nullslast(),
            Application.id.desc(),
        )
    rows = db.execute(stmt.order_by(*order)).scalars().all()
    if search:
        q = search.lower().strip()
        rows = [
            r
            for r in rows
            if q in r.company.lower()
            or q in r.title.lower()
            or q in r.city.lower()
            or q in r.domain.lower()
        ]
    return [r.to_dict() for r in rows]


@app.get("/api/applications/{app_id}")
def get_application(app_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(Application, app_id)
    if not row:
        raise HTTPException(status_code=404, detail="Candidature introuvable.")
    return row.to_dict()


@app.get("/api/applications/{app_id}/cv")
def download_tailored_cv(app_id: int, db: Session = Depends(get_db)) -> FileResponse:
    row = db.get(Application, app_id)
    if not row or not row.cv_pdf_path:
        raise HTTPException(status_code=404, detail="CV PDF non généré pour cette candidature.")
    pdf_path = Path(row.cv_pdf_path)
    if not pdf_path.exists():
        orchestrator = CareerHunterOrchestrator()
        orchestrator.tailor.tailor_application(db, row)
        pdf_path = Path(row.cv_pdf_path or "")
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Fichier CV PDF introuvable.")
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
    )


@app.post("/api/applications/{app_id}/send-email")
def send_application_by_gmail(
    app_id: int,
    payload: DirectSendEmailRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Send an application (offer or spontaneous) directly to a verified recruiter email via Gmail API
    (`gmail.send` scope) with the ATS-optimized PDF CV attached, enforcing anti-duplicate & daily cap.
    """
    row = db.get(Application, app_id)
    if not row:
        raise HTTPException(status_code=404, detail="Candidature introuvable.")
    to_email = payload.to_email.strip()
    if "@" not in to_email or "." not in to_email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Adresse email destinataire invalide.")

    orchestrator = CareerHunterOrchestrator()
    if not row.cv_pdf_path or not Path(row.cv_pdf_path).exists():
        orchestrator.tailor.tailor_application(db, row)

    profile = orchestrator.tailor.get_source_cv()
    full_name = profile.identity.get("full_name", "Candidat Ingénieur ESME")
    subject = (
        payload.subject.strip()
        if payload.subject and payload.subject.strip()
        else f"Candidature Alternance Ingénieur ESME 3 ans ({row.domain}, Rentrée Sept. 2027) — {full_name}"
    )
    body = payload.body if payload.body is not None else (row.cover_letter or "")

    # Force direct send for explicit user-triggered send while keeping anti-dup & daily cap intact
    orchestrator.mail_tracker.settings.auto_send_emails = True
    res = orchestrator.mail_tracker.send_application_email(
        db=db,
        application=row,
        to_email=to_email,
        subject=subject,
        body=body,
        attachment_path=row.cv_pdf_path,
        enforce_delay=False,
    )
    if not res.get("sent"):
        raise HTTPException(
            status_code=400,
            detail=f"Envoi non effectué ({res.get('reason')}).",
        )
    return {"ok": True, "result": res, "application": row.to_dict()}


@app.post("/api/applications/{app_id}/apply-portal")
def apply_on_company_portal(
    app_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Launch Agent_Applier (Playwright + persistent `./browser_profile/` session) on a specific
    offer or spontaneous company career portal to pre-fill identity, ATS PDF CV, and cover message.
    Pauses in ACTION_REQUIRED for CAPTCHA / 2FA / final human review.
    """
    row = db.get(Application, app_id)
    if not row:
        raise HTTPException(status_code=404, detail="Candidature introuvable.")
    if not row.offer_url:
        raise HTTPException(status_code=400, detail="Aucun lien de portail carrière associé à cette candidature.")

    orchestrator = CareerHunterOrchestrator()
    if not row.cv_pdf_path or not Path(row.cv_pdf_path).exists():
        orchestrator.tailor.tailor_application(db, row)

    is_docker_headless = Path("/.dockerenv").exists() or (
        sys.platform.startswith("linux")
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    )
    res = orchestrator.applier.apply(
        db,
        row,
        force_visible_browser=not is_docker_headless,
    )
    return {"ok": True, "result": res, "application": row.to_dict()}


@app.post("/api/applications/{app_id}/confirm-manual")
def confirm_manual_application(
    app_id: int,
    payload: ManualConfirmRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(Application, app_id)
    if not row:
        raise HTTPException(status_code=404, detail="Candidature introuvable.")
    row.status = ApplicationStatus.POSTULE_AUTO.value
    row.action_required_reason = None
    row.applied_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    note = f" ({payload.note})" if payload and payload.note else ""
    log_agent_event(
        db,
        "Agent_Applier",
        f"[VALIDÉ PAR CANDIDAT] Candidature confirmée pour {row.company}{note}.",
        level="SUCCESS",
    )
    return row.to_dict()


@app.post("/api/agents/hunt")
def trigger_hunt_cycle(
    payload: RunHuntRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    orchestrator = CareerHunterOrchestrator()
    run_applier = payload.run_applier if payload is not None else True
    result = orchestrator.run_hunt_pipeline(db, run_applier=run_applier)
    return {"ok": True, "pipeline": "Live Scout -> ATS Tailor -> Persistent Applier", "result": result}


@app.post("/api/agents/spontaneous")
def trigger_spontaneous_outreach(
    payload: RunSpontaneousRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    orchestrator = CareerHunterOrchestrator()
    req = payload or RunSpontaneousRequest()
    result = orchestrator.run_spontaneous_pipeline(
        db,
        max_companies=req.max_companies,
        company_names=req.company_names,
        discover_contacts=req.discover_contacts,
        submit_via_playwright=req.submit_via_playwright,
        create_gmail_drafts=req.create_gmail_drafts,
    )
    return {
        "ok": True,
        "pipeline": "Agent_ContactFinder -> Agent_Spontaneous -> ATS Tailor",
        "result": result,
    }


@app.post("/api/agents/find-contacts")
def trigger_find_contacts(
    payload: FindContactsRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Launch Agent_ContactFinder OSINT discovery for a specific IDF company or batch."""
    orchestrator = CareerHunterOrchestrator()
    req = payload or FindContactsRequest()
    result = orchestrator.run_contact_discovery(
        db,
        company_name=req.company_name,
        explicit_domain=req.explicit_domain,
        max_companies=max(1, min(req.max_companies, 25)),
    )
    return {
        "ok": True,
        "pipeline": "Agent_ContactFinder (OSINT -> Pattern -> DNS/MX)",
        "result": result,
    }


@app.get("/api/contacts")
def list_contacts(
    company: str | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    min_confidence: int | None = Query(default=None, ge=0, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List verified & discovered corporate HR / IT Manager contacts sorted by priority and confidence."""
    stmt = select(DiscoveredContact)
    if verification_status and verification_status != "ALL":
        stmt = stmt.where(DiscoveredContact.verification_status == verification_status)
    if min_confidence is not None:
        stmt = stmt.where(DiscoveredContact.confidence_score >= min_confidence)
    rows = db.execute(
        stmt.order_by(
            DiscoveredContact.priority_rank.asc(),
            DiscoveredContact.confidence_score.desc(),
            DiscoveredContact.id.desc(),
        )
    ).scalars().all()
    if company and company.strip():
        q = company.strip().lower()
        rows = [
            r
            for r in rows
            if q in r.company_name.lower()
            or q in r.full_name.lower()
            or q in r.role.lower()
            or q in r.email.lower()
        ]
    return [r.to_dict() for r in rows]


@app.post("/api/contacts/{contact_id}/send-spontaneous")
def send_spontaneous_to_contact(
    contact_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send a personalized spontaneous application (CV PDF + custom human email) to a discovered contact."""
    contact = db.get(DiscoveredContact, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Contact introuvable.")
    orchestrator = CareerHunterOrchestrator()
    res = orchestrator.spontaneous.send_to_discovered_contact(db, contact)
    return {
        "ok": True,
        "sent": bool(res.get("sent")),
        "reason": res.get("reason"),
        "contact": contact.to_dict(),
        "application": res.get("application"),
    }


@app.post("/api/agents/mail-sync")
def trigger_mail_sync(db: Session = Depends(get_db)) -> dict[str, Any]:
    orchestrator = CareerHunterOrchestrator()
    result = orchestrator.run_mail_sync_pipeline(db)
    return {"ok": True, "pipeline": "Gmail OAuth2 MailTracker -> Coach", "result": result}


@app.post("/api/agents/coach/{app_id}")
def trigger_coach_for_application(app_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(Application, app_id)
    if not row:
        raise HTTPException(status_code=404, detail="Candidature introuvable.")
    orchestrator = CareerHunterOrchestrator()
    prep = orchestrator.coach.generate_prep(db, row)
    return {"ok": True, "application_id": app_id, "interview_prep": prep}


@app.post("/api/auth/browser-login")
def launch_browser_login_session(db: Session = Depends(get_db)) -> dict[str, Any]:
    """
    Open a visible local Chromium window backed by `./browser_profile/` so the user can manually
    log into Google, LinkedIn, Welcome to the Jungle, and APEC once. Cookies stay strictly local.
    """
    is_docker_or_headless_linux = Path("/.dockerenv").exists() or (
        sys.platform.startswith("linux")
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    )
    if is_docker_or_headless_linux:
        host_cmd = "python scripts/login_session.py"
        msg = (
            "Le backend tourne dans un conteneur Docker (sans écran graphique). "
            f"Exécutez `{host_cmd}` directement dans un terminal sur votre machine hôte (Windows/macOS/Linux) : "
            "les cookies enregistrés dans `./browser_profile/` sont automatiquement partagés avec le conteneur Docker."
        )
        log_agent_event(db, "Auth_Session", msg, level="WARN")
        return {
            "ok": False,
            "requires_host_command": True,
            "command": host_cmd,
            "message": msg,
        }

    candidates = [
        PROJECT_ROOT / "scripts" / "login_session.py",
        Path.cwd() / "scripts" / "login_session.py",
        Path.cwd().parent / "scripts" / "login_session.py",
    ]
    script_path = next((p for p in candidates if p.exists()), None)
    if script_path is None:
        raise HTTPException(
            status_code=500,
            detail=f"Script scripts/login_session.py introuvable (cherché dans {PROJECT_ROOT / 'scripts'}).",
        )

    subprocess.Popen([sys.executable, str(script_path)], cwd=str(script_path.parents[1]))
    log_agent_event(
        db,
        "Auth_Session",
        "Fenêtre Chromium persistante (./browser_profile/) ouverte pour connexion manuelle Google / LinkedIn / WTTJ / APEC.",
        level="INFO",
    )
    return {
        "ok": True,
        "requires_host_command": False,
        "message": "Navigateur Chromium ouvert. Connectez-vous à vos comptes puis fermez la fenêtre pour sauvegarder les cookies localement dans browser_profile/.",
    }


@app.get("/api/target-companies")
def list_target_companies() -> list[dict[str, Any]]:
    orchestrator = CareerHunterOrchestrator()
    return orchestrator.spontaneous.load_target_companies()


@app.get("/api/blacklist")
def get_blacklist() -> dict[str, list[str]]:
    anti_esn = AntiESNFilter(use_llm=False)
    return anti_esn.get_config()


@app.put("/api/blacklist")
def update_blacklist(
    payload: BlacklistUpdateRequest, db: Session = Depends(get_db)
) -> dict[str, list[str]]:
    anti_esn = AntiESNFilter(use_llm=False)
    updated = anti_esn.save_config(
        blacklisted_companies=payload.blacklisted_companies,
        prestation_phrases=payload.prestation_phrases,
        whitelist_final_clients=payload.whitelist_final_clients,
    )
    log_agent_event(
        db,
        "AntiESN_Config",
        f"Liste noire ESN mise à jour ({len(updated['blacklisted_companies'])} entreprises bloquées).",
        level="INFO",
    )
    return updated


@app.post("/api/blacklist/company")
def add_blacklist_company(
    payload: BlacklistItemRequest, db: Session = Depends(get_db)
) -> dict[str, list[str]]:
    anti_esn = AntiESNFilter(use_llm=False)
    updated = anti_esn.add_blacklisted_company(payload.company)
    log_agent_event(
        db,
        "AntiESN_Config",
        f"Entreprise ajoutée à la liste noire ESN : {payload.company}",
        level="WARN",
    )
    return updated


@app.delete("/api/blacklist/company/{company_name}")
def delete_blacklist_company(
    company_name: str, db: Session = Depends(get_db)
) -> dict[str, list[str]]:
    anti_esn = AntiESNFilter(use_llm=False)
    updated = anti_esn.remove_blacklisted_company(company_name)
    log_agent_event(
        db,
        "AntiESN_Config",
        f"Entreprise retirée de la liste noire ESN : {company_name}",
        level="INFO",
    )
    return updated


@app.get("/api/logs")
def list_logs(
    limit: int = Query(default=80, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return get_recent_logs(db, limit=limit)

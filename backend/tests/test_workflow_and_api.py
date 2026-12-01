"""End-to-end tests for RoleFilter, salary estimator, compliance gate, LangGraph pipeline, and PDF generation."""

from __future__ import annotations

from pathlib import Path

from app.agents.applier import detect_compliance_gate
from app.agents.graph import CareerHunterOrchestrator
from app.agents.scout import estimate_alternance_salary
from app.config import Settings
from app.database import Application, ApplicationStatus, init_db
from app.filters.role_filter import RoleFilter


def test_role_filter_rejects_pure_frontend_and_classifies_target_domains() -> None:
    rf = RoleFilter()

    rejected = rf.check("Alternant Développeur Front-End React / Intégrateur Web (H/F)")
    assert rejected.is_allowed is False

    cyber = rf.check("Apprenti Ingénieur Cybersécurité SOC & SIEM (H/F)")
    assert cyber.is_allowed is True
    assert cyber.domain == "Cybersécurité"

    energy = rf.check("Alternant Ingénieur Réseau Électrique & Smart Grids SCADA (H/F)")
    assert energy.is_allowed is True
    assert energy.domain == "Énergie / Smart Grids"

    embedded = rf.check("Alternant Ingénieur Systèmes Embarqués Linux Yocto C/C++ (H/F)")
    assert embedded.is_allowed is True
    assert embedded.domain == "Systèmes Embarqués"


def test_salary_estimator_parses_explicit_and_falls_back_to_legal_grid() -> None:
    monthly, annual, is_est, _ = estimate_alternance_salary("1 750 € brut/mois")
    assert monthly == 1750.0
    assert annual == 21000.0
    assert is_est is False

    m_est, a_est, is_est2, note = estimate_alternance_salary("", sector="Énergie / Smart Grids")
    assert is_est2 is True
    assert m_est >= 1400.0
    assert a_est == m_est * 12
    assert "Estimé" in note


def test_applier_compliance_gate_detects_captcha_2fa_and_account_creation() -> None:
    assert detect_compliance_gate("<div class='g-recaptcha'></div>") is not None
    assert detect_compliance_gate("<form><p>Enter your 2FA verification code</p></form>") is not None
    assert detect_compliance_gate("<button>Créer un compte avec mot de passe</button>") is not None
    assert detect_compliance_gate("<form><input name='email'/><button>Apply</button></form>") is None


def test_full_langgraph_hunt_and_mail_sync_pipeline(tmp_path) -> None:
    db_path = tmp_path / "pipeline_test.db"
    out_dir = tmp_path / "pdfs"
    cfg = Settings(
        app_mode="demo",
        database_path=str(db_path),
        output_dir=str(out_dir),
        ollama_base_url="http://127.0.0.1:19999",  # force fast deterministic fallback
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        orchestrator = CareerHunterOrchestrator(settings=cfg)

        # 1. Hunt Pipeline (Scout -> Tailor -> Applier)
        hunt_res = orchestrator.run_hunt_pipeline(db, mode="demo")
        assert hunt_res["scout"]["accepted_new"] >= 7
        assert hunt_res["scout"]["rejected_count"] >= 5  # traps: Capgemini, Alten, stealth ESN, Toulouse, Frontend
        assert hunt_res["tailor"]["tailored_count"] == hunt_res["scout"]["accepted_new"]
        assert (
            hunt_res["applier"]["applied_auto_count"]
            + hunt_res["applier"]["action_required_count"]
            == hunt_res["scout"]["accepted_new"]
        )

        # Verify PDF CVs were actually created on disk and contain valid PDF headers
        apps = db.query(Application).all()
        assert len(apps) >= 7
        for app_row in apps:
            assert app_row.department_code in {"75", "77", "78", "91", "92", "93", "94", "95"}
            assert "capgemini" not in app_row.company.lower()
            assert "alten" not in app_row.company.lower()
            assert app_row.cv_pdf_path is not None
            pdf = Path(app_row.cv_pdf_path)
            assert pdf.exists()
            assert pdf.read_bytes().startswith(b"%PDF")

        # 2. Mail Sync Pipeline (MailTracker -> Coach on ENTRETIEN_POSITIF)
        mail_res = orchestrator.run_mail_sync_pipeline(db, mode="demo")
        assert len(mail_res["mail_tracker"]["positive_ids"]) >= 1
        assert mail_res["coach"]["coached_count"] >= 1

        positives = (
            db.query(Application)
            .filter(Application.status == ApplicationStatus.ENTRETIEN_POSITIF.value)
            .all()
        )
        assert len(positives) >= 1
        for pos in positives:
            assert pos.priority_alert is True
            prep = pos.to_dict()["interview_prep"]
            assert prep is not None
            assert len(prep["technical_questions"]) == 10
            assert len(prep["recruiter_questions"]) >= 4
    finally:
        db.close()


def test_fastapi_endpoints_kpis_applications_and_cv_download(tmp_path, monkeypatch) -> None:
    from app import config as cfg_module
    from app import database as db_module
    from app.main import (
        download_tailored_cv,
        get_kpis,
        health_check,
        list_applications,
        trigger_hunt_cycle,
        trigger_mail_sync,
    )

    db_path = tmp_path / "api_test.db"
    out_dir = tmp_path / "api_pdfs"
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("OUTPUT_DIR", str(out_dir))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:19999")
    cfg_module.get_settings.cache_clear()
    factory = db_module.init_db(db_path)
    db = factory()
    try:
        health = health_check()
        assert health["status"] == "ok"

        hunt_resp = trigger_hunt_cycle(payload=None, db=db)
        assert hunt_resp["ok"] is True

        mail_resp = trigger_mail_sync(payload=None, db=db)
        assert mail_resp["ok"] is True

        apps = list_applications(status=None, department=None, domain=None, search=None, db=db)
        assert len(apps) >= 7

        # Verify IDF department quick filter works via endpoint
        apps_92 = list_applications(status=None, department="92", domain=None, search=None, db=db)
        assert len(apps_92) >= 1
        assert all(a["department_code"] == "92" for a in apps_92)

        kpis = get_kpis(db=db)
        assert kpis["total_sent"] >= 7
        assert kpis["interviews_count"] >= 1
        assert kpis["average_monthly_gross_eur"] > 1400

        # Verify FileResponse points to valid generated PDF CV
        cv_resp = download_tailored_cv(app_id=apps[0]["id"], db=db)
        assert cv_resp.media_type == "application/pdf"
        assert Path(cv_resp.path).read_bytes().startswith(b"%PDF")
    finally:
        db.close()
        cfg_module.get_settings.cache_clear()

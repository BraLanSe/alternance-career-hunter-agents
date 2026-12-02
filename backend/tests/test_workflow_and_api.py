"""End-to-end tests for RoleFilter, salary estimator, compliance gate, LangGraph pipeline, and FastAPI endpoints."""

from __future__ import annotations

from pathlib import Path

from app.agents.applier import detect_compliance_gate
from app.agents.graph import CareerHunterOrchestrator
from app.agents.scout import RawJobOffer, estimate_alternance_salary
from app.config import Settings
from app.database import Application, ApplicationStatus, ApplicationType, init_db
from app.filters.role_filter import RoleFilter


SAMPLE_LIVE_TEST_BATCH: list[RawJobOffer] = [
    RawJobOffer(
        external_id="test-rte-92",
        company="RTE (Réseau de Transport d'Électricité)",
        sector="Énergie / Smart Grids",
        title="Alternant Ingénieur Cybersécurité & Réseaux Industriels (H/F) — Sept 2027",
        location="La Défense (92400)",
        salary_text="1 720 € brut/mois",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://www.rte-france.com/offres/1",
        description="Sécurisation Linux, Active Directory, PowerShell, Python, Docker et réseaux TCP/IP.",
    ),
    RawJobOffer(
        external_id="test-datadog-75",
        company="Datadog",
        sector="Tech Produit / Cloud",
        title="Apprenti Ingénieur Cloud & Infrastructure Linux (H/F)",
        location="Paris (75009)",
        salary_text="22 800 € brut/an",
        source_portal="Greenhouse",
        ats_type="greenhouse",
        offer_url="https://careers.datadoghq.com/1",
        description="Exploitation Linux, Docker, Python, réseaux DNS/TCP-IP et supervision.",
    ),
    # Traps that MUST be rejected by hard filters
    RawJobOffer(
        external_id="test-trap-capgemini",
        company="Capgemini",
        sector="ESN",
        title="Alternant Ingénieur Cybersécurité (H/F)",
        location="Issy-les-Moulineaux (92130)",
        salary_text="1 500 € brut/mois",
        source_portal="HelloWork",
        ats_type="smartrecruiters",
        offer_url="https://example.com/capgemini",
        description="Mission pour l'un de nos clients grands comptes.",
    ),
    RawJobOffer(
        external_id="test-trap-toulouse",
        company="Airbus",
        sector="Aéronautique",
        title="Alternant Systèmes Embarqués (H/F)",
        location="Toulouse (31700)",
        salary_text="1 600 € brut/mois",
        source_portal="Workday",
        ats_type="workday",
        offer_url="https://example.com/toulouse",
        description="Poste basé à Toulouse.",
    ),
    RawJobOffer(
        external_id="test-trap-frontend",
        company="LVMH",
        sector="Luxe",
        title="Alternant Développeur Front-End React / Intégrateur Web",
        location="Paris (75008)",
        salary_text="1 600 € brut/mois",
        source_portal="WTTJ",
        ats_type="wttj",
        offer_url="https://example.com/frontend",
        description="Intégration HTML/CSS React.",
    ),
]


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


def test_applier_compliance_gate_avoids_recaptcha_v3_false_positives_and_catches_active_challenges() -> None:
    # Passive/invisible reCAPTCHA v3 scripts or footer privacy mentions MUST NOT trigger false positives
    passive_v3_html = """
    <html><head>
      <script src="https://www.google.com/recaptcha/api.js?render=6LcXXXX"></script>
      <script>window.turnstileConfig = { enabled: false };</script>
    </head><body>
      <form><input name="email" /><button type="submit">Postuler</button></form>
      <div class="g-recaptcha" data-size="invisible"></div>
      <footer>Protected by reCAPTCHA and the Google Privacy Policy apply.</footer>
    </body></html>
    """
    assert detect_compliance_gate(passive_v3_html) is None

    # Active blocking CAPTCHA iframes, 2FA prompts, and mandatory account-creation walls MUST still be detected
    assert detect_compliance_gate('<iframe src="https://www.google.com/recaptcha/api2/bframe?hl=fr"></iframe>') is not None
    assert detect_compliance_gate('<iframe src="https://challenges.cloudflare.com/cdn-cgi/challenge"></iframe>') is not None
    assert detect_compliance_gate('<div class="frc-captcha"></div>') is not None
    assert detect_compliance_gate("<form><p>Enter your 2FA code</p></form>") is not None
    assert detect_compliance_gate("<form><button>Créer un compte</button><input type='password' required/></form>") is not None


def test_full_langgraph_hunt_and_mail_sync_pipeline(tmp_path) -> None:
    db_path = tmp_path / "pipeline_test.db"
    out_dir = tmp_path / "pdfs"
    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        my_cv_pdf_path=str(tmp_path / "absent_cv.pdf"),
        my_cv_docx_path=str(tmp_path / "absent_cv.docx"),
        output_dir=str(out_dir),
        ollama_base_url="http://127.0.0.1:19999",
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        orchestrator = CareerHunterOrchestrator(settings=cfg)

        # 1. Hunt Pipeline (Scout -> Tailor) using controlled live-shaped batch (skipping real browser)
        hunt_res = orchestrator.run_hunt_pipeline(
            db, raw_offers=SAMPLE_LIVE_TEST_BATCH, run_applier=False
        )
        assert hunt_res["scout"]["accepted_new"] == 2
        assert hunt_res["scout"]["rejected_count"] == 3
        assert hunt_res["tailor"]["tailored_count"] == 2

        apps = db.query(Application).all()
        assert len(apps) == 2
        for app_row in apps:
            assert app_row.application_type == ApplicationType.OFFRE.value
            assert app_row.department_code in {"75", "92"}
            assert app_row.fact_check_passed is True
            assert app_row.cv_pdf_path is not None
            pdf = Path(app_row.cv_pdf_path)
            assert pdf.exists()
            assert pdf.read_bytes().startswith(b"%PDF")

        # 2. Mail Sync Pipeline with injected real-shaped positive reply -> auto-triggers Agent_Coach
        mail_res = orchestrator.run_mail_sync_pipeline(
            db,
            incoming_emails=[
                {
                    "sender": "recruiting@datadoghq.com",
                    "subject": "Datadog — Invitation à un entretien technique Cloud",
                    "body": "Bonjour, votre profil a retenu toute notre attention. Merci de nous transmettre vos disponibilités pour un entretien technique.",
                }
            ],
        )
        assert len(mail_res["mail_tracker"]["positive_ids"]) == 1
        assert mail_res["coach"]["coached_count"] == 1

        positives = (
            db.query(Application)
            .filter(Application.status == ApplicationStatus.ENTRETIEN_POSITIF.value)
            .all()
        )
        assert len(positives) == 1
        assert positives[0].priority_alert is True
        prep = positives[0].to_dict()["interview_prep"]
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
        trigger_spontaneous_outreach,
        RunSpontaneousRequest,
    )

    db_path = tmp_path / "api_test.db"
    out_dir = tmp_path / "api_pdfs"
    monkeypatch.setenv("APP_MODE", "live")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("OUTPUT_DIR", str(out_dir))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:19999")
    monkeypatch.setenv("GMAIL_CREDENTIALS_PATH", str(tmp_path / "no_creds.json"))
    monkeypatch.setenv("GMAIL_TOKEN_PATH", str(tmp_path / "no_token.json"))
    cfg_module.get_settings.cache_clear()
    factory = db_module.init_db(db_path)
    db = factory()
    try:
        health = health_check()
        assert health["status"] == "ok"
        assert health["mode"] == "live"

        # Starts strictly empty
        assert list_applications(status=None, department=None, domain=None, application_type=None, search=None, db=db) == []

        # Create 2 spontaneous IDF applications via API endpoint
        spont = trigger_spontaneous_outreach(
            payload=RunSpontaneousRequest(
                max_companies=2,
                company_names=["EDF", "Thales"],
                submit_via_playwright=False,
                create_gmail_drafts=False,
            ),
            db=db,
        )
        assert spont["ok"] is True
        assert spont["result"]["created_count"] == 2

        apps = list_applications(
            status=None, department=None, domain=None, application_type="SPONTANEE", search=None, db=db
        )
        assert len(apps) == 2

        kpis = get_kpis(db=db)
        assert kpis["total_applications"] == 2
        assert kpis["spontaneous_count"] == 2

        cv_resp = download_tailored_cv(app_id=apps[0]["id"], db=db)
        assert cv_resp.media_type == "application/pdf"
        assert Path(cv_resp.path).read_bytes().startswith(b"%PDF")
    finally:
        db.close()
        cfg_module.get_settings.cache_clear()

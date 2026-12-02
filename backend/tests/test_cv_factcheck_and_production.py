"""Tests for production empty-by-default startup, CV ingestion, anti-hallucination fact_check_cv, and Agent_Spontaneous."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app import config as cfg_module
from app import database as db_module
from app.agents.graph import CareerHunterOrchestrator
from app.config import Settings
from app.database import Application, ApplicationType, init_db
from app.main import get_kpis, list_applications
from app.services.cv_parser import fact_check_cv, parse_cv_file, parse_cv_text

SAMPLE_ANONYMIZED_CV_TEXT = """
JORDAN DUPONT
Technicien Support Informatique N1 / N2 — Systèmes & Réseaux
Tél : 06 00 00 00 00 | Email : jordan.dupont@example.com | Localisation : Île-de-France | LinkedIn : linkedin.com/in/jordan-dupont
Profil : Diplômé d'un BUT Informatique (Bac+3) avec une expérience opérationnelle en support informatique N1/N2, gestion de parc et automatisation.
COMPÉTENCES TECHNIQUES
Support N1/N2 : ServiceNow, MECM, Active Directory, BitLocker, Microsoft 365, SharePoint.
Réseaux & Systèmes : Windows 10/11, Linux, TCP/IP, DNS, DHCP, VPN, Wi-Fi.
Automatisation & Développement : PowerShell 7, Python, FastAPI, PostgreSQL, MariaDB, Java, Docker, Git.
EXPÉRIENCES PROFESSIONNELLES
Technicien Support Informatique & Réseau — Operateur Parc IDF | Île-de-France 2026
• Support informatique N1/N2 sur un environnement critique : diagnostic matériel, applicatif et réseau.
• Pilotage des incidents sur ServiceNow ; gestion Active Directory et déploiement MECM.
Stage – Technicien Informatique — Energie Grid Lab | Saint-Ouen Janvier 2025 – Juillet 2025
• Déploiement SharePoint et automatisation Python de la gestion des droits d'accès.
PROJET TECHNIQUE
ITSM AI Ticket Guard — github.com/example/itsm-ai-guard 2026
• Conception d'une console Service Desk N1 avec FastAPI, Next.js, Ollama, ChromaDB et Docker.
• Scripts PowerShell 7 de vérification réseau et Active Directory.
FORMATION
Université Paris Nord | Île-de-France 09/2022 – 06/2026
BUT Informatique (Bac+3) : Parcours Réalisation d'Applications – Systèmes, Réseaux et Bases de Données.
École d'Ingénieurs Généraliste | Paris – Ivry-sur-Seine Admis Cycle Ingénieur
Spécialisation Systèmes d'Information, Cloud, Cybersécurité et Réseaux.
LANGUES
Français (Courant), Anglais (Professionnel Courant).
"""


def _write_pdf_from_text(pdf_path: Path, text: str) -> None:
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    y = 800
    for line in text.strip().splitlines():
        c.drawString(40, y, line.strip()[:105])
        y -= 14
        if y < 40:
            c.showPage()
            y = 800
    c.save()


def test_database_and_dashboard_start_strictly_empty(tmp_path, monkeypatch) -> None:
    """On first launch, applications.db and /api/applications MUST be 100% empty (zero mock data)."""
    db_path = tmp_path / "fresh_empty.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    cfg_module.get_settings.cache_clear()

    factory = db_module.init_db(db_path)
    db = factory()
    try:
        apps = list_applications(
            status=None, department=None, domain=None, application_type=None, search=None, db=db
        )
        kpis = get_kpis(db=db)
        assert apps == []
        assert kpis["total_applications"] == 0
        assert kpis["total_sent"] == 0
        assert kpis["spontaneous_count"] == 0
        assert kpis["interviews_count"] == 0
    finally:
        db.close()
        cfg_module.get_settings.cache_clear()


def test_cv_parser_reads_pdf_and_extracts_verified_entities(tmp_path) -> None:
    pdf_path = tmp_path / "my_cv.pdf"
    _write_pdf_from_text(pdf_path, SAMPLE_ANONYMIZED_CV_TEXT)

    parsed = parse_cv_file(pdf_path)
    assert parsed.identity["email"] == "jordan.dupont@example.com"
    assert "Python" in parsed.verified_technologies
    assert "Docker" in parsed.verified_technologies
    assert "Active Directory" in parsed.verified_technologies
    assert "PostgreSQL" in parsed.verified_technologies
    assert "Kubernetes" not in parsed.verified_technologies
    assert "CISSP" not in parsed.verified_certifications
    assert "2026" in parsed.verified_years
    assert len(parsed.experiences) >= 2
    assert len(parsed.education) >= 1


def test_fact_check_cv_blocks_hallucinated_companies_diplomas_certs_and_techs() -> None:
    source_cv = parse_cv_text(SAMPLE_ANONYMIZED_CV_TEXT, source_path="data/my_cv.pdf")

    # 1. Faithful tailored CV passes with 0 violations
    faithful = {
        "summary": "Diplômé d'un BUT Informatique (Bac+3), expérimenté en Python, Docker, Linux et Active Directory.",
        "skills": {
            "Systèmes & Sécurité": ["Linux", "Active Directory", "BitLocker", "ServiceNow"],
            "Développement": ["Python", "FastAPI", "PostgreSQL", "Docker", "PowerShell 7"],
        },
        "experiences": source_cv.experiences,
        "projects": source_cv.projects,
        "education": source_cv.education,
        "certifications": [],
    }
    res_ok = fact_check_cv(faithful, source_cv)
    assert res_ok.passed is True
    assert res_ok.violations == []

    # 2. Hallucinated CV with invented company, diploma, certification, and tech MUST be caught and sanitized
    hallucinated = {
        "summary": "Ingénieur certifié CISSP avec expérience sur Kubernetes, Terraform et AWS chez Google en 2019.",
        "skills": {
            "Cloud": ["Docker", "Kubernetes", "Terraform", "AWS"],
            "Sécurité": ["Active Directory", "CISSP"],
        },
        "experiences": [
            {
                "role": "Cloud Architect",
                "company": "Google DeepMind",
                "period": "2019 - 2021",
                "highlights": ["Déploiement Kubernetes sur AWS"],
            }
        ],
        "projects": source_cv.projects,
        "education": [
            {
                "school": "MIT Boston",
                "degree": "Doctorat en Cybersécurité",
                "period": "2018 - 2021",
                "details": "",
            }
        ],
        "certifications": ["CISSP"],
    }
    res_bad = fact_check_cv(hallucinated, source_cv)
    assert res_bad.passed is False
    assert any("Google DeepMind" in v for v in res_bad.violations)
    assert any("MIT Boston" in v or "Doctorat" in v for v in res_bad.violations)
    assert any("CISSP" in v for v in res_bad.violations)
    assert any("Kubernetes" in v for v in res_bad.violations)
    assert any("Terraform" in v for v in res_bad.violations)
    assert any("AWS" in v for v in res_bad.violations)

    # Verify sanitized_cv stripped every hallucinated item
    sanitized_flat_skills = [
        it for grp in res_bad.sanitized_cv["skills"].values() for it in grp
    ]
    assert "Kubernetes" not in sanitized_flat_skills
    assert "AWS" not in sanitized_flat_skills
    assert "CISSP" not in sanitized_flat_skills
    assert res_bad.sanitized_cv["certifications"] == []
    assert all(e["company"] != "Google DeepMind" for e in res_bad.sanitized_cv["experiences"])


def test_agent_spontaneous_targets_idf_final_clients_and_skips_existing(tmp_path) -> None:
    pdf_path = tmp_path / "my_cv.pdf"
    _write_pdf_from_text(pdf_path, SAMPLE_ANONYMIZED_CV_TEXT)
    db_path = tmp_path / "spontaneous_test.db"
    out_dir = tmp_path / "pdfs"

    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        my_cv_pdf_path=str(pdf_path),
        output_dir=str(out_dir),
        ollama_base_url="http://127.0.0.1:19999",
        gmail_credentials_path=str(tmp_path / "missing_creds.json"),
        gmail_token_path=str(tmp_path / "missing_token.json"),
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        # Pre-insert an open offer for EDF so Agent_Spontaneous skips EDF automatically
        db.add(
            Application(
                external_id="open-edf-1",
                application_type=ApplicationType.OFFRE.value,
                company="EDF",
                sector="Énergie / Smart Grids",
                title="Alternant Ingénieur Cybersécurité",
                domain="Cybersécurité",
                city="Paris",
                department_code="75",
                department_name="Paris",
                offer_url="https://edf.fr/jobs/1",
            )
        )
        db.commit()

        orch = CareerHunterOrchestrator(settings=cfg)
        res = orch.run_spontaneous_pipeline(
            db,
            max_companies=3,
            company_names=["EDF", "RTE (Réseau de Transport d'Électricité)", "Thales", "Safran"],
            submit_via_playwright=False,
            create_gmail_drafts=False,
        )

        assert "EDF" in res["skipped_existing"]
        assert res["created_count"] == 3

        spont_apps = (
            db.query(Application)
            .filter(Application.application_type == ApplicationType.SPONTANEE.value)
            .all()
        )
        assert len(spont_apps) == 3
        for app in spont_apps:
            assert app.department_code in {"75", "77", "78", "91", "92", "93", "94", "95"}
            assert "ESME" in app.title
            assert "3 ans" in app.title
            assert "2027" in app.title
            assert app.cover_letter is not None and "ESME" in app.cover_letter
            assert app.fact_check_passed is True
            assert app.ats_match_score is not None and app.ats_match_score >= 50
            assert app.cv_pdf_path and Path(app.cv_pdf_path).exists()
            assert Path(app.cv_pdf_path).read_bytes().startswith(b"%PDF")
    finally:
        db.close()


def test_fact_check_cv_explicitly_authorizes_esme_3_years_2027() -> None:
    # Even if a source CV doesn't spell out the full ESME name, ESME + Alternance 3 ans — Rentrée 2027 is authorized
    minimal_source = parse_cv_text(
        "ALEX TEST\nEmail: alex@example.com\nCOMPÉTENCES\nPython, Linux, Docker\n"
        "EXPÉRIENCES PROFESSIONNELLES\nTechnicien IT — Site Critique 2025\n• Support N1.\n"
        "FORMATION\nIUT Paris 2022 - 2025\nBUT Informatique (Bac+3)\n",
        source_path="data/my_cv.pdf",
    )
    tailored_esme = {
        "summary": "Étudiant en cycle ingénieur à l'ESME — Alternance 3 ans (Rentrée Septembre 2027). Compétences Python, Linux, Docker.",
        "skills": {"Tech": ["Python", "Linux", "Docker"]},
        "experiences": minimal_source.experiences,
        "projects": [],
        "education": [
            {
                "school": "ESME — École Spéciale de Mécanique et d'Électricité",
                "degree": "Cycle Ingénieur — Alternance 3 ans — Rentrée 2027",
                "period": "2027 - 2030",
                "details": "",
            },
            *minimal_source.education,
        ],
        "certifications": [],
    }
    res = fact_check_cv(tailored_esme, minimal_source)
    assert res.passed is True, f"Unexpected violations: {res.violations}"


def test_auto_send_emails_with_pdf_attachment_dedup_and_daily_cap(tmp_path) -> None:
    import base64
    from unittest.mock import MagicMock

    from app.agents.mail_tracker import AgentMailTracker
    from app.database import ApplicationStatus

    db_path = tmp_path / "gmail_send_test.db"
    pdf_path = tmp_path / "CV_EDF_1.pdf"
    _write_pdf_from_text(pdf_path, SAMPLE_ANONYMIZED_CV_TEXT)

    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        auto_send_emails=True,
        max_daily_emails=2,
        email_min_delay_seconds=0,
        email_max_delay_seconds=0,
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        # Build mock Gmail service capturing raw MIME payloads
        sent_raw_payloads: list[bytes] = []
        mock_service = MagicMock()

        def _fake_send(userId, body):
            sent_raw_payloads.append(base64.urlsafe_b64decode(body["raw"]))
            call_mock = MagicMock()
            call_mock.execute.return_value = {"id": f"gmail-msg-{len(sent_raw_payloads)}"}
            return call_mock

        mock_service.users.return_value.messages.return_value.send.side_effect = _fake_send

        tracker = AgentMailTracker(settings=cfg)

        app1 = Application(
            external_id="spont-edf-1",
            application_type=ApplicationType.SPONTANEE.value,
            company="EDF",
            sector="Énergie",
            title="Alternant Ingénieur ESME 3 ans",
            domain="Cybersécurité",
            city="Paris",
            department_code="75",
            department_name="Paris",
            offer_url="https://edf.fr",
            cv_pdf_path=str(pdf_path),
            status=ApplicationStatus.TAILORED.value,
        )
        db.add(app1)
        db.commit()
        db.refresh(app1)

        # 1. First real send succeeds, attaches PDF, saves gmail_message_id, marks POSTULE_AUTO
        res1 = tracker.send_application_email(
            db=db,
            application=app1,
            to_email="recrutement@edf.example.com",
            subject="Candidature Alternance ESME 3 ans",
            body="Bonjour, voici ma candidature ESME 3 ans rentrée 2027.",
            attachment_path=pdf_path,
            service=mock_service,
            enforce_delay=False,
        )
        assert res1["sent"] is True
        assert res1["gmail_message_id"] == "gmail-msg-1"
        assert app1.status == ApplicationStatus.POSTULE_AUTO.value
        assert app1.sent_email_at is not None
        assert b"application/pdf" in sent_raw_payloads[0]
        assert b"CV_EDF_1.pdf" in sent_raw_payloads[0]

        # 2. Anti-duplicate guardrail blocks sending a second email to the same company (EDF)
        app_dup = Application(
            external_id="spont-edf-2",
            application_type=ApplicationType.SPONTANEE.value,
            company="EDF",
            sector="Énergie",
            title="Autre poste EDF",
            domain="Cloud & Infrastructure Réseau",
            city="Paris",
            department_code="75",
            department_name="Paris",
            offer_url="https://edf.fr/2",
            status=ApplicationStatus.TAILORED.value,
        )
        db.add(app_dup)
        db.commit()
        db.refresh(app_dup)

        res_dup = tracker.send_application_email(
            db=db,
            application=app_dup,
            to_email="recrutement@edf.example.com",
            subject="Doublon EDF",
            body="Doublon",
            service=mock_service,
            enforce_delay=False,
        )
        assert res_dup["sent"] is False
        assert res_dup["reason"] == "duplicate_blocked"
        assert len(sent_raw_payloads) == 1

        # 3. Second distinct company succeeds (reaches MAX_DAILY_EMAILS=2)
        app2 = Application(
            external_id="spont-rte-1",
            application_type=ApplicationType.SPONTANEE.value,
            company="RTE",
            sector="Énergie",
            title="Alternant ESME RTE",
            domain="Énergie / Smart Grids",
            city="La Défense",
            department_code="92",
            department_name="Hauts-de-Seine",
            offer_url="https://rte.fr",
            status=ApplicationStatus.TAILORED.value,
        )
        db.add(app2)
        db.commit()
        db.refresh(app2)
        res2 = tracker.send_application_email(
            db=db,
            application=app2,
            to_email="rh@rte.example.com",
            subject="Candidature RTE",
            body="Bonjour RTE",
            service=mock_service,
            enforce_delay=False,
        )
        assert res2["sent"] is True
        assert len(sent_raw_payloads) == 2

        # 4. Third distinct company blocked by MAX_DAILY_EMAILS=2 cap
        app3 = Application(
            external_id="spont-thales-1",
            application_type=ApplicationType.SPONTANEE.value,
            company="Thales",
            sector="Défense",
            title="Alternant ESME Thales",
            domain="Cybersécurité",
            city="Élancourt",
            department_code="78",
            department_name="Yvelines",
            offer_url="https://thales.com",
            status=ApplicationStatus.TAILORED.value,
        )
        db.add(app3)
        db.commit()
        db.refresh(app3)
        res3 = tracker.send_application_email(
            db=db,
            application=app3,
            to_email="rh@thales.example.com",
            subject="Candidature Thales",
            body="Bonjour Thales",
            service=mock_service,
            enforce_delay=False,
        )
        assert res3["sent"] is False
        assert res3["reason"] == "daily_limit_reached"
        assert len(sent_raw_payloads) == 2
    finally:
        db.close()


def test_generated_pdf_contains_zero_internal_ats_metadata(tmp_path) -> None:
    """Extract generated PDF text via pypdf and fail if ANY internal ATS/debug marker leaks onto the CV."""
    from pypdf import PdfReader

    from app.agents.tailor import AgentTailor
    from app.database import ApplicationStatus

    src_pdf = tmp_path / "my_cv.pdf"
    _write_pdf_from_text(src_pdf, SAMPLE_ANONYMIZED_CV_TEXT)
    db_path = tmp_path / "pdf_leak_test.db"
    out_dir = tmp_path / "out_pdfs"

    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        my_cv_pdf_path=str(src_pdf),
        output_dir=str(out_dir),
        ollama_base_url="http://127.0.0.1:19999",
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        app_row = Application(
            external_id="spont-sncf-clean-check",
            application_type=ApplicationType.SPONTANEE.value,
            company="SNCF",
            company_badge="Client Final / Grand Groupe",
            sector="Transport & Infrastructures",
            title="Candidature Spontanée — Alternant Ingénieur ESME Cloud & Infrastructure Réseau (3 ans, Sept. 2027)",
            domain="Cloud & Infrastructure Réseau",
            city="Saint-Denis",
            department_code="93",
            department_name="Seine-Saint-Denis",
            offer_url="https://www.emploi.sncf.com",
            description="Infrastructure réseau, Linux, Docker, Python, PowerShell, Active Directory.",
            status=ApplicationStatus.DISCOVERED.value,
        )
        db.add(app_row)
        db.commit()
        db.refresh(app_row)

        tailor = AgentTailor(settings=cfg)
        result = tailor.tailor_application(db, app_row)

        # Internal metrics MUST still be recorded in DB
        assert result["ats_score"] >= 50
        assert app_row.ats_match_score == result["ats_score"]
        assert app_row.fact_check_passed is True

        # Generated PDF MUST be 1 clean A4 page with ZERO GitHub links, ZERO internal ATS markers, and ZERO broken bullets
        reader = PdfReader(result["cv_pdf_path"])
        assert len(reader.pages) == 1, f"Expected 1-page A4 CV, got {len(reader.pages)} pages"
        full_pdf_text = "\n".join((page.extract_text() or "") for page in reader.pages)
        forbidden_markers = [
            "github.com",
            "Score ATS",
            "Mots-clés ATS",
            "Cible :",
            "Candidature Spontanée",
            "fact_check",
            "SNCF",
            "I'ESME",
        ]
        for marker in forbidden_markers:
            assert marker.lower() not in full_pdf_text.lower(), (
                f"Fuite interdite '{marker}' détectée dans le PDF généré !"
            )
        # Ensure no orphan empty bullets
        for line in full_pdf_text.splitlines():
            assert line.strip() != "•", "Puce orpheline vide détectée dans le PDF !"

        # Clean 2-column human structure MUST be present
        assert "PROFIL" in full_pdf_text
        assert "CONTACT" in full_pdf_text
        assert "FORMATION" in full_pdf_text
        assert "ESME" in full_pdf_text
        assert "2027" in full_pdf_text
    finally:
        db.close()


def test_esme_school_info_loaded_and_used_by_coach_and_human_spontaneous_messages(tmp_path) -> None:
    """
    Verify:
      1. `data/esme_school_info.json` loads official CTI/OPCO/3-year A1-A2-A3 rhythm cleanly.
      2. `Agent_Coach` integrates ESME's 3-year progressive rhythm in its interview prep brief.
      3. `Agent_Spontaneous` generates varied, <200-word human messages with ZERO banned AI clichés and ZERO github.com.
    """
    from app.agents.coach import AgentCoach
    from app.agents.tailor import BANNED_AI_CLICHES, compose_human_application_message
    from app.config import load_esme_school_info

    esme = load_esme_school_info()
    assert esme["short_name"] == "ESME"
    assert "CTI" in esme["accreditation"]
    assert "OPCO" in esme["funding"]
    assert esme["calendar_3_years"]["A1"]["semester_1"]["company_weeks"] == 11
    assert esme["calendar_3_years"]["A1"]["semester_2"]["international_company_weeks"] == 12
    assert esme["calendar_3_years"]["A2"]["semester_3"]["company_weeks"] == 17
    assert esme["calendar_3_years"]["A3"]["semester_6"]["company_weeks"] == 22

    src = parse_cv_text(SAMPLE_ANONYMIZED_CV_TEXT, source_path="data/my_cv.pdf")

    # Verify varied human messages across 4 distinct companies
    bodies: list[str] = []
    for comp, sector, dom, city in [
        ("EDF", "Énergie / Smart Grids", "Cloud & Infrastructure Réseau", "Paris"),
        ("Thales", "Défense & Aéronautique", "Cybersécurité", "Élancourt"),
        ("BNP Paribas", "Banque & Finance", "Data Engineering", "Montreuil"),
        ("Capgemini", "ESN / Services Numériques", "Cloud & Infrastructure Réseau", "Issy-les-Moulineaux"),
    ]:
        subj, body = compose_human_application_message(
            source_cv=src,
            company=comp,
            sector=sector,
            domain=dom,
            city=city,
            esme_info=esme,
            is_spontaneous=True,
        )
        words = body.split()
        assert 80 <= len(words) < 200, f"Message trop long/court ({len(words)} mots) pour {comp}"
        assert "github.com" not in body.lower()
        assert "github.com" not in subj.lower()
        assert "—" not in body, "Tiret cadratin excessif trouvé dans l'email"
        assert "ESME" in body
        for cliche in BANNED_AI_CLICHES:
            assert cliche not in body.lower(), f"Cliché IA interdit '{cliche}' détecté pour {comp}"
        bodies.append(body)

    assert len(set(bodies)) == 4, "Les messages doivent varier d'une entreprise à l'autre"

    # Verify Agent_Coach injects ESME 3-year rhythm summary
    db_path = tmp_path / "coach_esme_test.db"
    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        ollama_base_url="http://127.0.0.1:19999",
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        app_row = Application(
            external_id="coach-esme-1",
            company="RTE",
            company_badge="Client Final / Grand Groupe",
            sector="Énergie / Smart Grids",
            title="Alternant Ingénieur Cybersécurité",
            domain="Cybersécurité",
            city="La Défense",
            department_code="92",
            department_name="Hauts-de-Seine",
            offer_url="https://rte-france.com",
        )
        db.add(app_row)
        db.commit()
        db.refresh(app_row)

        coach = AgentCoach(settings=cfg)
        prep = coach.generate_prep(db, app_row)
        assert "esme_rhythm_summary" in prep
        assert "CTI" in prep["esme_rhythm_summary"]
        assert "OPCO" in prep["esme_rhythm_summary"]
        assert "22 sem." in prep["esme_rhythm_summary"]
    finally:
        db.close()


def test_spontaneous_accepts_idf_esn_and_rejects_non_idf_while_scout_blocks_esn(tmp_path) -> None:
    """
    Verify:
      1. Agent_Spontaneous accepts ESN companies in Île-de-France (75-95) with badge 'ESN'.
      2. Agent_Spontaneous still strictly rejects non-Île-de-France companies (e.g. Lyon 69).
      3. Agent_Scout continues to enforce strict Zero-ESN on classic published job offers.
    """
    from app.agents.scout import AgentScout, RawJobOffer

    src_pdf = tmp_path / "my_cv.pdf"
    _write_pdf_from_text(src_pdf, SAMPLE_ANONYMIZED_CV_TEXT)
    db_path = tmp_path / "esn_split_policy.db"
    out_dir = tmp_path / "out_pdfs"

    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        my_cv_pdf_path=str(src_pdf),
        output_dir=str(out_dir),
        ollama_base_url="http://127.0.0.1:19999",
        gmail_credentials_path=str(tmp_path / "no_creds.json"),
        gmail_token_path=str(tmp_path / "no_token.json"),
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        orch = CareerHunterOrchestrator(settings=cfg)

        # 1 & 2. Agent_Spontaneous accepts IDF ESNs and rejects non-IDF
        spont_res = orch.spontaneous.run(
            db=db,
            max_companies=5,
            custom_targets=[
                {
                    "company": "Capgemini",
                    "company_type": "ESN",
                    "sector": "ESN / Services Numériques",
                    "city": "Issy-les-Moulineaux",
                    "department_code": "92",
                    "domains": ["Cloud & Infrastructure Réseau", "Cybersécurité"],
                    "spontaneous_url": "https://www.capgemini.com/fr-fr/carrieres/",
                    "ats_type": "smartrecruiters",
                },
                {
                    "company": "Sopra Steria",
                    "company_type": "ESN",
                    "sector": "ESN / Cyber",
                    "city": "Paris",
                    "department_code": "75",
                    "domains": ["Cybersécurité"],
                    "spontaneous_url": "https://www.soprasteria.fr/carrieres",
                    "ats_type": "smartrecruiters",
                },
                {
                    "company": "LyonTech ESN",
                    "company_type": "ESN",
                    "sector": "ESN",
                    "city": "Lyon",
                    "department_code": "69",
                    "domains": ["Cloud & Infrastructure Réseau"],
                    "spontaneous_url": "https://example.com/lyontech",
                    "ats_type": "generic",
                },
            ],
            submit_via_playwright=False,
            create_gmail_drafts=False,
        )
        assert spont_res["created_count"] == 2
        assert len(spont_res["rejected_filters"]) == 1
        assert spont_res["rejected_filters"][0]["company"] == "LyonTech ESN"

        created_rows = db.query(Application).all()
        assert {r.company for r in created_rows} == {"Capgemini", "Sopra Steria"}
        assert all(r.company_badge == "ESN" for r in created_rows)

        # 3. Agent_Scout MUST STILL block ESNs on classic published offers
        scout = AgentScout(settings=cfg)
        scout_res = scout.run(
            db=db,
            raw_offers=[
                RawJobOffer(
                    external_id="classic-capgemini-92",
                    company="Capgemini",
                    sector="ESN",
                    title="Alternant Ingénieur Cybersécurité & Cloud (3 ans — Septembre 2027)",
                    location="Issy-les-Moulineaux (92130)",
                    description="Alternance 36 mois Linux, Python, Docker, Active Directory, PowerShell.",
                    offer_url="https://example.com/capgemini-offer",
                    source_portal="SmartRecruiters",
                    ats_type="smartrecruiters",
                )
            ],
        )
        assert scout_res["accepted_new"] == 0
        assert scout_res["rejected_count"] == 1
        assert scout_res["rejected"][0]["filter"] == "ANTI_ESN"
    finally:
        db.close()

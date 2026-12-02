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
            assert app.fact_check_passed is True
            assert app.ats_match_score is not None and app.ats_match_score >= 50
            assert app.cv_pdf_path and Path(app.cv_pdf_path).exists()
            assert Path(app.cv_pdf_path).read_bytes().startswith(b"%PDF")
    finally:
        db.close()

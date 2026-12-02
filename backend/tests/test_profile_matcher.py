"""Unit tests for ProfileMatcher scoring, hard rejections (PhD/+5yr/ESN/non-IDF/frontend), and MIN_MATCH_SCORE threshold."""

from __future__ import annotations

import pytest

from app.agents.scout import AgentScout, RawJobOffer
from app.agents.tailor import AgentTailor
from app.config import Settings
from app.database import init_db
from app.services.cv_parser import parse_cv_text
from app.services.profile_matcher import ProfileMatcher

SOURCE_CV_TEXT = """
ALEX MARTIN
Technicien Support Informatique N1 / N2 — Systèmes & Réseaux
Email : alex@example.com | Localisation : Île-de-France
COMPÉTENCES TECHNIQUES
Support N1/N2 : ServiceNow, MECM, Active Directory, BitLocker, Microsoft 365, SharePoint.
Réseaux & Systèmes : Windows 10/11, Linux, TCP/IP, DNS, DHCP, VPN, Wi-Fi.
Automatisation & Développement : PowerShell 7, Python, FastAPI, PostgreSQL, MariaDB, Java, Docker, Git, Ollama, ChromaDB.
EXPÉRIENCES PROFESSIONNELLES
Technicien Support Informatique — Operateur Parc | Île-de-France 2026
• Support N1/N2, ServiceNow, Active Directory, MECM.
FORMATION
IUT Paris | Île-de-France 09/2022 – 06/2026
BUT Informatique (Bac+3).
ESME – École d'Ingénieurs | Paris – Ivry-sur-Seine Admis Cycle Ingénieur
"""


@pytest.fixture()
def source_cv():
    return parse_cv_text(SOURCE_CV_TEXT, source_path="data/my_cv.pdf")


def test_profile_matcher_scores_strong_idf_final_client_match_above_70(source_cv) -> None:
    matcher = ProfileMatcher()
    res = matcher.evaluate(
        company="RTE (Réseau de Transport d'Électricité)",
        title="Alternant Ingénieur Cybersécurité & Infrastructure Réseau (3 ans — Septembre 2027)",
        location="La Défense (92400)",
        description=(
            "Contrat d'apprentissage de 36 mois à partir de septembre 2027 pour étudiant cycle ingénieur. "
            "Missions : administration Linux, Active Directory, scripts Python et PowerShell, Docker, "
            "supervision réseaux TCP/IP, DNS, VPN et gestion des incidents ServiceNow."
        ),
        source_cv=source_cv,
    )
    assert res.is_eligible is True
    assert res.passes_threshold is True
    assert res.match_score >= 85
    assert res.contract_duration == "36 mois (3 ans)"
    assert res.start_date_detected == "Septembre 2027"
    assert "Python" in res.matched_skills
    assert "Linux" in res.matched_skills
    assert "Docker" in res.matched_skills
    assert res.role is not None and res.role.domain in res.match_reason


@pytest.mark.parametrize(
    "company,title,location,description,expected_filter",
    [
        ("EDF", "Ingénieur Cybersécurité Senior — 7 ans d'expérience CDI", "Paris (75008)", "Poste CDI confirmé minimum 7 ans d'expérience.", "SENIOR_OR_PHD"),
        ("Thales", "Chercheur Doctorat PhD Sécurité Quantique", "Élancourt (78)", "Titulaire d'un Doctorat / PhD exigé.", "SENIOR_OR_PHD"),
        ("Capgemini", "Alternant Ingénieur Cloud (3 ans)", "Issy-les-Moulineaux (92)", "Mission chez nos clients grands comptes.", "ANTI_ESN"),
        ("Airbus", "Alternant Ingénieur Systèmes Embarqués", "Toulouse (31700)", "Contrat d'apprentissage 36 mois.", "GEO_IDF"),
        ("LVMH", "Alternant Développeur Front-End React / Intégrateur Web", "Paris (75008)", "Intégration HTML/CSS.", "ROLE"),
        ("Air Liquide", "Alternance - Siège Social - Group Category Specialist H/F", "Paris (75007)", "Leader de l'énergie et de l'hydrogène, poste achats/procurement.", "ROLE"),
    ],
)
def test_profile_matcher_hard_rejections(
    source_cv, company: str, title: str, location: str, description: str, expected_filter: str
) -> None:
    matcher = ProfileMatcher()
    res = matcher.evaluate(company, title, location, description, source_cv)
    assert res.is_eligible is False
    assert res.passes_threshold is False
    assert res.match_score == 0
    assert res.rejected_by == expected_filter


def test_scout_enforces_min_match_score_threshold(tmp_path, source_cv) -> None:
    db_path = tmp_path / "matcher_threshold.db"
    cfg = Settings(
        app_mode="live",
        database_path=str(db_path),
        min_match_score=85,  # strict threshold to separate high vs medium match
        ollama_base_url="http://127.0.0.1:19999",
        enable_scheduler=False,
    )
    factory = init_db(db_path)
    db = factory()
    try:
        offers = [
            RawJobOffer(
                external_id="high-match-rte",
                company="RTE (Réseau de Transport d'Électricité)",
                sector="Énergie / Smart Grids",
                title="Alternant Ingénieur Cybersécurité & Réseaux (3 ans — Septembre 2027)",
                location="La Défense (92400)",
                description="Alternance 36 mois rentrée 2027 : Linux, Python, PowerShell, Active Directory, Docker, TCP/IP, VPN, ServiceNow.",
                offer_url="https://rte-france.com/job/1",
                source_portal="Workday",
                ats_type="workday",
            ),
            RawJobOffer(
                external_id="lower-match-embedded",
                company="Valeo",
                sector="Industrie",
                title="Alternant Ingénieur Systèmes Embarqués FPGA VHDL (12 mois)",
                location="Créteil (94000)",
                description="Alternance 12 mois : développement FPGA, VHDL, STM32, FreeRTOS, Yocto, C++, Rust.",
                offer_url="https://valeo.com/job/2",
                source_portal="Workday",
                ats_type="workday",
            ),
        ]
        scout = AgentScout(settings=cfg)
        summary = scout.run(db, raw_offers=offers, source_cv=source_cv)
        assert summary["accepted_new"] == 1
        assert summary["below_threshold_count"] == 1
    finally:
        db.close()


def test_tailor_answers_screening_questions_with_esme_3_years_2027(source_cv) -> None:
    tailor = AgentTailor()
    assert "ESME" in tailor.answer_screening_question("Quelle est votre école d'ingénieurs ?", source_cv)
    assert "36 mois" in tailor.answer_screening_question("Durée du contrat d'apprentissage souhaitée ?", source_cv)
    assert "Septembre 2027" in tailor.answer_screening_question("Date de début / disponibilité ?", source_cv)

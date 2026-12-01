"""Unit tests for the Agent_MailTracker email response classifier and 14-day follow-up rule."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.agents.mail_tracker import AgentMailTracker, EmailResponseClassifier
from app.database import Application, ApplicationStatus, init_db


@pytest.fixture()
def classifier() -> EmailResponseClassifier:
    return EmailResponseClassifier(use_llm=False)


@pytest.mark.parametrize(
    "subject,body",
    [
        (
            "Safran — Accusé de réception de votre candidature",
            "Bonjour, nous avons bien reçu votre candidature pour le poste d'Alternant Ingénieur. Votre dossier sera étudié avec soin.",
        ),
        (
            "Confirmation de candidature — EDF",
            "Merci pour votre candidature. Celle-ci a bien été enregistrée dans notre espace recrutement.",
        ),
        (
            "Application received — Datadog Paris",
            "Thank you for applying! We have received your application for the Cloud SRE Apprenticeship.",
        ),
    ],
)
def test_classifies_acknowledgement_emails(
    classifier: EmailResponseClassifier, subject: str, body: str
) -> None:
    res = classifier.classify(subject=subject, body=body)
    assert res.status == ApplicationStatus.ACCUSE_RECEPTION.value
    assert res.is_priority_alert is False


@pytest.mark.parametrize(
    "subject,body",
    [
        (
            "RTE — Invitation à un entretien technique Cybersécurité",
            "Bonjour, votre profil a retenu toute notre attention. Pouvez-vous nous transmettre vos disponibilités pour un entretien technique ?",
        ),
        (
            "Datadog — Coding Challenge & Technical Screen",
            "We are pleased to move forward with your application and invite you to a coding challenge followed by an interview.",
        ),
        (
            "Thales — Test technique Cyber & créneau d'échange RH",
            "Bonjour, nous souhaitons vous proposer un test technique Root-Me / cyber puis un entretien RH via notre lien calendly.com/thales.",
        ),
    ],
)
def test_classifies_positive_interview_emails_with_priority_alert(
    classifier: EmailResponseClassifier, subject: str, body: str
) -> None:
    res = classifier.classify(subject=subject, body=body)
    assert res.status == ApplicationStatus.ENTRETIEN_POSITIF.value
    assert res.is_priority_alert is True


@pytest.mark.parametrize(
    "subject,body",
    [
        (
            "Suite donnée à votre candidature — OVHcloud",
            "Bonjour, merci pour votre candidature. Malheureusement, nous ne pourrons pas donner suite à votre candidature car le poste a été pourvu.",
        ),
        (
            "Votre candidature chez BNP Paribas",
            "Nous sommes au regret de vous informer que votre profil n'a pas été retenu pour ce poste d'alternance.",
        ),
        (
            "Update on your application",
            "Thank you for applying. Unfortunately, we will not be moving forward and decided to proceed with other candidates whose experience matches more closely.",
        ),
    ],
)
def test_classifies_rejection_emails_even_when_starting_with_thank_you(
    classifier: EmailResponseClassifier, subject: str, body: str
) -> None:
    res = classifier.classify(subject=subject, body=body)
    assert res.status == ApplicationStatus.REFUS.value
    assert res.is_priority_alert is False


def test_triggers_followup_required_after_14_days(tmp_path) -> None:
    factory = init_db(tmp_path / "mail_followup_test.db")
    db = factory()
    try:
        stale_app = Application(
            external_id="edf-stale-92",
            company="EDF",
            sector="Énergie / Smart Grids",
            title="Alternant Ingénieur Smart Grids",
            domain="Énergie / Smart Grids",
            city="La Défense",
            department_code="92",
            department_name="Hauts-de-Seine",
            offer_url="https://edf.fr/jobs/1",
            status=ApplicationStatus.ACCUSE_RECEPTION.value,
            applied_at=datetime.now(timezone.utc) - timedelta(days=16),
        )
        db.add(stale_app)
        db.commit()
        db.refresh(stale_app)

        tracker = AgentMailTracker()
        res = tracker.sync(db, incoming_emails=[], mode="demo")

        db.refresh(stale_app)
        assert stale_app.id in res["followup_ids"]
        assert stale_app.status == ApplicationStatus.RELANCE_REQUISE.value
        assert stale_app.followup_draft_id is not None
        assert stale_app.followup_draft_body is not None
        assert "Relance candidature" in stale_app.followup_draft_body
    finally:
        db.close()

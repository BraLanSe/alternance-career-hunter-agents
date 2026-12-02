"""
Tests for Agent_ContactFinder, RGPD personal-email rejection, French corporate email normalization,
anti-bounce confidence gating in Agent_Spontaneous, and FastAPI contact endpoints.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from app.agents.contact_finder import AgentContactFinder
from app.agents.spontaneous import AgentSpontaneous
from app.config import Settings
from app.database import (
    Application,
    ApplicationStatus,
    DiscoveredContact,
    init_db,
)
from app.main import (
    FindContactsRequest,
    list_contacts,
    send_spontaneous_to_contact,
    trigger_find_contacts,
)
from app.services.email_enricher import (
    generate_candidate_email,
    infer_domain_pattern,
    normalize_name_part,
    split_full_name,
)
from app.services.email_verifier import (
    STATUS_GENERIC_HR,
    STATUS_LIKELY_PATTERN,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    verify_corporate_email,
)
from app.services.osint_search import (
    PublicCrawlResult,
    RawDiscoveredPerson,
    is_personal_email,
)


def _mock_mx_valid(_domain: str) -> tuple[bool, tuple[str, ...]]:
    return True, ("mx1.corporate-mail.eu", "mx2.corporate-mail.eu")


def _mock_mx_invalid(_domain: str) -> tuple[bool, tuple[str, ...]]:
    return False, ()


def test_strict_rgpd_rejection_of_personal_webmail_addresses() -> None:
    """Personal webmail domains (@gmail.com, @yahoo.fr, @outlook.com, etc.) MUST be strictly rejected."""
    forbidden = [
        "claire.martin@gmail.com",
        "recrutement@yahoo.fr",
        "thomas.dupont@outlook.com",
        "manager@hotmail.fr",
        "hr.team@orange.fr",
        "contact@free.fr",
        "campus@icloud.com",
        "admin@laposte.net",
    ]
    for addr in forbidden:
        assert is_personal_email(addr) is True
        res = verify_corporate_email(addr, evidence="public_page", mx_checker=_mock_mx_valid)
        assert res.is_corporate is False
        assert res.confidence_score == 0
        assert res.verification_status == STATUS_UNVERIFIED

    # Pattern generator MUST return None for personal domains
    assert generate_candidate_email("Claire Martin", "gmail.com", "first.last") is None
    assert generate_candidate_email("Claire Martin", "yahoo.fr", "f.last") is None
    assert generate_candidate_email("Claire Martin", "outlook.com", "first-last") is None

    # Valid corporate address with MX MUST pass (confirmed_pattern -> LIKELY_PATTERN >= 70, public_page -> VERIFIED >= 85)
    corp_pattern = verify_corporate_email(
        "claire.martin@thalesgroup.com",
        evidence="confirmed_pattern",
        mx_checker=_mock_mx_valid,
    )
    assert corp_pattern.is_corporate is True
    assert corp_pattern.has_mx is True
    assert corp_pattern.confidence_score >= 70
    assert corp_pattern.verification_status == STATUS_LIKELY_PATTERN

    corp_public = verify_corporate_email(
        "claire.martin@thalesgroup.com",
        evidence="public_page",
        mx_checker=_mock_mx_valid,
    )
    assert corp_public.confidence_score >= 85
    assert corp_public.verification_status == STATUS_VERIFIED


def test_corporate_email_normalization_accents_and_compound_names() -> None:
    """French accents, cedillas, and compound/noble names MUST normalize cleanly for corporate patterns."""
    assert normalize_name_part("Élodie François-Gérard") == "elodie francois-gerard"
    assert split_full_name("Élodie François") == ("elodie", "francois")
    assert split_full_name("Jean-Baptiste De La Fontaine") == ("jean-baptiste", "delafontaine")

    assert (
        generate_candidate_email("Élodie François", "rte-france.com", "first.last")
        == "elodie.francois@rte-france.com"
    )
    assert (
        generate_candidate_email("Élodie François", "rte-france.com", "f.last")
        == "e.francois@rte-france.com"
    )
    assert (
        generate_candidate_email("Jean-Baptiste De La Fontaine", "thalesgroup.com", "first.last")
        == "jean-baptiste.delafontaine@thalesgroup.com"
    )
    assert (
        generate_candidate_email("Camille Lefèvre", "datadoghq.com", "first-last")
        == "camille-lefevre@datadoghq.com"
    )

    # Pattern inference from publicly published corporate emails
    pat1, conf1 = infer_domain_pattern(
        ["jean.dupont@edf.fr", "sophie.martin@edf.fr", "perso@gmail.com"],
        domain="edf.fr",
    )
    assert pat1 == "first.last"
    assert conf1 is True

    pat2, conf2 = infer_domain_pattern(
        ["c.durand@safrangroup.com", "m.moreau@safrangroup.com"],
        domain="safrangroup.com",
    )
    assert pat2 == "f.last"
    assert conf2 is True


def test_spontaneous_blocks_low_confidence_antibounce_and_personalizes_verified_contact(
    tmp_path: Path,
) -> None:
    """
    Agent_Spontaneous MUST:
      1. Block auto-sending when contact.confidence_score < MIN_EMAIL_CONFIDENCE (anti-bounce).
      2. Personalize greeting ('Bonjour Claire,') and send via mocked Gmail when confidence >= threshold.
    """
    db_file = tmp_path / "contact_spont.db"
    out_dir = tmp_path / "output"
    cfg = Settings(
        app_mode="live",
        database_path=str(db_file),
        output_dir=str(out_dir),
        auto_send_emails=True,
        min_email_confidence=70,
        max_daily_emails=20,
    )
    session_factory = init_db(db_file)

    with session_factory() as db:
        # 1) Unverified / low-confidence contact (45% < 70%) -> MUST be blocked by anti-bounce
        low_contact = DiscoveredContact(
            company_name="Air Liquide",
            domain="airliquide.com",
            full_name="Marc Inconnu",
            role="Campus Manager",
            department_target="RH / Campus",
            email="marc.inconnu@airliquide.com",
            confidence_score=45,
            verification_status=STATUS_UNVERIFIED,
            priority_rank=4,
            used_for_application=False,
        )
        # 2) High-confidence verified contact (90% >= 70%) -> MUST personalize & send
        high_contact = DiscoveredContact(
            company_name="Thales",
            domain="thalesgroup.com",
            full_name="Claire Moreau",
            role="Campus Manager & Relations Écoles",
            department_target="RH / Campus",
            email="claire.moreau@thalesgroup.com",
            linkedin_url="https://www.linkedin.com/in/claire-moreau-thales",
            confidence_score=90,
            verification_status=STATUS_VERIFIED,
            priority_rank=1,
            used_for_application=False,
        )
        db.add_all([low_contact, high_contact])
        db.commit()
        db.refresh(low_contact)
        db.refresh(high_contact)

        spont = AgentSpontaneous(settings=cfg)
        mock_gmail = MagicMock()
        mock_gmail.users.return_value.messages.return_value.send.return_value.execute.return_value = {
            "id": "gmail-msg-verified-001"
        }

        # Anti-bounce check
        blocked_res = spont.send_to_discovered_contact(db, low_contact, gmail_service=mock_gmail)
        assert blocked_res["sent"] is False
        assert blocked_res["reason"] == "confidence_below_threshold"
        assert blocked_res["application"]["status"] == ApplicationStatus.ACTION_REQUIRED.value
        assert "ANTI-REBOND" in (blocked_res["application"]["action_required_reason"] or "")
        mock_gmail.users.return_value.messages.return_value.send.assert_not_called()

        # Verified contact check
        sent_res = spont.send_to_discovered_contact(db, high_contact, gmail_service=mock_gmail)
        assert sent_res["sent"] is True
        assert sent_res["gmail_message_id"] == "gmail-msg-verified-001"
        assert sent_res["application"]["contact_name"] == "Claire Moreau"
        assert sent_res["application"]["contact_email"] == "claire.moreau@thalesgroup.com"
        assert "Bonjour Claire," in (sent_res["application"]["cover_letter"] or "")
        db.refresh(high_contact)
        assert high_contact.used_for_application is True
        mock_gmail.users.return_value.messages.return_value.send.assert_called_once()


def test_contact_finder_pipeline_and_fastapi_endpoints_with_mocked_osint(
    tmp_path: Path, monkeypatch
) -> None:
    """
    Verify Agent_ContactFinder priority ranking (HR -> IT Manager -> Generic HR) and FastAPI
    endpoints `/api/agents/find-contacts`, `/api/contacts`, and `/api/contacts/{id}/send-spontaneous`.
    """
    db_file = tmp_path / "contacts_api.db"
    out_dir = tmp_path / "output"
    cfg = Settings(
        app_mode="live",
        database_path=str(db_file),
        output_dir=str(out_dir),
        gmail_token_path=str(tmp_path / "no_token.json"),
        gmail_credentials_path=str(tmp_path / "no_creds.json"),
        auto_send_emails=False,
        min_email_confidence=70,
    )
    session_factory = init_db(db_file)

    def _fake_crawler(domain: str, base_url: str = "") -> PublicCrawlResult:
        return PublicCrawlResult(
            domain=domain,
            generic_hr_emails=[(f"alternance@{domain}", f"https://{domain}/carrieres")],
            nominative_emails=[
                (f"paul.dupont@{domain}", f"https://{domain}/presse"),
                ("leak@gmail.com", f"https://{domain}/contact"),
            ],
        )

    def _fake_searcher(
        company: str, domain: str, max_results: int = 8, enable_delay: bool = False
    ) -> list[RawDiscoveredPerson]:
        return [
            RawDiscoveredPerson(
                full_name="Sophie Bernard",
                role="Campus Manager & Relations Écoles",
                department_target="RH / Campus",
                linkedin_url="https://www.linkedin.com/in/sophie-bernard-rh",
                source_url="https://www.linkedin.com/in/sophie-bernard-rh",
            ),
            RawDiscoveredPerson(
                full_name="Thomas Lefèvre",
                role="Head of Cloud & Infrastructure",
                department_target="Manager IT",
                linkedin_url="https://www.linkedin.com/in/thomas-lefevre-cloud",
                source_url="https://www.linkedin.com/in/thomas-lefevre-cloud",
            ),
        ]

    # Patch CareerHunterOrchestrator inside app.main so route handlers run offline & deterministic
    import app.main as main_mod
    from app.agents.graph import CareerHunterOrchestrator

    def _build_mocked_orchestrator(_settings=None) -> CareerHunterOrchestrator:
        orch = CareerHunterOrchestrator(settings=cfg)
        orch.contact_finder = AgentContactFinder(
            settings=cfg,
            mx_checker=_mock_mx_valid,
            crawler=_fake_crawler,
            searcher=_fake_searcher,
        )
        orch.spontaneous.contact_finder = orch.contact_finder
        return orch

    monkeypatch.setattr(main_mod, "CareerHunterOrchestrator", _build_mocked_orchestrator)

    with session_factory() as db:
        # 1) POST /api/agents/find-contacts
        find_res = trigger_find_contacts(
            payload=FindContactsRequest(
                company_name="Thales",
                explicit_domain="thalesgroup.com",
                max_companies=1,
            ),
            db=db,
        )
        assert find_res["ok"] is True
        assert find_res["result"]["companies_scanned"] == 1
        assert find_res["result"]["total_contacts_found"] == 4
        assert find_res["result"]["total_verified"] == 4

        # 2) GET /api/contacts (sorted by priority_rank ASC, confidence_score DESC:
        #    HR/public VERIFIED (rank 1, 88%) -> HR LIKELY_PATTERN (rank 1, 78%) -> IT Manager (rank 2, 78%) -> Generic HR (rank 3, 82%))
        contacts = list_contacts(
            company="Thales",
            verification_status="ALL",
            min_confidence=70,
            db=db,
        )
        assert len(contacts) == 4
        emails_ordered = [c["email"] for c in contacts]
        assert emails_ordered == [
            "paul.dupont@thalesgroup.com",
            "sophie.bernard@thalesgroup.com",
            "thomas.lefevre@thalesgroup.com",
            "alternance@thalesgroup.com",
        ]
        assert contacts[0]["priority_rank"] == 1
        assert contacts[0]["verification_status"] == STATUS_VERIFIED
        assert contacts[1]["priority_rank"] == 1
        assert contacts[1]["verification_status"] == STATUS_LIKELY_PATTERN
        assert contacts[2]["priority_rank"] == 2
        assert contacts[2]["verification_status"] == STATUS_LIKELY_PATTERN
        assert contacts[3]["priority_rank"] == 3
        assert contacts[3]["verification_status"] == STATUS_GENERIC_HR

        # Verify NO personal email leaked into DB
        assert all("@gmail.com" not in c["email"] for c in contacts)

        # 3) Filter by verification_status
        generic_only = list_contacts(
            company=None,
            verification_status=STATUS_GENERIC_HR,
            min_confidence=None,
            db=db,
        )
        assert len(generic_only) == 1
        assert generic_only[0]["email"] == "alternance@thalesgroup.com"

        # 4) Verify invalid MX downgrades status to UNVERIFIED (confidence 20%)
        no_mx = verify_corporate_email(
            "nobody@nonexistent-corp-xyz.fr",
            evidence="confirmed_pattern",
            mx_checker=_mock_mx_invalid,
        )
        assert no_mx.has_mx is False
        assert no_mx.verification_status == STATUS_UNVERIFIED
        assert no_mx.confidence_score < 70

        # 5) POST /api/contacts/{contact_id}/send-spontaneous (auto_send_emails=False -> creates app safely)
        sophie_contact = next(c for c in contacts if c["email"] == "sophie.bernard@thalesgroup.com")
        send_resp = send_spontaneous_to_contact(contact_id=sophie_contact["id"], db=db)
        assert send_resp["ok"] is True
        assert send_resp["application"]["contact_email"] == "sophie.bernard@thalesgroup.com"
        assert "Bonjour Sophie," in (send_resp["application"]["cover_letter"] or "")
        # Ensure DB stored the Application cleanly
        stored_app = db.get(Application, send_resp["application"]["id"])
        assert stored_app is not None
        assert stored_app.contact_name == "Sophie Bernard"

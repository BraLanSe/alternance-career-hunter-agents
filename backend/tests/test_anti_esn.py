"""Unit tests for the Zero-ESN filter (evolutive blacklist + prestation phrases + final clients)."""

from __future__ import annotations

import pytest

from app.filters.anti_esn import AntiESNFilter


@pytest.fixture()
def anti_esn() -> AntiESNFilter:
    return AntiESNFilter(use_llm=False)


@pytest.mark.parametrize(
    "company",
    [
        "Capgemini",
        "Capgemini Engineering",
        "Alten",
        "Sopra Steria",
        "Atos",
        "Accenture",
        "Devoteam",
        "CGI",
        "Aubay",
        "Wavestone",
        "Akkodis",
        "Astek",
        "Inetum",
        "Groupe SII",
        "Talan",
        "Onepoint",
    ],
)
def test_blocks_known_esn_companies(anti_esn: AntiESNFilter, company: str) -> None:
    res = anti_esn.evaluate(
        company=company,
        title="Alternant Ingénieur Cybersécurité (H/F)",
        description="Poste en Île-de-France sur des projets innovants.",
    )
    assert res.is_allowed is False
    assert res.is_esn is True
    assert res.classification == "ESN_BLACKLIST"


@pytest.mark.parametrize(
    "description",
    [
        "Vous interviendrez pour l'un de nos clients grands comptes du secteur bancaire.",
        "Une mission chez notre client à La Défense en cybersécurité SOC.",
        "En tant que cabinet de conseil en ingénierie, nous accompagnons nos partenaires.",
        "Mission en régie chez un acteur majeur de l'énergie en Île-de-France.",
        "Notre entreprise de services du numérique recherche un apprenti Cloud.",
        "Poste d'assistance technique au sein des équipes de nos clients.",
    ],
)
def test_blocks_stealth_prestation_offers(anti_esn: AntiESNFilter, description: str) -> None:
    res = anti_esn.evaluate(
        company="HexaTech Solutions",
        title="Apprenti Ingénieur Cloud & Réseau (H/F)",
        description=description,
    )
    assert res.is_allowed is False
    assert res.is_esn is True
    assert res.classification == "ESN_PRESTATION_MARKER"


def test_blocks_consulting_suffix_company(anti_esn: AntiESNFilter) -> None:
    res = anti_esn.evaluate(
        company="CyberShield Consulting",
        title="Alternant Ingénieur Sécurité",
        description="Équipe interne basée à Paris 75008.",
    )
    assert res.is_allowed is False
    assert res.is_esn is True


@pytest.mark.parametrize(
    "company",
    [
        "RTE (Réseau de Transport d'Électricité)",
        "EDF",
        "Enedis",
        "Thales",
        "Safran Electronics & Defense",
        "BNP Paribas",
        "Datadog",
        "Schneider Electric",
        "SNCF Réseau",
        "OVHcloud",
        "LVMH",
        "Air France",
    ],
)
def test_accepts_final_client_enterprises(anti_esn: AntiESNFilter, company: str) -> None:
    res = anti_esn.evaluate(
        company=company,
        title="Apprenti Ingénieur Cybersécurité & Infrastructure (H/F)",
        description="Rejoignez notre DSI interne pour sécuriser nos infrastructures critiques en Île-de-France.",
    )
    assert res.is_allowed is True
    assert res.is_esn is False
    assert res.classification == "FINAL_CLIENT"
    assert "Client Final" in res.company_badge


def test_dynamic_blacklist_mutation_in_temp_file(tmp_path) -> None:
    bl_file = tmp_path / "esn_test.json"
    filt = AntiESNFilter(blacklist_path=bl_file, use_llm=False)

    assert filt.evaluate("ShadowPresta Corp", "Ingénieur Cloud", "Équipe interne").is_allowed is True
    filt.add_blacklisted_company("ShadowPresta Corp")
    assert filt.evaluate("ShadowPresta Corp", "Ingénieur Cloud", "Équipe interne").is_allowed is False

    filt.remove_blacklisted_company("ShadowPresta Corp")
    assert filt.evaluate("ShadowPresta Corp", "Ingénieur Cloud", "Équipe interne").is_allowed is True

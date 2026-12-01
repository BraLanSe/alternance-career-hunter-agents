"""Unit tests for the strict Île-de-France geographic filter (75, 77, 78, 91, 92, 93, 94, 95 ONLY)."""

from __future__ import annotations

import pytest

from app.filters.geo_filter import IDFGeoFilter


@pytest.fixture()
def geo() -> IDFGeoFilter:
    return IDFGeoFilter()


@pytest.mark.parametrize(
    "location,expected_dept",
    [
        ("Paris 13e (75013)", "75"),
        ("Meaux (77100) — Seine-et-Marne", "77"),
        ("Élancourt 78990", "78"),
        ("Massy (91300) — Essonne", "91"),
        ("La Défense (92400)", "92"),
        ("Saint-Denis (93200)", "93"),
        ("Créteil 94000", "94"),
        ("Cergy-Pontoise (95000)", "95"),
        ("Vélizy-Villacoublay (78)", "78"),
        ("Rueil-Malmaison, Hauts-de-Seine", "92"),
        ("Palaiseau — Plateau de Saclay", "91"),
        ("Montreuil, France", "93"),
        ("Ivry-sur-Seine", "94"),
        ("Champs-sur-Marne", "77"),
        ("Argenteuil", "95"),
    ],
)
def test_accepts_all_8_idf_departments(
    geo: IDFGeoFilter, location: str, expected_dept: str
) -> None:
    res = geo.check(location)
    assert res.is_valid_idf is True, f"Should accept IDF location: {location} ({res.reason})"
    assert res.department_code == expected_dept


@pytest.mark.parametrize(
    "location",
    [
        "Lyon (69003)",
        "Toulouse (31700)",
        "Nantes (44000)",
        "Bordeaux (33000)",
        "Lille (59000)",
        "Marseille (13001)",
        "Sophia Antipolis (06)",
        "Rennes, Ille-et-Vilaine",
        "Grenoble",
        "Strasbourg (67)",
        "Full Remote France",
        "100% Télétravail hors IDF",
        "Genève, Suisse",
        "",
    ],
)
def test_rejects_province_and_non_idf_locations(geo: IDFGeoFilter, location: str) -> None:
    res = geo.check(location)
    assert res.is_valid_idf is False, f"Should reject non-IDF location: {location}"

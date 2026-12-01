"""Strict Île-de-France geographic filter (75, 77, 78, 91, 92, 93, 94, 95 ONLY)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.config import IDF_DEPARTMENTS

IDF_CODES = set(IDF_DEPARTMENTS.keys())

# Major Île-de-France cities / business hubs mapped to their department code
IDF_CITY_TO_DEPT: dict[str, str] = {
    # 75 - Paris
    "paris": "75",
    # 77 - Seine-et-Marne
    "meaux": "77",
    "melun": "77",
    "chelles": "77",
    "pontault-combault": "77",
    "champs-sur-marne": "77",
    "marne-la-vallee": "77",
    "chessy": "77",
    "torcy": "77",
    "bussy-saint-georges": "77",
    "fontainebleau": "77",
    "moissy-cramayel": "77",
    "lieusaint": "77",
    "lognes": "77",
    "noisiell": "77",
    "noisiel": "77",
    # 78 - Yvelines
    "versailles": "78",
    "velizy": "78",
    "velizy-villacoublay": "78",
    "guyancourt": "78",
    "saint-quentin-en-yvelines": "78",
    "montigny-le-bretonneux": "78",
    "elancourt": "78",
    "poissy": "78",
    "saint-germain-en-laye": "78",
    "chatou": "78",
    "les mureaux": "78",
    "mantes-la-jolie": "78",
    "trappes": "78",
    "buc": "78",
    "jouy-en-josas": "78",
    "maurepas": "78",
    "plaisir": "78",
    "le chesnay": "78",
    "sartrouville": "78",
    # 91 - Essonne
    "palaiseau": "91",
    "saclay": "91",
    "gif-sur-yvette": "91",
    "orsay": "91",
    "massy": "91",
    "evry": "91",
    "evry-courcouronnes": "91",
    "courcouronnes": "91",
    "corbeil-essonnes": "91",
    "les ulis": "91",
    "bretigny-sur-orge": "91",
    "marcoul": "91",
    "marcoussis": "91",
    "villebon-sur-yvette": "91",
    "bièvres": "91",
    "bievres": "91",
    "vigneux-sur-seine": "91",
    "chilly-mazarin": "91",
    # 92 - Hauts-de-Seine
    "la defense": "92",
    "courbevoie": "92",
    "puteaux": "92",
    "nanterre": "92",
    "boulogne-billancourt": "92",
    "issy-les-moulineaux": "92",
    "levallois-perret": "92",
    "neuilly-sur-seine": "92",
    "rueil-malmaison": "92",
    "gennevilliers": "92",
    "colombes": "92",
    "bois-colombes": "92",
    "asnières-sur-seine": "92",
    "asnieres-sur-seine": "92",
    "clichy": "92",
    "meudon": "92",
    "clamart": "92",
    "chatillon": "92",
    "montrouge": "92",
    "malakoff": "92",
    "bagneux": "92",
    "antony": "92",
    "suresnes": "92",
    "saint-cloud": "92",
    "vanves": "92",
    "sevres": "92",
    "fontenay-aux-roses": "92",
    "le plessis-robinson": "92",
    "chatenay-malabry": "92",
    # 93 - Seine-Saint-Denis
    "saint-denis": "93",
    "saint-ouen": "93",
    "saint-ouen-sur-seine": "93",
    "montreuil": "93",
    "aubervilliers": "93",
    "pantin": "93",
    "bobigny": "93",
    "noisy-le-grand": "93",
    "aulnay-sous-bois": "93",
    "le bourget": "93",
    "tremblay-en-france": "93",
    "roissy": "93",
    "roissy-en-france": "95",
    "villepinte": "93",
    "rosny-sous-bois": "93",
    "bagnolet": "93",
    "la courneuve": "93",
    "drancy": "93",
    # 94 - Val-de-Marne
    "creteil": "94",
    "fontenay-sous-bois": "94",
    "ivry-sur-seine": "94",
    "vitry-sur-seine": "94",
    "villejuif": "94",
    "arcueil": "94",
    "gentilly": "94",
    "cachan": "94",
    "charenton-le-pont": "94",
    "vincennes": "94",
    "saint-mande": "94",
    "maisons-alfort": "94",
    "alfortville": "94",
    "rungis": "94",
    "orly": "94",
    "thiais": "94",
    "champigny-sur-marne": "94",
    "nogent-sur-marne": "94",
    "saint-maur-des-fosses": "94",
    # 95 - Val-d'Oise
    "cergy": "95",
    "cergy-pontoise": "95",
    "pontoise": "95",
    "argenteuil": "95",
    "bezons": "95",
    "sarcelles": "95",
    "garges-les-gonesse": "95",
    "gonesse": "95",
    "franconville": "95",
    "ermont": "95",
    "herblay": "95",
    "taverny": "95",
    "osny": "95",
    "saint-ouen-l-aumone": "95",
}

NON_IDF_CITIES = {
    "lyon",
    "toulouse",
    "nantes",
    "bordeaux",
    "lille",
    "marseille",
    "nice",
    "sophia antipolis",
    "sophia-antipolis",
    "rennes",
    "strasbourg",
    "grenoble",
    "montpellier",
    "rouen",
    "angers",
    "tours",
    "clermont-ferrand",
    "nancy",
    "metz",
    "dijon",
    "reims",
    "brest",
    "caen",
    "orleans",
    "toulon",
    "aix-en-provence",
    "annecy",
    "chambery",
    "pau",
    "poitiers",
    "limoges",
    "amiens",
    "mulhouse",
    "besancon",
    "le havre",
    "saint-etienne",
    "bruxelles",
    "geneve",
    "luxembourg",
    "londres",
    "london",
}

DEPT_NAME_NORMALIZED: dict[str, str] = {
    "paris": "75",
    "seine-et-marne": "77",
    "seine et marne": "77",
    "yvelines": "78",
    "essonne": "91",
    "hauts-de-seine": "92",
    "hauts de seine": "92",
    "seine-saint-denis": "93",
    "seine saint denis": "93",
    "val-de-marne": "94",
    "val de marne": "94",
    "val-d'oise": "95",
    "val d'oise": "95",
    "val doise": "95",
}


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


@dataclass(frozen=True)
class GeoCheckResult:
    is_valid_idf: bool
    city: str
    department_code: str
    department_name: str
    reason: str


class IDFGeoFilter:
    """Validates that a job location is strictly inside Île-de-France (75, 77, 78, 91, 92, 93, 94, 95)."""

    POSTAL_CODE_RE = re.compile(r"\b(\d{5})\b")
    DEPT_PAREN_RE = re.compile(r"[\(\[\-\s,](\d{2}|2A|2B)[\)\]\s,$]")

    def check(self, location_text: str, description: str = "") -> GeoCheckResult:
        raw_loc = (location_text or "").strip()
        norm_loc = _normalize(raw_loc)

        if not norm_loc:
            return GeoCheckResult(
                is_valid_idf=False,
                city="Inconnue",
                department_code="",
                department_name="",
                reason="Localisation vide — impossible de confirmer l'Île-de-France.",
            )

        # Reject explicit 100% remote outside IDF
        if any(
            marker in norm_loc
            for marker in ("hors idf", "hors ile-de-france", "hors ile de france")
        ):
            return GeoCheckResult(
                is_valid_idf=False,
                city=raw_loc,
                department_code="",
                department_name="",
                reason="Offre explicitement hors Île-de-France.",
            )

        # 1. Check 5-digit French postal codes first (most reliable)
        postal_matches = self.POSTAL_CODE_RE.findall(norm_loc)
        if postal_matches:
            valid_postal = [pc for pc in postal_matches if pc[:2] in IDF_CODES]
            invalid_postal = [pc for pc in postal_matches if pc[:2] not in IDF_CODES]
            if valid_postal:
                dept = valid_postal[0][:2]
                city = self._extract_city_label(raw_loc, dept)
                return GeoCheckResult(
                    is_valid_idf=True,
                    city=city,
                    department_code=dept,
                    department_name=IDF_DEPARTMENTS[dept],
                    reason=f"Code postal Île-de-France validé ({valid_postal[0]} — {IDF_DEPARTMENTS[dept]}).",
                )
            return GeoCheckResult(
                is_valid_idf=False,
                city=raw_loc,
                department_code=invalid_postal[0][:2],
                department_name="Hors Île-de-France",
                reason=f"Code postal hors Île-de-France rejeté ({invalid_postal[0]}).",
            )

        # 2. Check explicit 2-digit department codes in location string e.g. "Courbevoie (92)" or "Lyon - 69"
        padded = f" {norm_loc} "
        dept_matches = self.DEPT_PAREN_RE.findall(padded)
        if dept_matches:
            for code in dept_matches:
                if code in IDF_CODES:
                    city = self._extract_city_label(raw_loc, code)
                    return GeoCheckResult(
                        is_valid_idf=True,
                        city=city,
                        department_code=code,
                        department_name=IDF_DEPARTMENTS[code],
                        reason=f"Département Île-de-France validé ({code} — {IDF_DEPARTMENTS[code]}).",
                    )
            # Found a non-IDF department code (e.g. 69, 31, 44, 59, 06, 33)
            return GeoCheckResult(
                is_valid_idf=False,
                city=raw_loc,
                department_code=dept_matches[0],
                department_name="Hors Île-de-France",
                reason=f"Département hors Île-de-France rejeté ({dept_matches[0]}).",
            )

        # 3. Check known non-IDF cities BEFORE generic region mentions
        for prov_city in NON_IDF_CITIES:
            if re.search(rf"\b{re.escape(prov_city)}\b", norm_loc):
                # Allow only if an IDF city is ALSO explicitly named (multi-site with IDF option)
                idf_match = self._match_idf_city(norm_loc)
                if not idf_match:
                    return GeoCheckResult(
                        is_valid_idf=False,
                        city=raw_loc,
                        department_code="",
                        department_name="Hors Île-de-France",
                        reason=f"Ville hors Île-de-France détectée ({prov_city.title()}).",
                    )

        # 4. Check IDF department names
        for dept_name, code in DEPT_NAME_NORMALIZED.items():
            if re.search(rf"\b{re.escape(dept_name)}\b", norm_loc):
                city = self._extract_city_label(raw_loc, code)
                return GeoCheckResult(
                    is_valid_idf=True,
                    city=city,
                    department_code=code,
                    department_name=IDF_DEPARTMENTS[code],
                    reason=f"Nom de département Île-de-France détecté ({IDF_DEPARTMENTS[code]} — {code}).",
                )

        # 5. Check known IDF cities
        matched_city_dept = self._match_idf_city(norm_loc)
        if matched_city_dept:
            city_key, code = matched_city_dept
            city = self._extract_city_label(raw_loc, code, fallback=city_key.title())
            return GeoCheckResult(
                is_valid_idf=True,
                city=city,
                department_code=code,
                department_name=IDF_DEPARTMENTS[code],
                reason=f"Ville d'Île-de-France identifiée ({city} — {code}).",
            )

        # 6. Generic "Île-de-France" / "IDF" mention without specific city (check description for dept)
        if any(tok in norm_loc for tok in ("ile-de-france", "ile de france", "idf")):
            desc_dept = self._find_idf_in_text(_normalize(description))
            code = desc_dept or "75"
            return GeoCheckResult(
                is_valid_idf=True,
                city="Île-de-France" if not desc_dept else IDF_DEPARTMENTS[code],
                department_code=code,
                department_name=IDF_DEPARTMENTS[code],
                reason="Région Île-de-France confirmée.",
            )

        # 7. Reject pure full-remote / France-wide without IDF anchor
        if any(tok in norm_loc for tok in ("full remote", "teletravail", "remote", "france")):
            return GeoCheckResult(
                is_valid_idf=False,
                city=raw_loc,
                department_code="",
                department_name="Hors Île-de-France",
                reason="Offre 100% remote ou nationale sans rattachement Île-de-France explicite.",
            )

        return GeoCheckResult(
            is_valid_idf=False,
            city=raw_loc,
            department_code="",
            department_name="Hors Île-de-France",
            reason=f"Localisation non reconnue en Île-de-France : '{raw_loc}'.",
        )

    def _match_idf_city(self, norm_loc: str) -> tuple[str, str] | None:
        # Sort longest city names first so "saint-ouen-l-aumone" matches before "saint-ouen"
        for city_key in sorted(IDF_CITY_TO_DEPT.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(city_key)}\b", norm_loc):
                return city_key, IDF_CITY_TO_DEPT[city_key]
        return None

    def _find_idf_in_text(self, norm_text: str) -> str | None:
        if not norm_text:
            return None
        for pc in self.POSTAL_CODE_RE.findall(norm_text):
            if pc[:2] in IDF_CODES:
                return pc[:2]
        matched = self._match_idf_city(norm_text)
        if matched:
            return matched[1]
        return None

    def _extract_city_label(self, raw_loc: str, dept_code: str, fallback: str | None = None) -> str:
        # Remove postal codes, parentheses, department codes and trailing country
        cleaned = re.sub(r"\(\s*\d{2,5}\s*\)", "", raw_loc)
        cleaned = re.sub(r"\b\d{5}\b", "", cleaned)
        cleaned = re.sub(r"\bfrance\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"[-–,|/]+", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
        if cleaned and len(cleaned) <= 50:
            return cleaned
        return fallback or IDF_DEPARTMENTS.get(dept_code, "Paris")

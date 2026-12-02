"""
Agent_Tailor: Human-authentic 2-column A4 PDF resume generator (ReportLab) & natural
application message composer anchored on `data/my_cv.pdf` + `data/esme_school_info.json`.

STRICT QUALITY & INTEGRITY RULES:
- 2-column modern A4 layout (30% light slate-blue left sidebar `#F4F6F9`, 70% crisp white main column,
  navy `#1B365D` + charcoal `#2D3748` palette, 14 mm balanced margins, 1.35 line height, 1 page A4).
- ZERO GitHub links anywhere in the PDF or email signature.
- ZERO internal ATS metadata (`Score ATS`, `Mots-clés ATS`, `Cible :`, `fact_check`, `Candidature Spontanée`)
  printed in the PDF.
- Strict anti-hallucination control (`fact_check_cv`) before PDF rendering.
- Human-sounding, concise (120–170 words) application messages with zero AI clichés.
"""

from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    FrameBreak,
    HRFlowable,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
)
from sqlalchemy.orm import Session

from app.config import (
    Settings,
    ensure_output_dir,
    get_settings,
    load_esme_school_info,
    load_master_profile,
)
from app.database import Application, ApplicationStatus, ApplicationType, log_agent_event
from app.llm import LocalLLMClient
from app.services.cv_parser import (
    KNOWN_TECHNOLOGIES,
    ParsedCV,
    fact_check_cv,
    load_source_cv,
    normalize_text,
    parse_cv_text,
)

# Forbidden robotic / AI-cliché phrases that MUST NEVER appear in generated messages
BANNED_AI_CLICHES: tuple[str, ...] = (
    "vif enthousiasme",
    "fort d'une solide expérience",
    "fort de mon expérience",
    "fort de mes expériences",
    "convaincu que mes compétences",
    "sauront répondre à vos enjeux",
    "n'hésitez pas à revenir vers moi",
    "tout complément d'information",
    "synergie",
    "passionné par les défis",
    "c'est avec un",
    "je me permets de",
    "client final de référence",
    "dynamique et motivé",
)

DOMAIN_HEADLINES: dict[str, str] = {
    "Cybersécurité": "CYBERSÉCURITÉ, SYSTÈMES & RÉSEAUX",
    "Cloud & Infrastructure Réseau": "CLOUD, CYBERSÉCURITÉ & INFRASTRUCTURE",
    "Data Engineering": "INFORMATIQUE / DATA ENGINEERING",
    "Systèmes Embarqués": "SYSTÈMES EMBARQUÉS & INFORMATIQUE",
    "Énergie / Smart Grids": "SYSTÈMES NUMÉRIQUES, RÉSEAUX & ÉNERGIE",
}

DOMAIN_PROFILE_BLURBS: dict[str, str] = {
    "Cybersécurité": (
        "Admis en cycle ingénieur à l'ESME (rentrée sept. 2027), je recherche une alternance de 3 ans "
        "pour contribuer à la sécurisation des systèmes, des accès et des infrastructures réseau."
    ),
    "Cloud & Infrastructure Réseau": (
        "Admis en cycle ingénieur à l'ESME (rentrée sept. 2027), je recherche une alternance de 3 ans "
        "pour accompagner l'exploitation, la sécurisation et l'automatisation des infrastructures IT et Cloud."
    ),
    "Data Engineering": (
        "Admis en cycle ingénieur à l'ESME (rentrée sept. 2027), je recherche une alternance de 3 ans "
        "autour de l'ingénierie des données, des bases SQL et de l'automatisation de traitements en Python."
    ),
    "Systèmes Embarqués": (
        "Admis en cycle ingénieur à l'ESME (rentrée sept. 2027), je recherche une alternance de 3 ans "
        "en systèmes numériques, environnements Linux et fiabilisation d'équipements techniques."
    ),
    "Énergie / Smart Grids": (
        "Admis en cycle ingénieur à l'ESME (rentrée sept. 2027), je recherche une alternance de 3 ans "
        "pour accompagner la transformation numérique et la sécurisation des SI et infrastructures critiques."
    ),
}


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text or "offre").strip("_")
    return slug[:36] or "offre"


def clean_typography(text: str) -> str:
    """Fix common OCR / formatting glitches and strip any GitHub URLs from PDF text."""
    if not text:
        return ""
    s = str(text)
    # Remove any github.com links or references cleanly
    s = re.sub(r"(?:https?://)?(?:www\.)?github\.com/[^\s|,;)]+", "", s, flags=re.IGNORECASE)
    # Fix common OCR typos (e.g. "I'ESME" -> "l'ESME", standalone "Sl" -> "SI")
    s = re.sub(r"\bI['’]ESME\b", "l'ESME", s)
    s = re.sub(r"\bSl\b", "SI", s)
    # Clean stray separators left after URL stripping
    s = re.sub(r"\s*[—–\-|]\s*(?=$)", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip(" •-*▪\t")


def _strip_banned_cliches(text: str) -> str:
    """Ensure generated text never contains robotic AI clichés or excessive em-dashes."""
    cleaned = (text or "").replace("—", "-").replace("–", "-")
    cleaned = re.sub(r"(?:https?://)?(?:www\.)?github\.com/[^\s|,;)]+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _profile_dict_to_parsed_cv(profile: dict[str, Any]) -> ParsedCV:
    chunks: list[str] = []
    ident = profile.get("identity", {})
    chunks.append(ident.get("full_name", "Candidat"))
    chunks.append(profile.get("summary", ""))
    for cat, items in (profile.get("skills") or {}).items():
        chunks.append(f"{cat}: {', '.join(items)}")
    for exp in profile.get("experiences", []):
        chunks.append(f"{exp.get('role', '')} — {exp.get('company', '')} {exp.get('period', '')}")
        chunks.extend(exp.get("highlights", []))
    for proj in profile.get("projects", []):
        chunks.append(proj.get("name", ""))
        chunks.extend(proj.get("highlights", []))
    for edu in profile.get("education", []):
        chunks.append(
            f"{edu.get('school', '')} {edu.get('degree', '')} {edu.get('period', '')} {edu.get('details', '')}"
        )
    chunks.extend(profile.get("languages", []))
    raw = "\n".join(c for c in chunks if c)

    parsed = parse_cv_text(raw, source_path=str(profile.get("_source_file", "master_profile.json")))
    parsed.identity = copy.deepcopy(ident)
    parsed.summary = profile.get("summary", parsed.summary)
    parsed.skills = copy.deepcopy(profile.get("skills", parsed.skills))
    parsed.experiences = copy.deepcopy(profile.get("experiences", parsed.experiences))
    parsed.projects = copy.deepcopy(profile.get("projects", parsed.projects))
    parsed.education = copy.deepcopy(profile.get("education", parsed.education))
    parsed.languages = list(profile.get("languages", parsed.languages))
    for exp in parsed.experiences:
        if exp.get("company"):
            parsed.verified_companies.add(exp["company"])
    for edu in parsed.education:
        if edu.get("school"):
            parsed.verified_schools.add(edu["school"])
        if edu.get("degree"):
            parsed.verified_diplomas.add(edu["degree"])
    return parsed


def _extract_offer_techs(text: str) -> list[str]:
    norm = normalize_text(text)
    found: list[str] = []
    for tech in KNOWN_TECHNOLOGIES:
        nt = normalize_text(tech)
        if nt and re.search(rf"(?<![a-z0-9]){re.escape(nt)}(?![a-z0-9])", norm):
            found.append(tech)
    return found


def _compute_ats_alignment(offer_text: str, source_cv: ParsedCV) -> tuple[list[str], int]:
    offer_techs = _extract_offer_techs(offer_text)
    verified_norm = {normalize_text(t): t for t in source_cv.verified_technologies}

    matched: list[str] = []
    for tech in offer_techs:
        nt = normalize_text(tech)
        if nt in verified_norm and verified_norm[nt] not in matched:
            matched.append(verified_norm[nt])

    if offer_techs:
        ratio = len(matched) / len(offer_techs)
        ats_score = min(98, max(52, round(52 + ratio * 46)))
    else:
        ats_score = 74

    display_keywords = list(matched)
    for vt in sorted(source_cv.verified_technologies):
        if vt not in display_keywords and len(display_keywords) < 8:
            display_keywords.append(vt)

    return display_keywords[:8], ats_score


def _extract_languages_and_interests(raw_lines: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Split combined 'Langues :' and 'Centres d'intérêt :' lines from CV into clean structured items."""
    languages: list[tuple[str, str]] = []
    interests: list[str] = []

    for line in raw_lines:
        txt = clean_typography(line)
        low = normalize_text(txt)
        if not txt:
            continue
        if low.startswith("centres d'interet") or low.startswith("centre d'interet") or low.startswith("interets"):
            body = re.sub(r"^centres?\s+d['’]int[ée]r[êe]ts?\s*[:\-]\s*", "", txt, flags=re.IGNORECASE)
            for item in re.split(r"[,;•]", body):
                clean_it = item.strip().rstrip(".")
                if clean_it:
                    interests.append(clean_it)
        elif low.startswith("langues"):
            body = re.sub(r"^langues?\s*[:\-]\s*", "", txt, flags=re.IGNORECASE)
            # Split commas outside parentheses
            parts = re.split(r",\s*(?![^()]*\))", body)
            for part in parts:
                p = part.strip().rstrip(".")
                if not p:
                    continue
                m = re.match(r"^([A-Za-zÀ-ÿ]+)\s*\((.+)\)$", p)
                if m:
                    lvl = re.sub(r"\s*[—–\-]\s*.*$", "", m.group(2)).strip()
                    languages.append((m.group(1).strip(), lvl))
                elif ":" in p:
                    k, v = p.split(":", 1)
                    languages.append((k.strip(), v.strip()))
                else:
                    languages.append((p, ""))
        else:
            if ":" in txt:
                k, v = txt.split(":", 1)
                if any(l in normalize_text(k) for l in ("francais", "anglais", "portugais", "espagnol", "allemand")):
                    languages.append((k.strip(), v.strip().rstrip(".")))
                else:
                    interests.append(txt.rstrip("."))
            else:
                interests.append(txt.rstrip("."))

    if not languages:
        languages = [("Français", "Courant"), ("Anglais", "Professionnel courant")]
    if not interests:
        interests = ["Cuisine / Pâtisserie", "Séries de fantaisie", "Natation"]
    return languages, interests


def _regroup_verified_skills(source_cv: ParsedCV, domain: str) -> list[tuple[str, list[str]]]:
    """
    Organize ONLY the candidate's verified skills from `source_cv` into 4 clean, compact categories:
    Systèmes & Cloud, Développement, Data & Bases de données, Outils & Méthodes.
    """
    verified = source_cv.verified_technologies
    buckets: dict[str, list[str]] = {
        "Systèmes & Cloud": [],
        "Développement": [],
        "Data & Bases de données": [],
        "Outils & Méthodes": [],
    }

    sys_order = [
        "Linux", "Windows 10/11", "Docker", "Active Directory", "TCP/IP", "DNS", "DHCP",
        "VPN", "Wi-Fi", "VLAN", "BitLocker", "MECM", "SCCM", "SAP CUA", "LockoutStatus",
        "Kubernetes", "Terraform", "Ansible", "AWS", "Azure", "GCP", "SIEM", "Wazuh",
    ]
    dev_order = [
        "Python", "FastAPI", "Java", "Spring Boot", "PowerShell 7", "PowerShell",
        "Bash", "JavaScript", "TypeScript", "Next.js", "React", "C++", "Node.js", "Flask", "Django",
    ]
    data_order = [
        "PostgreSQL", "MariaDB", "SQL", "MySQL", "MongoDB", "SQLite", "Redis",
        "ChromaDB", "Ollama", "RAG", "Spark", "Airflow", "Kafka",
    ]
    tools_order = [
        "ServiceNow", "ITIL", "Git", "GitLab CI", "GitHub Actions", "Microsoft 365",
        "SharePoint", "Méthodes Agiles", "RGPD", "POS", "TPE",
    ]

    v_norm = {normalize_text(t): t for t in verified}
    used: set[str] = set()

    def _fill(cat: str, candidates: list[str]) -> None:
        for cand in candidates:
            nc = normalize_text(cand)
            if nc in v_norm and nc not in used:
                # Avoid duplicate "PowerShell" if "PowerShell 7" already included
                if nc == "powershell" and "powershell 7" in used:
                    continue
                buckets[cat].append(v_norm[nc])
                used.add(nc)

    _fill("Systèmes & Cloud", sys_order)
    _fill("Développement", dev_order)
    _fill("Data & Bases de données", data_order)
    _fill("Outils & Méthodes", tools_order)

    # Order categories by relevance to target domain
    if domain == "Data Engineering":
        order = ["Data & Bases de données", "Développement", "Systèmes & Cloud", "Outils & Méthodes"]
    elif domain == "Systèmes Embarqués":
        order = ["Développement", "Systèmes & Cloud", "Data & Bases de données", "Outils & Méthodes"]
    else:
        order = ["Systèmes & Cloud", "Développement", "Data & Bases de données", "Outils & Méthodes"]

    result = [(cat, buckets[cat]) for cat in order if buckets[cat]]
    if not result:
        # Fallback to original CV skill categories if parsed differently
        for cat, items in source_cv.skills.items():
            clean_items = [clean_typography(i) for i in items if clean_typography(i)]
            if clean_items:
                result.append((clean_typography(cat), clean_items))
    return result


def _clean_linkedin_display(url: str) -> tuple[str, str]:
    """Return (href, clean_display_text) for LinkedIn without redundant https://www."""
    raw = (url or "").strip()
    if not raw:
        return "", ""
    href = raw if raw.startswith("http") else f"https://{raw}"
    display = re.sub(r"^https?://(?:www\.)?", "", href, flags=re.IGNORECASE).rstrip("/")
    return href, display


def _sector_hook(company: str, sector: str, domain: str, city: str) -> str:
    """Return a concise, natural, company-specific 1-sentence reason for reaching out."""
    s = normalize_text(sector)
    c = normalize_text(company)
    if any(k in c for k in ("edf", "rte", "enedis", "engie", "totalenergies", "schneider")):
        return (
            f"Je suis de près les projets numériques et la modernisation des infrastructures "
            f"menés par {company} en Île-de-France."
        )
    if any(k in s for k in ("defense", "aero", "aeronautique")):
        return (
            f"La rigueur des environnements techniques et des systèmes critiques conçus chez {company} "
            f"correspond exactement au type d'équipe que je souhaite rejoindre."
        )
    if any(k in s for k in ("banque", "finance", "assurance")):
        return (
            f"Les enjeux de fiabilité, de sécurité et d'architecture SI portés par les équipes IT "
            f"de {company} m'intéressent particulièrement."
        )
    if any(k in s for k in ("transport", "mobilite")):
        return (
            f"Travailler sur des infrastructures informatiques et réseaux critiques qui tournent "
            f"au quotidien en Île-de-France chez {company} a beaucoup de sens pour moi."
        )
    if any(k in s for k in ("esn", "conseil", "services numeriques")):
        return (
            f"Je m'intéresse aux équipes {domain} de {company} en Île-de-France pour la variété "
            f"des architectures techniques et des projets d'ingénierie."
        )
    if any(k in s for k in ("telecom", "cloud", "tech produit", "ia")):
        return (
            f"Je suis l'activité technique de {company} à {city or 'Paris'} et j'aimerais contribuer "
            f"sur le terrain à vos sujets {domain}."
        )
    return (
        f"Je m'intéresse aux équipes informatiques de {company} en Île-de-France "
        f"et aux projets que vous menez en {domain}."
    )


def _format_concrete_background(source_cv: ParsedCV) -> str:
    """Build a crisp, factual 2-sentence candidate background from verified CV entities (zero invented facts)."""
    techs = source_cv.verified_technologies
    picked: list[str] = []
    for preferred in ("Python", "PowerShell 7", "Linux", "Docker", "Active Directory", "ServiceNow", "Java", "PostgreSQL"):
        if preferred in techs and len(picked) < 5:
            picked.append(preferred)
    tech_str = ", ".join(picked) if picked else "Linux, Python, réseaux et bases de données"

    has_support = any("support" in normalize_text(e.get("role", "")) for e in source_cv.experiences)
    has_dev = any(
        any(k in normalize_text(e.get("role", "") + " " + " ".join(e.get("highlights", []))) for k in ("developp", "java", "python", "sharepoint"))
        for e in source_cv.experiences
    )
    if has_support and has_dev:
        return (
            f"Diplômé d'un BUT Informatique (Université Sorbonne Paris Nord), je combine une expérience "
            f"terrain en support IT et exploitation avec des stages en développement applicatif et automatisation "
            f"({tech_str})."
        )
    return (
        f"Diplômé d'un BUT Informatique (Université Sorbonne Paris Nord), j'ai travaillé en environnement "
        f"technique sur {tech_str}."
    )


def compose_human_application_message(
    source_cv: ParsedCV,
    company: str,
    sector: str,
    domain: str,
    city: str,
    esme_info: dict[str, Any],
    is_spontaneous: bool = True,
    offer_title: str = "",
    contact_name: str = "",
    contact_role: str = "",
) -> tuple[str, str]:
    """
    Generate a concise (120–170 words), natural, varied human email/message grounded in
    `data/esme_school_info.json` and `source_cv`, with zero AI clichés and zero GitHub links.
    Personalizes greeting & technical angle when a real HR/Campus Manager or IT Manager contact is known.
    Returns (subject, body).
    """
    ident = source_cv.identity
    full_name = clean_typography(ident.get("full_name", "")) or "Candidat"
    phone = clean_typography(ident.get("phone", ""))
    _, linkedin_disp = _clean_linkedin_display(ident.get("linkedin", ""))

    # Personalize greeting with contact first name when nominative
    clean_contact = clean_typography(contact_name)
    first_contact_token = clean_contact.split()[0] if clean_contact else ""
    is_generic_label = normalize_text(clean_contact).startswith(("equipe", "contact", "recrutement", "boite"))
    greeting = (
        f"Bonjour {first_contact_token},"
        if first_contact_token and not is_generic_label and len(first_contact_token) >= 2
        else "Bonjour,"
    )
    is_it_manager = any(
        k in normalize_text(contact_role)
        for k in ("rssi", "dsi", "cloud", "engineering", "infra", "data", "cto", "cyber", "technique", "lead")
    )

    short_domain = {
        "Cloud & Infrastructure Réseau": "Cloud / Infrastructure",
        "Cybersécurité": "Cybersécurité",
        "Data Engineering": "Data Engineering",
        "Systèmes Embarqués": "Systèmes Embarqués",
        "Énergie / Smart Grids": "SI / Infrastructures",
    }.get(domain, domain)

    school_short = esme_info.get("short_name", "ESME")
    hook = (
        f"En tant que {clean_typography(contact_role)} chez {company}, vous pilotez des sujets {short_domain} "
        f"en Île-de-France sur lesquels j'aimerais m'investir concrètement."
        if is_it_manager and contact_role
        else _sector_hook(company, sector, short_domain, city)
    )
    bg = _format_concrete_background(source_cv)

    # Deterministic variation across companies so messages don't look copy-pasted
    variant = int(hashlib.md5(normalize_text(company).encode()).hexdigest(), 16) % 4

    if is_spontaneous:
        subject = f"Alternance Ingénieur 3 ans ({school_short}) - {short_domain} - Rentrée sept. 2027"
    else:
        clean_title = clean_typography(offer_title)[:65]
        subject = f"Candidature alternance 3 ans ({school_short}) - {clean_title}"

    if variant == 0:
        opening = (
            f"{greeting}\n\n{hook} "
            f"J'intègre le cycle ingénieur en apprentissage de l'{school_short} à la rentrée de septembre 2027 "
            f"pour 3 ans et je vous écris pour savoir si vos équipes prévoient d'accueillir un alternant en {short_domain}."
            if is_spontaneous
            else f"{greeting}\n\nVotre offre « {clean_typography(offer_title)} » a retenu mon attention. {hook}"
        )
        rhythm = (
            f"Le cursus de l'{school_short} (diplôme d'ingénieur CTI, financé par l'OPCO) prévoit une présence "
            f"en entreprise croissante sur 3 ans, de l'opérationnel technique en première année jusqu'à la gestion "
            f"de projet en dernière année, ce qui permet de s'inscrire durablement dans l'équipe."
        )
        closing = "Seriez-vous disponible pour un court échange téléphonique ou en visio dans les prochains jours ?"
    elif variant == 1:
        opening = (
            f"{greeting}\n\nÀ la rentrée de septembre 2027, je commence mon cycle ingénieur en apprentissage à l'{school_short} "
            f"(spécialisation SI, Cloud, Data, Cybersécurité et Réseau) sur un contrat de 3 ans. {hook}"
            if is_spontaneous
            else f"{greeting}\n\nJe vous écris au sujet du poste « {clean_typography(offer_title)} » chez {company}. {hook}"
        )
        rhythm = (
            f"L'organisation de l'{school_short} sur 36 mois permet de monter en charge progressivement "
            f"(jusqu'à 35 à 38 semaines en entreprise par an en 2e et 3e année) tout en bénéficiant d'une prise en charge OPCO."
        )
        closing = "Je serais ravi d'en discuter brièvement par téléphone ou en visio si un besoin se profile pour 2027."
    elif variant == 2:
        opening = (
            f"{greeting}\n\nJe prépare ma rentrée de septembre 2027 en cycle ingénieur à l'{school_short} "
            f"(contrat d'apprentissage de 3 ans) et je recherche une équipe {short_domain} en Île-de-France. {hook}"
            if is_spontaneous
            else f"{greeting}\n\nJe vous transmets ma candidature pour le poste « {clean_typography(offer_title)} ». {hook}"
        )
        rhythm = (
            f"Ce rythme sur 3 ans à l'{school_short} (formation ingénieur habilitée CTI) est pensé pour accompagner "
            f"une vraie progression technique au fil des semestres, jusqu'au pilotage de projet en fin de cursus."
        )
        closing = "Si mon parcours correspond à vos futurs besoins, je suis disponible pour un premier échange de 15 minutes."
    else:
        opening = (
            f"{greeting}\n\n{hook} "
            f"Je rejoins l'{school_short} en septembre 2027 pour un cycle ingénieur par apprentissage de 3 ans "
            f"et je vous partage mon CV en vue d'une alternance en {short_domain}."
            if is_spontaneous
            else f"{greeting}\n\nJe souhaite candidater à l'offre « {clean_typography(offer_title)} » chez {company}. {hook}"
        )
        rhythm = (
            f"Le format apprentissage de l'{school_short} (3 ans, pris en charge via l'OPCO) donne le temps de prendre "
            f"en main vos outils puis de gagner en autonomie sur des projets complets jusqu'en 2030."
        )
        closing = "Je reste à votre disposition pour un rapide appel ou une visio selon vos disponibilités."

    sig_parts = [p for p in [phone, linkedin_disp] if p]
    sig_line = " | ".join(sig_parts)
    signature = f"Merci pour votre lecture,\n{full_name}" + (f"\n{sig_line}" if sig_line else "")

    body = _strip_banned_cliches(f"{opening}\n\n{bg}\n\n{rhythm}\n\n{closing}\n\n{signature}")
    return _strip_banned_cliches(subject), body


class AgentTailor:
    """
    Generates a crisp 2-column A4 PDF resume (zero ATS debug text, zero GitHub links,
    strictly fact-checked against `data/my_cv.pdf`) and a human-sounding application message.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)

    def get_source_cv(self) -> ParsedCV:
        parsed = load_source_cv(self.settings)
        if parsed is not None:
            return parsed
        profile = load_master_profile(self.settings)
        return _profile_dict_to_parsed_cv(profile)

    def answer_screening_question(self, question: str, source_cv: ParsedCV | None = None) -> str:
        src = source_cv or self.get_source_cv()
        esme = load_esme_school_info(self.settings)
        q = normalize_text(question)
        if any(k in q for k in ("ecole", "school", "universit", "etablissement", "formation")):
            return esme.get("school_name", self.settings.academic_school_full)
        if any(k in q for k in ("duree", "duration", "combien de temps", "mois", "ans")):
            return "36 mois (3 ans - contrat d'apprentissage ingénieur ESME)"
        if any(k in q for k in ("debut", "disponibilit", "start date", "availability", "quand")):
            return "Septembre 2027 (rentrée cycle ingénieur ESME)"
        if any(k in q for k in ("localisation", "ville", "region", "location", "mobilite")):
            return "Île-de-France (75, 77, 78, 91, 92, 93, 94, 95)"
        if any(k in q for k in ("autorisation", "visa", "work authorization", "permis de travail")):
            return "Oui - autorisé à travailler en France (contrat d'apprentissage 3 ans)"
        if any(k in q for k in ("anglais", "english", "langue")):
            return "Anglais professionnel courant (écrit et oral), Français courant"
        if "linkedin" in q:
            return src.identity.get("linkedin", "")
        return (
            "Étudiant en cycle ingénieur à l'ESME (alternance 3 ans, rentrée septembre 2027), "
            "diplômé BUT Informatique (Bac+3)."
        )

    def tailor_application(
        self,
        db: Session,
        application: Application,
        source_cv: ParsedCV | None = None,
    ) -> dict[str, Any]:
        src = source_cv or self.get_source_cv()
        esme_info = load_esme_school_info(self.settings)
        offer_corpus = f"{application.title} {application.domain} {application.description}"
        verified_keywords, ats_score = _compute_ats_alignment(offer_corpus, src)

        reordered_skills = self._prioritize_skills(src.skills, verified_keywords, application.domain)
        clean_experiences = self._clean_experiences(src.experiences)
        tailored_summary = self._build_sidebar_profile(src, application.domain)

        candidate_cv_payload: dict[str, Any] = {
            "identity": copy.deepcopy(src.identity),
            "summary": tailored_summary,
            "skills": reordered_skills,
            "experiences": clean_experiences,
            "projects": copy.deepcopy(src.projects),
            "education": copy.deepcopy(src.education),
            "languages": list(src.languages),
            "certifications": sorted(src.verified_certifications),
        }

        # Mandatory anti-hallucination fact check BEFORE PDF rendering
        fc = fact_check_cv(candidate_cv_payload, src)
        if not fc.passed:
            log_agent_event(
                db,
                "Agent_Tailor",
                f"[ANTI-HALLUCINATION] {len(fc.violations)} dérive(s) corrigée(s) pour {application.company} : {'; '.join(fc.violations[:3])}",
                level="WARN",
            )
            final_cv = fc.sanitized_cv
            fact_ok = fact_check_cv(final_cv, src).passed
        else:
            final_cv = candidate_cv_payload
            fact_ok = True

        _, cover_letter = self._build_human_cover_letter(src, application, esme_info)

        out_dir = ensure_output_dir(self.settings)
        prefix = "CV_Spontane" if application.application_type == ApplicationType.SPONTANEE.value else "CV"
        filename = f"{prefix}_{_slugify(application.company)}_{application.id}.pdf"
        pdf_path = out_dir / filename

        self._render_pdf_cv(
            pdf_path=pdf_path,
            cv_data=final_cv,
            source_cv=src,
            application=application,
            esme_info=esme_info,
        )

        application.cv_pdf_path = str(pdf_path)
        application.cover_letter = cover_letter
        application.ats_match_score = ats_score
        application.fact_check_passed = fact_ok
        if application.status == ApplicationStatus.DISCOVERED.value:
            application.status = ApplicationStatus.TAILORED.value
        db.commit()
        db.refresh(application)

        log_agent_event(
            db,
            "Agent_Tailor",
            f"CV 2 colonnes A4 ({filename} | score interne ATS {ats_score}% | fact_check={'OK' if fact_ok else 'CORRIGÉ'}) généré pour {application.company}.",
            level="SUCCESS",
            details={
                "pdf_path": str(pdf_path),
                "ats_score": ats_score,
                "verified_keywords": verified_keywords,
                "fact_check_passed": fact_ok,
            },
        )
        return {
            "application_id": application.id,
            "cv_pdf_path": str(pdf_path),
            "cover_letter": cover_letter,
            "ats_score": ats_score,
            "verified_keywords": verified_keywords,
            "fact_check_passed": fact_ok,
        }

    def _prioritize_skills(
        self,
        skills: dict[str, list[str]],
        keywords: list[str],
        domain: str,
    ) -> dict[str, list[str]]:
        ordered: dict[str, list[str]] = {}
        for cat, items in skills.items():
            clean_items = [clean_typography(it) for it in items if clean_typography(it)]
            if not clean_items:
                continue
            sorted_items = sorted(
                clean_items,
                key=lambda it: 0 if any(normalize_text(kw) in normalize_text(it) for kw in keywords) else 1,
            )
            ordered[clean_typography(cat)] = sorted_items
        return ordered

    def _clean_experiences(self, experiences: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Preserve reverse-chronological order from source CV and clean typography & bullets."""
        cleaned: list[dict[str, Any]] = []
        for exp in experiences:
            role = clean_typography(exp.get("role", ""))
            company = clean_typography(exp.get("company", ""))
            period = clean_typography(exp.get("period", ""))
            bullets = [
                clean_typography(h)
                for h in exp.get("highlights", [])
                if clean_typography(h) and len(clean_typography(h)) >= 8
            ]
            if not role and not company:
                continue
            cleaned.append(
                {
                    "role": role,
                    "company": company,
                    "period": period,
                    "highlights": bullets,
                }
            )
        return cleaned

    def _build_sidebar_profile(self, src: ParsedCV, domain: str) -> str:
        """Return a natural 3-4 line left-sidebar profile tailored to the target domain."""
        return DOMAIN_PROFILE_BLURBS.get(domain, DOMAIN_PROFILE_BLURBS["Cloud & Infrastructure Réseau"])

    def _build_human_cover_letter(
        self,
        src: ParsedCV,
        application: Application,
        esme_info: dict[str, Any],
    ) -> tuple[str, str]:
        is_spontaneous = application.application_type == ApplicationType.SPONTANEE.value
        subject, fallback_body = compose_human_application_message(
            source_cv=src,
            company=application.company,
            sector=application.sector,
            domain=application.domain,
            city=application.city,
            esme_info=esme_info,
            is_spontaneous=is_spontaneous,
            offer_title=application.title,
        )

        if self.llm.is_available():
            prompt = (
                f"Écris un email court (120 à 160 mots maximum), naturel et direct d'un étudiant ingénieur ESME "
                f"à un recruteur chez {application.company} (secteur {application.sector}, {application.city}) "
                f"pour une alternance de 3 ans dès septembre 2027 en {application.domain}.\n"
                "INTERDICTIONS STRICTES : pas de liste à puces, pas de lien GitHub, pas de tiret cadratin (—), "
                "et AUCUNE formule cliché ('vif enthousiasme', 'fort d'une solide expérience', 'convaincu que', 'synergie', 'n'hésitez pas à revenir vers moi').\n"
                f"Info école : {esme_info.get('recruiter_value_proposition', '')}\n"
                f"Parcours réel (ne rien inventer) : {src.raw_text[:1000]}"
            )
            ai_text = self.llm.generate_text(
                prompt=prompt,
                system="Tu écris comme un vrai étudiant ingénieur français : simple, concret, poli, zéro langue de bois IA.",
                temperature=0.3,
            )
            if ai_text:
                candidate = _strip_banned_cliches(ai_text)
                norm_cand = normalize_text(candidate)
                words = len(candidate.split())
                has_cliche = any(normalize_text(c) in norm_cand for c in BANNED_AI_CLICHES)
                if 80 <= words <= 190 and not has_cliche and "github" not in norm_cand:
                    return subject, candidate

        return subject, fallback_body

    def _render_pdf_cv(
        self,
        pdf_path: Path,
        cv_data: dict[str, Any],
        source_cv: ParsedCV,
        application: Application,
        esme_info: dict[str, Any],
    ) -> None:
        """
        Render a crisp, human-authentic 2-column A4 PDF resume (30% tinted left sidebar,
        70% white main column, 14 mm margins, 1.35 leading, zero GitHub, zero ATS debug text).
        """
        page_w, page_h = A4  # 210mm x 297mm
        sidebar_w = 64 * mm
        margin_v = 14 * mm
        margin_r = 14 * mm

        navy = colors.HexColor("#1B365D")
        charcoal = colors.HexColor("#2D3748")
        muted = colors.HexColor("#5A6778")
        sidebar_bg = colors.HexColor("#F4F6F9")
        divider = colors.HexColor("#CBD5E1")
        link_blue = colors.HexColor("#1E4E8C")

        identity = cv_data.get("identity", {})
        full_name = clean_typography(identity.get("full_name", "Candidat"))
        age = identity.get("age")
        name_display = f"{full_name} ({age} ans)" if age else full_name

        def _draw_background(canvas_obj: Any, _doc: Any) -> None:
            canvas_obj.saveState()
            # Full-height soft slate-blue left column (~30% width)
            canvas_obj.setFillColor(sidebar_bg)
            canvas_obj.rect(0, 0, sidebar_w, page_h, stroke=0, fill=1)
            # Subtle vertical hairline divider
            canvas_obj.setStrokeColor(colors.HexColor("#DCE4EE"))
            canvas_obj.setLineWidth(0.6)
            canvas_obj.line(sidebar_w, 0, sidebar_w, page_h)
            # Clean navy top accent strip
            canvas_obj.setFillColor(navy)
            canvas_obj.rect(0, page_h - 3.2 * mm, page_w, 3.2 * mm, stroke=0, fill=1)
            canvas_obj.restoreState()

        doc = BaseDocTemplate(
            str(pdf_path),
            pagesize=A4,
            leftMargin=0,
            rightMargin=0,
            topMargin=0,
            bottomMargin=0,
            title=f"CV - {full_name} - Alternant Ingenieur {application.domain}",
        )

        # Left column (~30% width with 16pt / ~6mm padding) & Right column (~70% width)
        left_frame = Frame(
            x1=7.5 * mm,
            y1=margin_v,
            width=sidebar_w - 15 * mm,  # 49 mm clean content width
            height=page_h - 2 * margin_v - 3 * mm,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
            id="left_col",
        )
        right_frame = Frame(
            x1=sidebar_w + 8 * mm,
            y1=margin_v,
            width=page_w - sidebar_w - 8 * mm - margin_r,  # 124 mm clean content width
            height=page_h - 2 * margin_v - 3 * mm,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
            id="right_col",
        )
        doc.addPageTemplates(
            [PageTemplate(id="two_col", frames=[left_frame, right_frame], onPage=_draw_background)]
        )

        # Typography styles (1.35x line-height, clean hierarchy, left-aligned for crisp readability)
        side_h = ParagraphStyle(
            "SideH",
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13.5,
            textColor=navy,
            spaceBefore=12,
            spaceAfter=4,
            alignment=TA_LEFT,
        )
        side_h_first = ParagraphStyle("SideHFirst", parent=side_h, spaceBefore=2)
        side_body = ParagraphStyle(
            "SideBody",
            fontName="Helvetica",
            fontSize=8.3,
            leading=11.4,
            textColor=charcoal,
            spaceAfter=3,
            alignment=TA_LEFT,
        )
        side_item = ParagraphStyle(
            "SideItem",
            parent=side_body,
            leftIndent=8,
            bulletIndent=1,
            spaceAfter=2.5,
        )

        name_style = ParagraphStyle(
            "MainName",
            fontName="Helvetica-Bold",
            fontSize=18,
            leading=22,
            textColor=navy,
            spaceAfter=2,
            alignment=TA_LEFT,
        )
        role_headline = ParagraphStyle(
            "RoleHeadline",
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=14,
            textColor=charcoal,
            spaceAfter=2,
            alignment=TA_LEFT,
        )
        sub_target = ParagraphStyle(
            "SubTarget",
            fontName="Helvetica-Bold",
            fontSize=8.8,
            leading=12,
            textColor=link_blue,
            spaceAfter=6,
            alignment=TA_LEFT,
        )
        main_h = ParagraphStyle(
            "MainH",
            fontName="Helvetica-Bold",
            fontSize=10.2,
            leading=13.5,
            textColor=navy,
            spaceBefore=9,
            spaceAfter=3,
            alignment=TA_LEFT,
        )
        entry_date = ParagraphStyle(
            "EntryDate",
            fontName="Helvetica-Bold",
            fontSize=8.2,
            leading=11,
            textColor=link_blue,
            spaceBefore=4,
            spaceAfter=1,
            alignment=TA_LEFT,
        )
        entry_title = ParagraphStyle(
            "EntryTitle",
            fontName="Helvetica-Bold",
            fontSize=8.8,
            leading=12,
            textColor=charcoal,
            spaceAfter=1,
            alignment=TA_LEFT,
        )
        entry_sub = ParagraphStyle(
            "EntrySub",
            fontName="Helvetica",
            fontSize=8.2,
            leading=11.2,
            textColor=muted,
            spaceAfter=2,
            alignment=TA_LEFT,
        )
        main_body = ParagraphStyle(
            "MainBody",
            fontName="Helvetica",
            fontSize=8.4,
            leading=11.5,
            textColor=charcoal,
            spaceAfter=2.5,
            alignment=TA_LEFT,
        )
        bullet_style = ParagraphStyle(
            "MainBullet",
            parent=main_body,
            leftIndent=10,
            bulletIndent=2,
            spaceAfter=2,
        )

        # ================= LEFT SIDEBAR =================
        left_story: list[Any] = []

        # 1. Profil
        left_story.append(Paragraph("PROFIL", side_h_first))
        left_story.append(HRFlowable(width="100%", thickness=0.7, color=divider, spaceAfter=5))
        left_story.append(Paragraph(escape(clean_typography(cv_data.get("summary", ""))), side_body))

        # 2. Contact (STRICTLY NO GITHUB LINK!)
        left_story.append(Paragraph("CONTACT", side_h))
        left_story.append(HRFlowable(width="100%", thickness=0.7, color=divider, spaceAfter=5))
        phone = clean_typography(identity.get("phone", ""))
        email = clean_typography(identity.get("email", ""))
        location = clean_typography(identity.get("location", "")) or "Île-de-France"
        li_href, li_disp = _clean_linkedin_display(identity.get("linkedin", ""))

        if phone:
            left_story.append(Paragraph(f"<b>Tél. :</b> {escape(phone)}", side_body))
        if email:
            left_story.append(Paragraph(f"<b>E-mail :</b> {escape(email)}", side_body))
        left_story.append(Paragraph(f"<b>Localisation :</b> {escape(location)}", side_body))
        if li_href and li_disp:
            left_story.append(
                Paragraph(
                    f'<b>LinkedIn :</b> <a href="{escape(li_href)}" color="#1E4E8C">{escape(li_disp)}</a>',
                    side_body,
                )
            )

        # 3. Langues & 4. Centres d'intérêt
        languages, interests = _extract_languages_and_interests(cv_data.get("languages", []))
        left_story.append(Paragraph("LANGUES", side_h))
        left_story.append(HRFlowable(width="100%", thickness=0.7, color=divider, spaceAfter=5))
        for lang_name, lang_level in languages[:5]:
            txt = f"<b>{escape(lang_name)}</b> : {escape(lang_level)}" if lang_level else f"<b>{escape(lang_name)}</b>"
            left_story.append(Paragraph(txt, side_item, bulletText="•"))

        left_story.append(Paragraph("CENTRES D'INTÉRÊT", side_h))
        left_story.append(HRFlowable(width="100%", thickness=0.7, color=divider, spaceAfter=5))
        for interest in interests[:5]:
            left_story.append(Paragraph(escape(interest), side_item, bulletText="•"))

        # ================= RIGHT MAIN COLUMN =================
        right_story: list[Any] = []

        # 1. Clean human header
        headline = DOMAIN_HEADLINES.get(application.domain, "INFORMATIQUE, CLOUD & CYBERSÉCURITÉ")
        right_story.append(Paragraph(escape(name_display), name_style))
        right_story.append(Paragraph(escape(headline), role_headline))
        right_story.append(
            Paragraph(
                "À la recherche d'un contrat d'apprentissage de 3 ans (Rentrée Septembre 2027)",
                sub_target,
            )
        )
        right_story.append(HRFlowable(width="100%", thickness=1.0, color=navy, spaceAfter=4))

        # 2. Formation (ESME official entry first, then real prior education without duplicate ESME)
        right_story.append(Paragraph("FORMATION", main_h))
        right_story.append(HRFlowable(width="100%", thickness=0.6, color=divider, spaceAfter=3))

        esme_block = [
            Paragraph(escape(esme_info.get("target_period", "09/2027 – 06/2030 (Prévu)")), entry_date),
            Paragraph(
                f"{escape(esme_info.get('display_name', 'ESME – École d’Ingénieurs Généraliste'))} | {escape(esme_info.get('campus', 'Paris / Ivry-sur-Seine'))}",
                entry_title,
            ),
            Paragraph(
                f"Cycle Ingénieur en apprentissage — Spécialisation {escape(esme_info.get('specialization', 'Développement des SI, Cloud, Data, Cybersécurité et Réseau'))}",
                entry_sub,
            ),
        ]
        right_story.append(KeepTogether(esme_block))

        for edu in cv_data.get("education", []):
            school_raw = clean_typography(edu.get("school", ""))
            degree_raw = clean_typography(edu.get("degree", ""))
            details_raw = clean_typography(edu.get("details", ""))
            period_raw = clean_typography(edu.get("period", ""))
            if "esme" in normalize_text(f"{school_raw} {degree_raw}"):
                continue  # Already shown cleanly as the top ESME 2027-2030 block
            if not school_raw and not degree_raw:
                continue
            edu_block: list[Any] = []
            if period_raw:
                edu_block.append(Paragraph(escape(period_raw), entry_date))
            if school_raw:
                edu_block.append(Paragraph(escape(school_raw), entry_title))
            deg_line = " — ".join(p for p in (degree_raw, details_raw) if p)
            if deg_line:
                edu_block.append(Paragraph(escape(deg_line), entry_sub))
            right_story.append(KeepTogether(edu_block))

        # 3. Expériences professionnelles (clean, uniform bullets, anti-orphan KeepTogether)
        right_story.append(Paragraph("EXPÉRIENCES PROFESSIONNELLES", main_h))
        right_story.append(HRFlowable(width="100%", thickness=0.6, color=divider, spaceAfter=3))

        for exp in cv_data.get("experiences", [])[:4]:
            role = clean_typography(exp.get("role", ""))
            company = clean_typography(exp.get("company", ""))
            period = clean_typography(exp.get("period", ""))
            bullets = [clean_typography(b) for b in exp.get("highlights", []) if clean_typography(b)]

            header_parts = [p for p in (role, company) if p]
            header_text = " — ".join(header_parts)
            if period:
                header_text = f"{header_text}  <font color='#5A6778'>({escape(period)})</font>"
            else:
                header_text = escape(header_text)

            exp_block: list[Any] = [
                Paragraph(
                    f"{escape(' — '.join(header_parts))}"
                    + (f" <font color='#5A6778'>| {escape(period)}</font>" if period else ""),
                    entry_title,
                )
            ]
            for b in bullets[:3]:
                exp_block.append(Paragraph(escape(b), bullet_style, bulletText="•"))
            exp_block.append(Spacer(1, 2.5))
            right_story.append(KeepTogether(exp_block))

        # 4. Compétences techniques (clean categories, comma-separated verified skills)
        right_story.append(Paragraph("COMPÉTENCES TECHNIQUES", main_h))
        right_story.append(HRFlowable(width="100%", thickness=0.6, color=divider, spaceAfter=4))

        grouped_skills = _regroup_verified_skills(source_cv, application.domain)
        for cat_label, items in grouped_skills:
            if not items:
                continue
            right_story.append(
                Paragraph(
                    f"<b>{escape(cat_label)} :</b> {escape(', '.join(items))}.",
                    bullet_style,
                    bulletText="•",
                )
            )

        # Optional concise Technical Project (only if verified & stripped of GitHub URLs)
        clean_projects = [
            {
                "name": clean_typography(p.get("name", "")),
                "highlights": [clean_typography(h) for h in p.get("highlights", []) if clean_typography(h)],
            }
            for p in cv_data.get("projects", [])
            if clean_typography(p.get("name", ""))
        ]
        if clean_projects:
            proj = clean_projects[0]
            proj_block: list[Any] = [
                Paragraph("PROJET TECHNIQUE", main_h),
                HRFlowable(width="100%", thickness=0.6, color=divider, spaceAfter=3),
                Paragraph(escape(proj["name"]), entry_title),
            ]
            for h in proj["highlights"][:2]:
                proj_block.append(Paragraph(escape(h), bullet_style, bulletText="•"))
            right_story.append(KeepTogether(proj_block))

        story = left_story + [FrameBreak()] + right_story
        doc.build(story)

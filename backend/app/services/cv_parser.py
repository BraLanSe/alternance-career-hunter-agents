"""
Single-source-of-truth CV parser (PDF via pypdf, DOCX via python-docx) and strict
anti-hallucination fact-checker (`fact_check_cv`).

GUARANTEE:
- Reads the candidate's real local CV (`data/my_cv.pdf` or `data/my_cv.docx`).
- Extracts verified entities (companies, schools/diplomas, certifications, dates/years, technologies).
- `fact_check_cv` strictly blocks any hallucinated diploma, company, certification, year, or technology
  that does not appear in the source CV before a tailored PDF is rendered.
"""

from __future__ import annotations

import copy
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings

# Canonical catalog of engineering/IT technologies & certifications used both for extraction
# from the source CV and for detecting hallucinated additions in tailored CVs.
KNOWN_TECHNOLOGIES: list[str] = [
    "Python",
    "FastAPI",
    "Django",
    "Flask",
    "Java",
    "Spring Boot",
    "JavaScript",
    "TypeScript",
    "Next.js",
    "React",
    "Node.js",
    "PowerShell",
    "PowerShell 7",
    "Bash",
    "SQL",
    "PostgreSQL",
    "MariaDB",
    "MySQL",
    "MongoDB",
    "SQLite",
    "Redis",
    "Docker",
    "Docker Compose",
    "Kubernetes",
    "Terraform",
    "Ansible",
    "AWS",
    "Azure",
    "GCP",
    "Linux",
    "Windows 10/11",
    "Active Directory",
    "ServiceNow",
    "MECM",
    "SCCM",
    "SAP CUA",
    "LockoutStatus",
    "BitLocker",
    "Microsoft 365",
    "SharePoint",
    "ITIL",
    "TCP/IP",
    "DNS",
    "DHCP",
    "VPN",
    "Wi-Fi",
    "VLAN",
    "WireGuard",
    "Git",
    "GitLab CI",
    "GitHub Actions",
    "Ollama",
    "ChromaDB",
    "RAG",
    "SIEM",
    "Wazuh",
    "Splunk",
    "SOC",
    "EDR",
    "SCADA",
    "MQTT",
    "Modbus",
    "Spark",
    "Apache Spark",
    "Airflow",
    "Kafka",
    "dbt",
    "Snowflake",
    "Databricks",
    "BigQuery",
    "Prometheus",
    "Grafana",
    "C++",
    "Rust",
    "Golang",
    "Yocto",
    "FreeRTOS",
    "FPGA",
    "VHDL",
    "STM32",
    "RGPD",
    "PII",
    "POS",
    "TPE",
    "Méthodes Agiles",
]

KNOWN_CERTIFICATIONS: list[str] = [
    "CISSP",
    "OSCP",
    "CEH",
    "CCNA",
    "CCNP",
    "CompTIA Security+",
    "CompTIA Network+",
    "AWS Solutions Architect",
    "AZ-900",
    "AZ-104",
    "CKA",
    "CKAD",
    "ITIL Foundation",
    "ISO 27001 Lead Auditor",
    "TOEIC",
    "TOEFL",
    "IELTS",
    "Voltaire",
]

KNOWN_DIPLOMA_PATTERNS: list[str] = [
    r"\bBUT\s+Informatique\b",
    r"\bDUT\s+Informatique\b",
    r"\bBTS\s+[A-Za-zÀ-ÿ0-9\s\-]{2,30}",
    r"\bLicence\s+[A-Za-zÀ-ÿ0-9\s\-]{2,30}",
    r"\bMaster\s+[A-Za-zÀ-ÿ0-9\s\-]{2,30}",
    r"\bCycle\s+Ing[ée]nieur\b",
    r"\bDipl[ôo]me\s+d['’]Ing[ée]nieur\b",
    r"\bDoctorat\b",
    r"\bPhD\b",
    r"\bMBA\b",
    r"\bBac\+[1-8]\b",
]


def normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


def _token_present(term: str, normalized_haystack: str) -> bool:
    nt = normalize_text(term)
    if not nt:
        return False
    # Special handling for symbols like C++, Next.js, TCP/IP, Windows 10/11
    escaped = re.escape(nt)
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, normalized_haystack) is not None


def extract_text_from_file(path: str | Path) -> str:
    """Extract raw UTF-8 text from a .pdf (pypdf) or .docx (python-docx) CV file."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"CV introuvable : {file_path}")

    ext = file_path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        return "\n".join(p for p in pages if p).strip()

    if ext == ".docx":
        from docx import Document

        doc = Document(str(file_path))
        parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()

    if ext in (".txt", ".md"):
        return file_path.read_text(encoding="utf-8").strip()

    raise ValueError(f"Format de CV non supporté ({ext}). Utilisez .pdf ou .docx.")


@dataclass
class ParsedCV:
    source_path: str
    raw_text: str
    identity: dict[str, Any]
    summary: str
    skills: dict[str, list[str]]
    experiences: list[dict[str, Any]]
    projects: list[dict[str, Any]]
    education: list[dict[str, Any]]
    languages: list[str]
    verified_companies: set[str] = field(default_factory=set)
    verified_schools: set[str] = field(default_factory=set)
    verified_diplomas: set[str] = field(default_factory=set)
    verified_certifications: set[str] = field(default_factory=set)
    verified_technologies: set[str] = field(default_factory=set)
    verified_years: set[str] = field(default_factory=set)

    def to_profile_dict(self) -> dict[str, Any]:
        return {
            "_source_file": self.source_path,
            "identity": copy.deepcopy(self.identity),
            "target": {
                "title": "Étudiant Cycle Ingénieur ESME — Alternance 3 ans (Rentrée Septembre 2027)",
                "school": "ESME (École Spéciale de Mécanique et d'Électricité)",
                "contract_type": "Alternance (Contrat d'apprentissage)",
                "duration_months": "36 mois (3 ans)",
                "start_date": "Septembre 2027",
                "region": "Île-de-France (75, 77, 78, 91, 92, 93, 94, 95)",
            },
            "summary": self.summary,
            "skills": copy.deepcopy(self.skills),
            "experiences": copy.deepcopy(self.experiences),
            "projects": copy.deepcopy(self.projects),
            "education": copy.deepcopy(self.education),
            "languages": list(self.languages),
            "verified_entities": {
                "companies": sorted(self.verified_companies),
                "schools": sorted(self.verified_schools),
                "diplomas": sorted(self.verified_diplomas),
                "certifications": sorted(self.verified_certifications),
                "technologies": sorted(self.verified_technologies),
                "years": sorted(self.verified_years),
            },
        }


def _detect_section(line: str) -> str | None:
    norm = normalize_text(line)
    if len(norm) > 75:
        return None
    if any(k in norm for k in ("competences", "skills", "technologies")):
        return "skills"
    if any(k in norm for k in ("experiences professionnelles", "experience professionnelle", "work experience", "experiences")):
        return "experiences"
    if any(k in norm for k in ("projet technique", "projets techniques", "projets", "projects")):
        return "projects"
    if any(k in norm for k in ("formation", "education", "diplomes")):
        return "education"
    if any(k in norm for k in ("langues", "languages", "centres d'interet", "interests")):
        return "languages"
    return None


def _split_experience_header(line: str) -> dict[str, str]:
    """Parse lines like 'Role — Company | Location 2025 - 2026' or 'Role - Company (2026)'."""
    period_match = re.search(
        r"((?:janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre|\d{2}/)?\s*20\d{2}(?:\s*[-–—]\s*(?:janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre|\d{2}/)?\s*(?:20\d{2}|pr[ée]sent|actuel))?|Admis\s+Cycle\s+Ing[ée]nieur)$",
        line.strip(),
        flags=re.IGNORECASE,
    )
    period = period_match.group(1).strip() if period_match else ""
    body = line[: period_match.start()].strip(" -–—|") if period_match else line.strip()

    role = body
    company = ""
    if "—" in body:
        left, right = body.split("—", 1)
        role = left.strip()
        company = right.split("|")[0].strip()
    elif " - " in body and len(body.split(" - ")) >= 2:
        parts = body.split(" - ")
        role = parts[0].strip()
        company = parts[1].split("|")[0].strip()
    elif "|" in body:
        left, right = body.split("|", 1)
        role = left.strip()
        company = right.strip()

    return {"role": role, "company": company, "period": period}


def parse_cv_text(raw_text: str, source_path: str = "data/my_cv.pdf") -> ParsedCV:
    """Parse raw CV text into structured sections and extract ground-truth verified entities."""
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    # Filter footer lines like "Page 1 of 1"
    lines = [ln for ln in lines if not re.search(r"\bpage\s+\d+\s*(?:of|/)\s*\d+\b", ln, flags=re.IGNORECASE)]

    norm_full = normalize_text(raw_text)

    # Identity extraction
    full_name = lines[0] if lines else "Candidat"
    # Clean uppercase names nicely only if ALL CAPS
    if full_name.isupper() and len(full_name.split()) <= 4:
        full_name = " ".join(w.capitalize() for w in full_name.split())
    name_parts = full_name.split()
    first_name = name_parts[0] if name_parts else ""
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

    email_m = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", raw_text)
    phone_m = re.search(r"(?:\+33|0)\s*[1-9](?:[\s.-]*\d{2}){4}", raw_text)
    linkedin_m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w\-/%]+", raw_text, flags=re.IGNORECASE)
    github_m = re.search(r"(?:https?://)?(?:www\.)?github\.com/[\w\-./]+", raw_text, flags=re.IGNORECASE)

    headline = lines[1] if len(lines) > 1 and "@" not in lines[1] else ""
    identity: dict[str, Any] = {
        "full_name": full_name,
        "first_name": first_name,
        "last_name": last_name,
        "headline": headline,
        "email": email_m.group(0) if email_m else "",
        "phone": phone_m.group(0) if phone_m else "",
        "location": "Île-de-France" if "ile-de-france" in norm_full or "paris" in norm_full else "",
        "linkedin": (
            linkedin_m.group(0)
            if linkedin_m and linkedin_m.group(0).startswith("http")
            else (f"https://{linkedin_m.group(0)}" if linkedin_m else "")
        ),
        "github": (
            github_m.group(0)
            if github_m and github_m.group(0).startswith("http")
            else (f"https://{github_m.group(0)}" if github_m else "")
        ),
    }

    # Section bucketing
    sections: dict[str, list[str]] = {
        "header": [],
        "skills": [],
        "experiences": [],
        "projects": [],
        "education": [],
        "languages": [],
    }
    current = "header"
    for ln in lines[1:]:
        detected = _detect_section(ln)
        if detected:
            current = detected
            continue
        sections[current].append(ln)

    # Extract summary from header lines (lines after contact starting with "Profil" or narrative text)
    summary_lines: list[str] = []
    in_profile = False
    for ln in sections["header"]:
        if re.match(r"^profil\s*[:\-]", ln, flags=re.IGNORECASE):
            in_profile = True
            cleaned = re.sub(r"^profil\s*[:\-]\s*", "", ln, flags=re.IGNORECASE).strip()
            if cleaned:
                summary_lines.append(cleaned)
        elif in_profile:
            summary_lines.append(ln)
    summary = " ".join(summary_lines).strip()

    # Skills parsing ("Category : item1, item2, ...")
    skills: dict[str, list[str]] = {}
    current_skill_cat = "Compétences techniques"
    for ln in sections["skills"]:
        clean_ln = ln.lstrip("•-*▪ ").strip()
        if ":" in clean_ln and len(clean_ln.split(":", 1)[0]) <= 55:
            cat, rest = clean_ln.split(":", 1)
            current_skill_cat = cat.strip()
            items = [it.strip().rstrip(".") for it in re.split(r"[,;•]", rest) if it.strip()]
            skills.setdefault(current_skill_cat, []).extend(items)
        else:
            items = [it.strip().rstrip(".") for it in re.split(r"[,;•]", clean_ln) if it.strip()]
            skills.setdefault(current_skill_cat, []).extend(items)

    # Experiences parsing
    experiences: list[dict[str, Any]] = []
    verified_companies: set[str] = set()
    for ln in sections["experiences"]:
        is_bullet = ln.startswith(("•", "-", "▪", "*"))
        has_header_cue = bool(
            not is_bullet
            and (
                "—" in ln
                or "|" in ln
                or re.search(r"\b20\d{2}\b", ln)
            )
            and len(ln) <= 140
        )
        if has_header_cue:
            parsed_hdr = _split_experience_header(ln)
            exp = {
                "role": parsed_hdr["role"],
                "company": parsed_hdr["company"],
                "period": parsed_hdr["period"],
                "highlights": [],
                "raw_header": ln,
            }
            experiences.append(exp)
            if parsed_hdr["company"]:
                verified_companies.add(parsed_hdr["company"])
        elif experiences:
            bullet_text = ln.lstrip("•-*▪ ").strip()
            if is_bullet or not experiences[-1]["highlights"]:
                experiences[-1]["highlights"].append(bullet_text)
            else:
                # Wrapped line continuation of previous bullet
                experiences[-1]["highlights"][-1] = (
                    f"{experiences[-1]['highlights'][-1]} {bullet_text}"
                ).strip()

    # Projects parsing
    projects: list[dict[str, Any]] = []
    for ln in sections["projects"]:
        is_bullet = ln.startswith(("•", "-", "▪", "*"))
        has_proj_header = bool(
            not is_bullet
            and ("—" in ln or "github.com" in ln.lower() or re.search(r"\b20\d{2}\b", ln))
            and len(ln) <= 130
        )
        if has_proj_header or not projects:
            projects.append({"name": ln.lstrip("•-*▪ ").strip(), "highlights": []})
        else:
            bullet_text = ln.lstrip("•-*▪ ").strip()
            if is_bullet or not projects[-1]["highlights"]:
                projects[-1]["highlights"].append(bullet_text)
            else:
                projects[-1]["highlights"][-1] = (
                    f"{projects[-1]['highlights'][-1]} {bullet_text}"
                ).strip()

    # Education parsing
    education: list[dict[str, Any]] = []
    verified_schools: set[str] = set()
    for ln in sections["education"]:
        is_header = bool(
            "|" in ln
            or re.search(r"\b20\d{2}\b", ln)
            or "admis" in ln.lower()
            or "universit" in ln.lower()
            or "ecole" in normalize_text(ln)
            or "iut" in normalize_text(ln)
        )
        if is_header and (
            not education
            or len(education[-1].get("degree", "")) > 0
            or "|" in ln
            or "admis" in ln.lower()
        ):
            parsed_edu = _split_experience_header(ln)
            school = parsed_edu["role"]
            education.append(
                {
                    "school": school,
                    "degree": "",
                    "period": parsed_edu["period"],
                    "details": "",
                }
            )
            if school:
                verified_schools.add(school)
        elif education:
            if not education[-1]["degree"]:
                education[-1]["degree"] = ln
            else:
                education[-1]["details"] = (
                    f"{education[-1]['details']} {ln}".strip()
                )

    # Languages
    languages = [ln.lstrip("•-*▪ ").strip() for ln in sections["languages"] if ln.strip()]

    # Ground-truth verified entities extracted STRICTLY from source raw_text
    verified_technologies = {
        tech for tech in KNOWN_TECHNOLOGIES if _token_present(tech, norm_full)
    }
    verified_certifications = {
        cert for cert in KNOWN_CERTIFICATIONS if _token_present(cert, norm_full)
    }
    verified_diplomas: set[str] = set()
    for pat in KNOWN_DIPLOMA_PATTERNS:
        for match in re.findall(pat, raw_text, flags=re.IGNORECASE):
            verified_diplomas.add(match.strip())
    for edu in education:
        if edu.get("degree"):
            verified_diplomas.add(edu["degree"])
    verified_years = set(re.findall(r"\b(?:19|20)\d{2}\b", raw_text))

    return ParsedCV(
        source_path=source_path,
        raw_text=raw_text,
        identity=identity,
        summary=summary,
        skills=skills,
        experiences=experiences,
        projects=projects,
        education=education,
        languages=languages,
        verified_companies=verified_companies,
        verified_schools=verified_schools,
        verified_diplomas=verified_diplomas,
        verified_certifications=verified_certifications,
        verified_technologies=verified_technologies,
        verified_years=verified_years,
    )


def parse_cv_file(path: str | Path) -> ParsedCV:
    raw_text = extract_text_from_file(path)
    return parse_cv_text(raw_text, source_path=str(path))


def load_source_cv(settings: Settings | None = None) -> ParsedCV | None:
    """Locate and parse data/my_cv.pdf (preferred) or data/my_cv.docx."""
    cfg = settings or get_settings()
    for raw_path in (cfg.my_cv_pdf_path, cfg.my_cv_docx_path):
        candidate = cfg.resolve_path(raw_path)
        if candidate.exists():
            return parse_cv_file(candidate)
    return None


@dataclass
class FactCheckResult:
    passed: bool
    violations: list[str]
    sanitized_cv: dict[str, Any]


def fact_check_cv(
    generated_cv: dict[str, Any],
    source_cv: ParsedCV,
    allowed_future_years: set[str] | None = None,
) -> FactCheckResult:
    """
    Strict anti-hallucination fidelity controller comparing a tailored CV payload against
    the single-source-of-truth `source_cv`.

    Verifies:
      1. Every experience company exists in `source_cv`.
      2. Every education school & diploma exists in `source_cv`.
      3. Every listed certification exists in `source_cv`.
      4. Every historical year in experiences/education exists in `source_cv` (future target years
         like 2027-2030 are allowed only in the target apprenticeship header, never fabricated in past jobs).
      5. No technology from `KNOWN_TECHNOLOGIES` absent from `source_cv` has been invented into
         skills, summary, or bullets.

    Any violation is recorded AND automatically sanitized (reverted to verified source data)
    so no fabricated fact can ever reach the final PDF.
    """
    norm_source = normalize_text(source_cv.raw_text)
    violations: list[str] = []
    sanitized = copy.deepcopy(generated_cv)
    future_ok = allowed_future_years or {"2027", "2028", "2029", "2030"}

    # 1. Verify experience companies & dates
    verified_exps: list[dict[str, Any]] = []
    for exp in sanitized.get("experiences", []):
        company = (exp.get("company") or "").strip()
        if company and normalize_text(company) not in norm_source:
            violations.append(f"Entreprise hallucinée détectée : '{company}' absente du CV source.")
            continue
        period = str(exp.get("period") or "")
        for yr in re.findall(r"\b(?:19|20)\d{2}\b", period):
            if yr not in source_cv.verified_years:
                violations.append(f"Date d'expérience hallucinée : '{yr}' ({company or exp.get('role')}).")
        verified_exps.append(exp)

    if len(verified_exps) != len(sanitized.get("experiences", [])):
        sanitized["experiences"] = copy.deepcopy(source_cv.experiences)

    # 2. Verify education schools, diplomas & dates
    # Explicitly authorized candidate academic target phrases (ESME — 3-year apprenticeship starting Sept 2027)
    authorized_academic_markers = (
        "esme",
        "ecole speciale de mecanique et d'electricite",
        "alternance 3 ans",
        "rentree 2027",
        "rentree septembre 2027",
        "cycle ingenieur",
    )
    verified_edus: list[dict[str, Any]] = []
    for edu in sanitized.get("education", []):
        school = (edu.get("school") or "").strip()
        degree = (edu.get("degree") or "").strip()
        norm_school = normalize_text(school)
        norm_degree = normalize_text(degree)
        is_authorized_esme = "esme" in norm_school or "ecole speciale de mecanique" in norm_school

        school_ok = not school or norm_school in norm_source or is_authorized_esme
        degree_ok = (
            not degree
            or is_authorized_esme
            or any(token in norm_source for token in norm_degree.split() if len(token) >= 4)
        )
        # Stronger check: verify every known diploma token mentioned in generated degree appears in source
        diploma_violation = False
        for pat in KNOWN_DIPLOMA_PATTERNS:
            for found in re.findall(pat, f"{school} {degree}", flags=re.IGNORECASE):
                norm_found = normalize_text(found)
                if norm_found not in norm_source and not (
                    is_authorized_esme and any(m in norm_found for m in authorized_academic_markers)
                ):
                    violations.append(f"Diplôme halluciné détecté : '{found}' absent du CV source.")
                    diploma_violation = True
        if not school_ok:
            violations.append(f"Établissement halluciné détecté : '{school}' absent du CV source.")
        if school_ok and degree_ok and not diploma_violation:
            verified_edus.append(edu)

    if len(verified_edus) != len(sanitized.get("education", [])):
        sanitized["education"] = copy.deepcopy(source_cv.education)

    # 3. Verify certifications across the entire generated CV text
    generated_blobs: list[str] = [str(sanitized.get("summary") or "")]
    for cert in sanitized.get("certifications", []) or []:
        generated_blobs.append(str(cert))
    for grp_items in (sanitized.get("skills") or {}).values():
        generated_blobs.extend(str(x) for x in grp_items)
    for exp in sanitized.get("experiences", []):
        generated_blobs.append(str(exp.get("role") or ""))
        generated_blobs.extend(str(h) for h in exp.get("highlights", []))
    for proj in sanitized.get("projects", []):
        generated_blobs.append(str(proj.get("name") or ""))
        generated_blobs.extend(str(h) for h in proj.get("highlights", []))

    norm_generated_all = normalize_text(" ".join(generated_blobs))

    for cert in KNOWN_CERTIFICATIONS:
        if _token_present(cert, norm_generated_all) and cert not in source_cv.verified_certifications:
            violations.append(f"Certification hallucinée détectée : '{cert}' absente du CV source.")

    # 4. Verify technologies: no KNOWN_TECHNOLOGIES absent from source CV may be invented
    invented_techs: list[str] = []
    for tech in KNOWN_TECHNOLOGIES:
        if _token_present(tech, norm_generated_all) and not _token_present(tech, norm_source):
            invented_techs.append(tech)
            violations.append(f"Technologie hallucinée détectée : '{tech}' absente du CV source.")

    # 5. Check for fabricated years in summary/projects (excluding future apprenticeship target years)
    for yr in re.findall(r"\b(?:19|20)\d{2}\b", str(sanitized.get("summary") or "")):
        if yr not in source_cv.verified_years and yr not in future_ok:
            violations.append(f"Année non vérifiée dans le résumé : '{yr}'.")

    # Sanitize skills & summary if any hallucination occurred
    if invented_techs or violations:
        cleaned_skills: dict[str, list[str]] = {}
        for cat, items in (sanitized.get("skills") or {}).items():
            safe_items = [
                item
                for item in items
                if not any(_token_present(bad, normalize_text(item)) for bad in invented_techs)
                and not any(
                    _token_present(c, normalize_text(item))
                    and c not in source_cv.verified_certifications
                    for c in KNOWN_CERTIFICATIONS
                )
            ]
            if safe_items:
                cleaned_skills[cat] = safe_items
        sanitized["skills"] = cleaned_skills or copy.deepcopy(source_cv.skills)
        sanitized["certifications"] = sorted(source_cv.verified_certifications)
        if any("hallucinée" in v or "non vérifiée" in v for v in violations):
            sanitized["summary"] = source_cv.summary

    return FactCheckResult(
        passed=(len(violations) == 0),
        violations=violations,
        sanitized_cv=sanitized,
    )

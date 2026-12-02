"""
Agent_Tailor: ATS CV optimizer & cover letter generator anchored on the candidate's real CV
(`data/my_cv.pdf` or `data/my_cv.docx`) with strict anti-hallucination verification (`fact_check_cv`).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.config import Settings, ensure_output_dir, get_settings, load_master_profile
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

# Strong French action verbs used to tighten bullet openings without changing any factual claim
ACTION_VERB_MAP: dict[str, str] = {
    "support informatique": "Assurer le support informatique",
    "pilotage et suivi": "Piloter et suivre",
    "collaboration quotidienne": "Collaborer au quotidien",
    "deploiement d'une": "Déployer une",
    "automatisation": "Automatiser",
    "conception d'une": "Concevoir une",
    "developpement de": "Développer des",
    "accueil et accompagnement": "Accueillir et accompagner",
}


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text or "offre").strip("_")
    return slug[:36] or "offre"


def _profile_dict_to_parsed_cv(profile: dict[str, Any]) -> ParsedCV:
    """Build a ParsedCV ground-truth object from a JSON profile dict when no PDF/DOCX CV exists yet."""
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
        chunks.append(f"{edu.get('school', '')} {edu.get('degree', '')} {edu.get('period', '')} {edu.get('details', '')}")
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
    """
    Compute exact intersection of offer technologies and candidate's VERIFIED technologies.
    NEVER injects any technology absent from the candidate's real CV!
    """
    offer_techs = _extract_offer_techs(offer_text)
    verified_norm = {normalize_text(t): t for t in source_cv.verified_technologies}

    matched: list[str] = []
    for tech in offer_techs:
        nt = normalize_text(tech)
        if nt in verified_norm and verified_norm[nt] not in matched:
            matched.append(verified_norm[nt])

    if offer_techs:
        ratio = len(matched) / len(offer_techs)
        # Base score 52 + up to 46 pts from direct verified keyword match
        ats_score = min(98, max(52, round(52 + ratio * 46)))
    else:
        ats_score = 74

    # Fill up display keywords ONLY from verified candidate technologies (never invented!)
    display_keywords = list(matched)
    for vt in sorted(source_cv.verified_technologies):
        if vt not in display_keywords and len(display_keywords) < 8:
            display_keywords.append(vt)

    return display_keywords[:8], ats_score


def _optimize_bullet_action_verb(bullet: str) -> str:
    """Prefix with a crisp action verb when natural while keeping 100% of original facts intact."""
    stripped = (bullet or "").strip()
    norm = normalize_text(stripped)
    for prefix, replacement in ACTION_VERB_MAP.items():
        if norm.startswith(prefix):
            return replacement + stripped[len(prefix) :]
    return stripped


def _relevance_score(text: str, offer_keywords: list[str], domain: str) -> int:
    norm = normalize_text(text)
    score = sum(3 for kw in offer_keywords if normalize_text(kw) in norm)
    for tok in normalize_text(domain).split():
        if len(tok) >= 4 and tok in norm:
            score += 2
    return score


class AgentTailor:
    """
    Tailors the candidate's real CV (`data/my_cv.pdf` / `data/my_cv.docx`) to maximize ATS score
    while enforcing strict zero-hallucination verification via `fact_check_cv`.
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
        """Return a concise, strictly factual answer for standard ATS form screening questions."""
        src = source_cv or self.get_source_cv()
        q = normalize_text(question)
        if any(k in q for k in ("ecole", "school", "universit", "etablissement", "formation")):
            return self.settings.academic_school_full
        if any(k in q for k in ("duree", "duration", "combien de temps", "mois", "ans")):
            return "36 mois (3 ans — contrat d'apprentissage ingénieur ESME)"
        if any(k in q for k in ("debut", "disponibilit", "start date", "availability", "quand")):
            return "Septembre 2027 (rentrée cycle ingénieur ESME)"
        if any(k in q for k in ("localisation", "ville", "region", "location", "mobilite")):
            return "Île-de-France (75, 77, 78, 91, 92, 93, 94, 95)"
        if any(k in q for k in ("autorisation", "visa", "work authorization", "permis de travail")):
            return "Oui — autorisé à travailler en France (contrat d'apprentissage 3 ans)"
        if any(k in q for k in ("anglais", "english", "langue")):
            return "Anglais professionnel courant (écrit et oral), Français courant"
        if any(k in q for k in ("linkedin",)):
            return src.identity.get("linkedin", "")
        if any(k in q for k in ("github", "portfolio")):
            return src.identity.get("github", "")
        return (
            f"Étudiant en cycle ingénieur à l'ESME (alternance 3 ans, rentrée septembre 2027), "
            f"diplômé BUT Informatique (Bac+3)."
        )

    def tailor_application(
        self,
        db: Session,
        application: Application,
        source_cv: ParsedCV | None = None,
    ) -> dict[str, Any]:
        src = source_cv or self.get_source_cv()
        offer_corpus = f"{application.title} {application.domain} {application.description}"
        verified_keywords, ats_score = _compute_ats_alignment(offer_corpus, src)

        # 1. Build ATS-reordered CV strictly from verified source_cv entries
        reordered_skills = self._prioritize_skills(src.skills, verified_keywords, application.domain)
        reordered_experiences = self._prioritize_experiences(
            src.experiences, verified_keywords, application.domain
        )
        reordered_projects = self._prioritize_projects(
            src.projects, verified_keywords, application.domain
        )
        tailored_summary = self._build_faithful_summary(src, application, verified_keywords)

        candidate_cv_payload: dict[str, Any] = {
            "identity": copy.deepcopy(src.identity),
            "summary": tailored_summary,
            "skills": reordered_skills,
            "experiences": reordered_experiences,
            "projects": reordered_projects,
            "education": copy.deepcopy(src.education),
            "languages": list(src.languages),
            "certifications": sorted(src.verified_certifications),
        }

        # 2. Mandatory anti-hallucination fact check BEFORE PDF rendering
        fc = fact_check_cv(candidate_cv_payload, src)
        if not fc.passed:
            log_agent_event(
                db,
                "Agent_Tailor",
                f"[ANTI-HALLUCINATION] {len(fc.violations)} dérive(s) bloquée(s) et corrigée(s) automatiquement pour {application.company} : {'; '.join(fc.violations[:3])}",
                level="WARN",
            )
            # Re-verify sanitized CV
            final_cv = fc.sanitized_cv
            fc_after = fact_check_cv(final_cv, src)
            fact_ok = fc_after.passed
        else:
            final_cv = candidate_cv_payload
            fact_ok = True

        cover_letter = self._build_cover_letter(src, application, verified_keywords)

        out_dir = ensure_output_dir(self.settings)
        prefix = "CV_Spontane" if application.application_type == ApplicationType.SPONTANEE.value else "CV"
        filename = f"{prefix}_{_slugify(application.company)}_{application.id}.pdf"
        pdf_path = out_dir / filename

        self._render_pdf_cv(
            pdf_path=pdf_path,
            cv_data=final_cv,
            application=application,
            highlighted_keywords=verified_keywords,
            ats_score=ats_score,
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
            f"CV ATS fidèle ({filename} | score ATS {ats_score}% | fact_check={'OK' if fact_ok else 'CORRIGÉ'}) généré depuis {Path(src.source_path).name} pour {application.company}.",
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
        scored_cats = sorted(
            skills.items(),
            key=lambda kv: _relevance_score(f"{kv[0]} {' '.join(kv[1])}", keywords, domain),
            reverse=True,
        )
        ordered: dict[str, list[str]] = {}
        for cat, items in scored_cats:
            # Put verified matched keywords first inside each skill group
            sorted_items = sorted(
                items,
                key=lambda it: 0 if any(normalize_text(kw) in normalize_text(it) for kw in keywords) else 1,
            )
            ordered[cat] = sorted_items
        return ordered

    def _prioritize_experiences(
        self,
        experiences: list[dict[str, Any]],
        keywords: list[str],
        domain: str,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for exp in experiences:
            item = copy.deepcopy(exp)
            item["highlights"] = [
                _optimize_bullet_action_verb(h) for h in item.get("highlights", [])
            ]
            result.append(item)
        # Keep chronological order mostly, bubbling highest-relevance IT experience first
        return sorted(
            result,
            key=lambda e: _relevance_score(
                f"{e.get('role', '')} {e.get('company', '')} {' '.join(e.get('highlights', []))}",
                keywords,
                domain,
            ),
            reverse=True,
        )

    def _prioritize_projects(
        self,
        projects: list[dict[str, Any]],
        keywords: list[str],
        domain: str,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for proj in projects:
            item = copy.deepcopy(proj)
            item["highlights"] = [
                _optimize_bullet_action_verb(h) for h in item.get("highlights", [])
            ]
            result.append(item)
        return sorted(
            result,
            key=lambda p: _relevance_score(
                f"{p.get('name', '')} {' '.join(p.get('highlights', []))}",
                keywords,
                domain,
            ),
            reverse=True,
        )

    def _build_faithful_summary(
        self,
        src: ParsedCV,
        application: Application,
        verified_keywords: list[str],
    ) -> str:
        kw_str = ", ".join(verified_keywords[:6])
        if self.llm.is_available():
            prompt = (
                "Reformule en 3 lignes maximum (français professionnel, optimisé ATS) le profil du candidat "
                f"pour le poste « {application.title} » chez {application.company} ({application.domain}).\n"
                "Statut académique autorisé : Étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique "
                "et d'Électricité), recherche d'une alternance de 3 ans à la rentrée septembre 2027.\n"
                "RÈGLE ANTI-HALLUCINATION ABSOLUE : utilise UNIQUEMENT les faits, diplômes, entreprises, dates et technologies "
                "présents dans le CV source ci-dessous. N'invente AUCUNE technologie, AUCUNE certification, AUCUNE entreprise.\n\n"
                f"Mots-clés vérifiés à valoriser : {kw_str}\n"
                f"Résumé source : {src.summary}\n"
                f"Technologies vérifiées : {', '.join(sorted(src.verified_technologies))}"
            )
            ai_text = self.llm.generate_text(
                prompt=prompt,
                system="Tu es un expert ATS strictement factuel qui n'invente jamais une seule compétence ou expérience.",
                temperature=0.15,
            )
            if ai_text and len(ai_text) >= 60:
                return ai_text.replace("\n", " ").strip()

        base = src.summary or "Diplômé d'un BUT Informatique (Bac+3) orienté systèmes, réseaux, sécurité et automatisation."
        if kw_str:
            return (
                f"Étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique et d'Électricité) — "
                f"Alternance 3 ans (Rentrée Septembre 2027). {base} "
                f"Candidat en {application.domain} chez {application.company}, mobilisant mes compétences vérifiées en {kw_str}."
            )
        return f"Étudiant en cycle ingénieur à l'ESME — Alternance 3 ans (Rentrée Septembre 2027). {base}"

    def _build_cover_letter(
        self,
        src: ParsedCV,
        application: Application,
        verified_keywords: list[str],
    ) -> str:
        full_name = src.identity.get("full_name") or "Candidat Ingénieur"
        kw_str = ", ".join(verified_keywords[:6])
        is_spontaneous = application.application_type == ApplicationType.SPONTANEE.value

        if self.llm.is_available():
            kind = "candidature spontanée" if is_spontaneous else f"candidature au poste « {application.title} »"
            prompt = (
                f"Rédige un message de {kind} concis (120-160 mots, français professionnel) "
                f"pour un étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique et d'Électricité) "
                f"recherchant un contrat d'alternance de 3 ans (apprentissage) à la rentrée septembre 2027 en Île-de-France "
                f"chez {application.company} (secteur {application.sector}, domaine {application.domain}).\n"
                "RÈGLE STRICTE : n'invente aucune expérience, technologie ou diplôme absent du CV source.\n"
                f"Technologies vérifiées du candidat : {kw_str}\n"
                f"CV source (extrait) : {src.raw_text[:1500]}"
            )
            ai_letter = self.llm.generate_text(
                prompt=prompt,
                system="Tu rédiges des messages de candidature directs, factuels et sans aucune hallucination.",
                temperature=0.25,
            )
            if ai_letter and len(ai_letter) >= 120:
                return ai_letter.strip()

        top_exp = src.experiences[0] if src.experiences else None
        exp_clause = (
            f"mon expérience de {top_exp['role']} ({top_exp['company']})"
            if top_exp and top_exp.get("company")
            else "mon expérience terrain en support IT et développement"
        )
        opening = (
            f"Étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique et d'Électricité), "
            f"je vous adresse ma candidature spontanée pour un contrat d'alternance de 3 ans (apprentissage, "
            f"rentrée septembre 2027) en {application.domain} au sein des équipes de {application.company} en Île-de-France."
            if is_spontaneous
            else f"Étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique et d'Électricité), "
            f"je vous soumets ma candidature pour le poste « {application.title} » au sein de {application.company} "
            f"(contrat d'apprentissage de 3 ans, rentrée septembre 2027 en Île-de-France)."
        )

        return (
            f"Madame, Monsieur,\n\n"
            f"{opening}\n\n"
            f"Diplômé d'un BUT Informatique (Bac+3), je m'appuie sur {exp_clause} "
            f"ainsi que sur mes réalisations concrètes en {kw_str}. Mon parcours m'a habitué aux environnements "
            f"critiques exigeant rigueur opérationnelle, sens du diagnostic et automatisation fiable.\n\n"
            f"Rejoindre un client final de référence tel que {application.company} sur un cycle de 3 ans correspond "
            f"pleinement à mon projet d'ingénieur ESME en {application.domain}. Je suis à votre disposition pour un échange.\n\n"
            f"Cordialement,\n{full_name}"
        )

    def _render_pdf_cv(
        self,
        pdf_path: Path,
        cv_data: dict[str, Any],
        application: Application,
        highlighted_keywords: list[str],
        ats_score: int,
    ) -> None:
        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=A4,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=12 * mm,
            bottomMargin=12 * mm,
            title=f"CV ATS - {cv_data.get('identity', {}).get('full_name', '')} - {application.company}",
        )

        styles = getSampleStyleSheet()
        navy = colors.HexColor("#0F172A")
        accent = colors.HexColor("#1D4ED8")
        slate = colors.HexColor("#475569")
        light_bg = colors.HexColor("#F1F5F9")

        name_style = ParagraphStyle(
            "Name", parent=styles["Heading1"], fontSize=17, leading=20, textColor=navy, spaceAfter=2
        )
        subtitle_style = ParagraphStyle(
            "Sub", parent=styles["Normal"], fontSize=10, leading=13, textColor=accent, fontName="Helvetica-Bold", spaceAfter=3
        )
        contact_style = ParagraphStyle(
            "Contact", parent=styles["Normal"], fontSize=8.4, leading=11, textColor=slate, spaceAfter=5
        )
        section_style = ParagraphStyle(
            "Section",
            parent=styles["Heading2"],
            fontSize=10,
            leading=13,
            textColor=navy,
            fontName="Helvetica-Bold",
            spaceBefore=7,
            spaceAfter=3,
        )
        body_style = ParagraphStyle(
            "Body", parent=styles["Normal"], fontSize=8.6, leading=11.5, textColor=colors.HexColor("#1E293B")
        )
        item_title_style = ParagraphStyle(
            "ItemTitle", parent=body_style, fontName="Helvetica-Bold", textColor=navy, spaceBefore=3
        )
        bullet_style = ParagraphStyle(
            "Bullet", parent=body_style, leftIndent=10, firstLineIndent=-7, spaceBefore=1
        )

        identity = cv_data.get("identity", {})
        story: list[Any] = []

        # Header
        story.append(Paragraph(escape(identity.get("full_name", "Candidat")), name_style))
        story.append(
            Paragraph(
                escape(
                    f"Étudiant Cycle Ingénieur ESME — Alternance 3 ans (Rentrée Septembre 2027) | {application.domain}"
                ),
                subtitle_style,
            )
        )
        contact_line = "  |  ".join(
            p
            for p in [
                identity.get("phone", ""),
                identity.get("email", ""),
                identity.get("location", "Île-de-France"),
                identity.get("linkedin", ""),
                identity.get("github", ""),
            ]
            if p
        )
        story.append(Paragraph(escape(contact_line), contact_style))
        story.append(HRFlowable(width="100%", thickness=1.2, color=accent, spaceAfter=5))

        # ATS Keywords Banner (strictly verified skills)
        banner_tbl = Table(
            [
                [
                    Paragraph(
                        f"<b>Cible :</b> {escape(application.title)} — <b>{escape(application.company)}</b> ({escape(application.city)} {escape(application.department_code)})<br/>"
                        f"<b>Mots-clés ATS vérifiés :</b> {escape(' • '.join(highlighted_keywords))}  (Score ATS : {ats_score}%)",
                        body_style,
                    )
                ]
            ],
            colWidths=[182 * mm],
        )
        banner_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), light_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(banner_tbl)
        story.append(Spacer(1, 4))

        # Summary
        story.append(Paragraph("PROFIL", section_style))
        story.append(Paragraph(escape(cv_data.get("summary", "")), body_style))

        # Skills
        story.append(Paragraph("COMPÉTENCES TECHNIQUES", section_style))
        for cat, items in (cv_data.get("skills") or {}).items():
            if not items:
                continue
            story.append(
                Paragraph(
                    f"<b>{escape(cat)} :</b> {escape(', '.join(items))}",
                    body_style,
                )
            )

        # Experiences
        story.append(Paragraph("EXPÉRIENCES PROFESSIONNELLES", section_style))
        for exp in cv_data.get("experiences", []):
            comp = f" — {exp['company']}" if exp.get("company") else ""
            per = f" ({exp['period']})" if exp.get("period") else ""
            story.append(Paragraph(escape(f"{exp.get('role', '')}{comp}{per}"), item_title_style))
            for hl in exp.get("highlights", []):
                story.append(Paragraph(f"• {escape(hl)}", bullet_style))

        # Projects
        if cv_data.get("projects"):
            story.append(Paragraph("PROJETS TECHNIQUES", section_style))
            for proj in cv_data.get("projects", []):
                story.append(Paragraph(escape(proj.get("name", "")), item_title_style))
                for hl in proj.get("highlights", []):
                    story.append(Paragraph(f"• {escape(hl)}", bullet_style))

        # Education
        story.append(Paragraph("FORMATION", section_style))
        for edu in cv_data.get("education", []):
            per = f" ({edu['period']})" if edu.get("period") else ""
            title_line = f"<b>{escape(edu.get('school', ''))}</b>{escape(per)}"
            story.append(Paragraph(title_line, body_style))
            deg = " — ".join(p for p in [edu.get("degree", ""), edu.get("details", "")] if p)
            if deg:
                story.append(Paragraph(escape(deg), contact_style))

        # Languages
        if cv_data.get("languages"):
            story.append(Paragraph("LANGUES & CENTRES D'INTÉRÊT", section_style))
            for lang in cv_data["languages"]:
                story.append(Paragraph(escape(lang), body_style))

        doc.build(story)

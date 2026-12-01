"""Agent_Tailor: Generates tailored A4 PDF CVs (ReportLab) and concise motivation letters from master_profile.json."""

from __future__ import annotations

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
from app.database import Application, ApplicationStatus, log_agent_event
from app.llm import LocalLLMClient

DOMAIN_SKILL_PRIORITY: dict[str, list[str]] = {
    "Cybersécurité": ["cybersecurity", "cloud_infra", "data_backend", "embedded_energy"],
    "Cloud & Infrastructure Réseau": ["cloud_infra", "cybersecurity", "data_backend", "embedded_energy"],
    "Data Engineering": ["data_backend", "cloud_infra", "cybersecurity", "embedded_energy"],
    "Systèmes Embarqués": ["embedded_energy", "cloud_infra", "data_backend", "cybersecurity"],
    "Énergie / Smart Grids": ["embedded_energy", "cybersecurity", "cloud_infra", "data_backend"],
}

SKILL_SECTION_LABELS: dict[str, str] = {
    "cybersecurity": "Cybersécurité & IAM",
    "cloud_infra": "Cloud, Systèmes & Réseaux",
    "data_backend": "Data Engineering & Backend",
    "embedded_energy": "Systèmes Embarqués & Smart Grids",
}


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text or "offre").strip("_")
    return slug[:36] or "offre"


def _extract_offer_keywords(application: Application) -> list[str]:
    corpus = f"{application.title} {application.description}".lower()
    candidates = [
        "Python", "Linux", "Docker", "Kubernetes", "SIEM", "SOC", "EDR", "Active Directory",
        "PowerShell", "SCADA", "Smart Grids", "VLAN", "TCP/IP", "Terraform", "Ansible",
        "Java", "Spring Boot", "PostgreSQL", "SQL", "Spark", "Airflow", "MQTT", "Modbus",
        "Yocto", "C/C++", "GitLab CI", "Prometheus", "Grafana", "Zero Trust", "OIV", "IEC 62443",
    ]
    found = [kw for kw in candidates if kw.lower() in corpus]
    return found[:8] or ["Linux", "Python", "Docker", "Réseaux", "Sécurité"]


class AgentTailor:
    """Tailors candidate CV PDF and cover message for each accepted final-client offer."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)

    def tailor_application(self, db: Session, application: Application) -> dict[str, Any]:
        profile = load_master_profile(self.settings)
        keywords = _extract_offer_keywords(application)

        tailored_summary = self._build_tailored_summary(profile, application, keywords)
        cover_letter = self._build_cover_letter(profile, application, keywords)

        out_dir = ensure_output_dir(self.settings)
        filename = f"CV_{_slugify(application.company)}_{application.id}.pdf"
        pdf_path = out_dir / filename

        self._render_pdf_cv(
            pdf_path=pdf_path,
            profile=profile,
            application=application,
            tailored_summary=tailored_summary,
            highlighted_keywords=keywords,
        )

        application.cv_pdf_path = str(pdf_path)
        application.cover_letter = cover_letter
        if application.status == ApplicationStatus.DISCOVERED.value:
            application.status = ApplicationStatus.TAILORED.value
        db.commit()
        db.refresh(application)

        log_agent_event(
            db,
            "Agent_Tailor",
            f"CV PDF ciblé ({filename}) et message de motivation générés pour {application.company} ({application.domain}).",
            level="SUCCESS",
            details={"pdf_path": str(pdf_path), "keywords": keywords},
        )
        return {
            "application_id": application.id,
            "cv_pdf_path": str(pdf_path),
            "cover_letter": cover_letter,
            "keywords": keywords,
        }

    def _build_tailored_summary(
        self,
        profile: dict[str, Any],
        application: Application,
        keywords: list[str],
    ) -> str:
        kw_str = ", ".join(keywords[:6])
        prompt = (
            "Rédige un paragraphe d'accroche de CV (3 lignes max, en français professionnel, sans puces) "
            f"pour un candidat diplômé BUT Informatique (Bac+3) visant un contrat d'apprentissage ingénieur "
            f"de 2 à 3 ans (rentrée septembre 2027) chez {application.company} sur le poste : {application.title}.\n"
            f"Mots-clés prioritaires de l'offre : {kw_str}.\n"
            f"Expériences clés du candidat : Support IT N1/On-Field sur site critique, stage backend Java/Spring Boot/PostgreSQL/Docker, projets IA/PowerShell/Linux."
        )
        ai_text = self.llm.generate_text(
            prompt=prompt,
            system="Tu es un coach carrière ingénieur français concis et percutant.",
            temperature=0.25,
        )
        if ai_text and len(ai_text) >= 60:
            return ai_text.replace("\n", " ").strip()

        return (
            f"Futur apprenti ingénieur (rentrée septembre 2027, rythme 2 à 3 ans) issu d'un BUT Informatique (Bac+3), "
            f"spécialisé en {application.domain}. Fort d'une expérience terrain en support IT N1/On-Field sur site critique "
            f"et d'un stage backend Java/Spring Boot/PostgreSQL/Docker, je souhaite contribuer aux enjeux de {application.company} "
            f"autour de {kw_str}."
        )

    def _build_cover_letter(
        self,
        profile: dict[str, Any],
        application: Application,
        keywords: list[str],
    ) -> str:
        identity = profile.get("identity", {})
        full_name = identity.get("full_name", "Candidat Ingénieur")
        kw_str = ", ".join(keywords[:6])

        prompt = (
            "Rédige un message de motivation concis (120-160 mots maximum, français professionnel, prêt à être collé "
            "dans un formulaire ATS) pour une candidature en alternance d'ingénieur 2 à 3 ans (rentrée septembre 2027) "
            f"en Île-de-France chez {application.company} (client final, secteur {application.sector}).\n"
            f"Poste : {application.title}\n"
            f"Compétences de l'offre à mettre en valeur : {kw_str}\n"
            "Profil : BUT Informatique Bac+3, expérience technicien support IT N1 / On-Field sur site critique, "
            "stage développement backend Java/Spring Boot/PostgreSQL/Docker, projets IA/PowerShell/Linux."
        )
        ai_letter = self.llm.generate_text(
            prompt=prompt,
            system="Tu rédiges des messages de motivation directs, crédibles techniquement et sans clichés.",
            temperature=0.3,
        )
        if ai_letter and len(ai_letter) >= 120:
            return ai_letter.strip()

        return (
            f"Madame, Monsieur,\n\n"
            f"Actuellement diplômé d'un BUT Informatique (Bac+3) et intégrant un cycle d'ingénieur en apprentissage "
            f"pour la rentrée de septembre 2027 (contrat de 2 à 3 ans en Île-de-France), je vous soumets ma candidature "
            f"pour le poste « {application.title} » au sein de {application.company}.\n\n"
            f"Mon parcours combine rigueur opérationnelle et maîtrise technique : mon expérience de technicien support IT N1 "
            f"et On-Field sur un site critique m'a confronté aux exigences de disponibilité, de sécurité et de gestion "
            f"d'incidents (Active Directory, réseaux, PowerShell, Linux), tandis que mon stage backend "
            f"(Java/Spring Boot, PostgreSQL, Docker) et mes projets d'automatisation Python/IA m'ont donné de solides "
            f"bases d'ingénierie logicielle et système directement mobilisables sur {kw_str}.\n\n"
            f"Rejoindre un client final tel que {application.company} représente l'opportunité idéale de m'investir dans la durée "
            f"sur des systèmes à fort impact en {application.domain}. Je suis disponible dès à présent pour un échange.\n\n"
            f"Cordialement,\n{full_name}"
        )

    def _render_pdf_cv(
        self,
        pdf_path: Path,
        profile: dict[str, Any],
        application: Application,
        tailored_summary: str,
        highlighted_keywords: list[str],
    ) -> None:
        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=A4,
            leftMargin=15 * mm,
            rightMargin=15 * mm,
            topMargin=13 * mm,
            bottomMargin=13 * mm,
            title=f"CV - {profile.get('identity', {}).get('full_name', '')} - {application.company}",
        )

        styles = getSampleStyleSheet()
        navy = colors.HexColor("#0F172A")
        accent = colors.HexColor("#1D4ED8")
        slate = colors.HexColor("#475569")
        light_bg = colors.HexColor("#F1F5F9")

        name_style = ParagraphStyle(
            "Name", parent=styles["Heading1"], fontSize=18, leading=21, textColor=navy, spaceAfter=2
        )
        subtitle_style = ParagraphStyle(
            "Sub", parent=styles["Normal"], fontSize=10.5, leading=13, textColor=accent, fontName="Helvetica-Bold", spaceAfter=4
        )
        contact_style = ParagraphStyle(
            "Contact", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=slate, spaceAfter=6
        )
        section_style = ParagraphStyle(
            "Section",
            parent=styles["Heading2"],
            fontSize=10.5,
            leading=13,
            textColor=navy,
            fontName="Helvetica-Bold",
            spaceBefore=8,
            spaceAfter=3,
        )
        body_style = ParagraphStyle(
            "Body", parent=styles["Normal"], fontSize=8.8, leading=12, textColor=colors.HexColor("#1E293B")
        )
        item_title_style = ParagraphStyle(
            "ItemTitle", parent=body_style, fontName="Helvetica-Bold", textColor=navy, spaceBefore=3
        )
        bullet_style = ParagraphStyle(
            "Bullet", parent=body_style, leftIndent=10, firstLineIndent=-7, spaceBefore=1
        )

        identity = profile.get("identity", {})
        target = profile.get("target", {})
        story: list[Any] = []

        # Header
        story.append(Paragraph(escape(identity.get("full_name", "Candidat Ingénieur")), name_style))
        story.append(
            Paragraph(
                escape(
                    f"Candidat Alternance Ingénieur ({target.get('duration_months', '2-3 ans')} — {target.get('start_date', 'Septembre 2027')}) | {application.domain}"
                ),
                subtitle_style,
            )
        )
        contact_line = "  •  ".join(
            p
            for p in [
                identity.get("location", "Île-de-France"),
                identity.get("email", ""),
                identity.get("phone", ""),
                identity.get("github", ""),
            ]
            if p
        )
        story.append(Paragraph(escape(contact_line), contact_style))
        story.append(HRFlowable(width="100%", thickness=1.2, color=accent, spaceAfter=6))

        # Target banner
        banner_tbl = Table(
            [
                [
                    Paragraph(
                        f"<b>Cible :</b> {escape(application.title)} — <b>{escape(application.company)}</b> ({escape(application.city)} {escape(application.department_code)})<br/>"
                        f"<b>Mots-clés alignés :</b> {escape(', '.join(highlighted_keywords))}",
                        body_style,
                    )
                ]
            ],
            colWidths=[180 * mm],
        )
        banner_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), light_bg),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(banner_tbl)
        story.append(Spacer(1, 5))

        # Tailored Profile
        story.append(Paragraph("PROFIL & OBJECTIF ALTERNANCE", section_style))
        story.append(Paragraph(escape(tailored_summary), body_style))

        # Prioritized Technical Skills
        story.append(Paragraph("COMPÉTENCES TECHNIQUES CLÉS", section_style))
        skills_map = profile.get("skills", {})
        ordered_keys = DOMAIN_SKILL_PRIORITY.get(
            application.domain, list(skills_map.keys())
        )
        for key in ordered_keys:
            items = skills_map.get(key)
            if not items:
                continue
            label = SKILL_SECTION_LABELS.get(key, key)
            story.append(
                Paragraph(
                    f"<b>{escape(label)} :</b> {escape(' • '.join(items))}",
                    body_style,
                )
            )

        # Experiences (prioritized by matching domain tags)
        story.append(Paragraph("EXPÉRIENCES PROFESSIONNELLES", section_style))
        experiences = sorted(
            profile.get("experiences", []),
            key=lambda e: 0 if application.domain in e.get("tags", []) else 1,
        )
        for exp in experiences:
            header = f"{exp.get('role', '')} — {exp.get('company', '')} ({exp.get('period', '')})"
            story.append(Paragraph(escape(header), item_title_style))
            for hl in exp.get("highlights", []):
                story.append(Paragraph(f"• {escape(hl)}", bullet_style))

        # Technical Projects (prioritized by matching domain tags)
        story.append(Paragraph("PROJETS TECHNIQUES & INGÉNIERIE", section_style))
        projects = sorted(
            profile.get("projects", []),
            key=lambda p: 0 if application.domain in p.get("tags", []) else 1,
        )
        for proj in projects:
            story.append(Paragraph(escape(proj.get("name", "")), item_title_style))
            for hl in proj.get("highlights", []):
                story.append(Paragraph(f"• {escape(hl)}", bullet_style))

        # Education
        story.append(Paragraph("FORMATION", section_style))
        for edu in profile.get("education", []):
            story.append(
                Paragraph(
                    f"<b>{escape(edu.get('degree', ''))}</b> — {escape(edu.get('school', ''))} ({escape(edu.get('period', ''))})",
                    body_style,
                )
            )
            if edu.get("details"):
                story.append(Paragraph(escape(edu["details"]), contact_style))

        # Languages
        languages = profile.get("languages", [])
        if languages:
            story.append(Paragraph("LANGUES", section_style))
            story.append(Paragraph(escape("  |  ".join(languages)), body_style))

        doc.build(story)

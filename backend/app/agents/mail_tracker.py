"""
Agent_MailTracker: Secure Gmail API (OAuth2) inbox monitor, response classifier,
autonomous email sender with ATS PDF CV attachment (`gmail.send` scope),
anti-duplicate & daily-cap guardrails, and 14-day follow-up automation.
"""

from __future__ import annotations

import base64
import random
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings, load_master_profile
from app.database import Application, ApplicationStatus, log_agent_event
from app.llm import LocalLLMClient

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
]

ALREADY_SENT_STATUSES = {
    ApplicationStatus.POSTULE_AUTO.value,
    ApplicationStatus.ACCUSE_RECEPTION.value,
    ApplicationStatus.ENTRETIEN_POSITIF.value,
    ApplicationStatus.REFUS.value,
}


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    ascii_only = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


def _build_mime_email(
    to_email: str,
    subject: str,
    body: str,
    attachment_path: str | Path | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    if to_email:
        msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    if attachment_path:
        pdf_path = Path(attachment_path)
        if pdf_path.exists():
            msg.add_attachment(
                pdf_path.read_bytes(),
                maintype="application",
                subtype="pdf",
                filename=pdf_path.name,
            )
    return msg


@dataclass(frozen=True)
class EmailClassificationResult:
    status: str  # ACCUSE_RECEPTION | ENTRETIEN_POSITIF | REFUS | RELANCE_REQUISE | AUTRE
    summary: str
    confidence: float
    is_priority_alert: bool


class EmailResponseClassifier:
    """Classifies incoming recruitment emails into ENTRETIEN_POSITIF, REFUS, ACCUSE_RECEPTION, or AUTRE."""

    REFUSAL_PATTERNS = [
        r"ne\s+(?:pas\s+)?donner\s+suite",
        r"ne\s+pourrons\s+pas\s+donner\s+(?:une\s+)?suite\s+favorable",
        r"suite\s+favorable\s+a\s+votre\s+candidature.{0,40}pas",
        r"n['’]?avons\s+pas\s+retenu\s+votre\s+candidature",
        r"candidature\s+n['’]?a\s+pas\s+ete\s+retenue",
        r"profil\s+n['’]?a\s+pas\s+ete\s+retenu",
        r"au\s+regret\s+de\s+vous\s+informer",
        r"nous\s+regrettons\s+de\s+vous\s+informer",
        r"malheureusement.{0,60}(?:retenu|suite|candidature|poste)",
        r"poursuivre\s+avec\s+d['’]?autres\s+candidats",
        r"other\s+candidates\s+whose\s+(?:skills|experience|profiles)",
        r"will\s+not\s+be\s+moving\s+forward",
        r"not\s+selected\s+for\s+this\s+(?:role|position)",
        r"unfortunately.{0,60}(?:not|unable|move\s+forward|other\s+candidates)",
        r"poste\s+a\s+ete\s+pourvu",
        r"decision\s+negative",
    ]

    INTERVIEW_PATTERNS = [
        r"entretien\s+(?:rh|technique|telephonique|visio|en\s+visio|preliminaire|d['’]?embauche)",
        r"invitation\s+a\s+un\s+entretien",
        r"vous\s+(?:proposer|convier\s+a|inviter\s+a)\s+un\s+(?:entretien|echange|appel)",
        r"vos\s+disponibilites",
        r"creneaux\s+de\s+disponibilite",
        r"choisir\s+un\s+creneau",
        r"test\s+(?:technique|de\s+code|coding|cyber|codility|hackerrank|codingame|root-me)",
        r"etude\s+de\s+cas\s+technique",
        r"entretien\s+avec\s+(?:le\s+manager|l['’]?equipe|notre\s+equipe|le\s+responsable)",
        r"invite\s+you\s+to\s+an?\s+(?:interview|technical\s+interview|screen|call)",
        r"schedule\s+(?:an?\s+interview|a\s+call|a\s+technical\s+assessment)",
        r"coding\s+(?:challenge|test|assessment)",
        r"pleased\s+to\s+move\s+forward",
        r"votre\s+profil\s+a\s+retenu\s+toute\s+notre\s+attention",
        r"retenu\s+votre\s+candidature\s+pour\s+la\s+suite",
        r"calendly\.com",
    ]

    ACK_PATTERNS = [
        r"accuse\s+de\s+reception",
        r"bien\s+recu\s+votre\s+candidature",
        r"avons\s+bien\s+enregistre\s+votre\s+candidature",
        r"votre\s+candidature\s+(?:a\s+bien\s+ete\s+)?(?:enregistree|recue|transmise)",
        r"merci\s+(?:pour|de)\s+votre\s+candidature",
        r"application\s+(?:has\s+been\s+)?received",
        r"thank\s+you\s+for\s+applying",
        r"we\s+have\s+received\s+your\s+application",
        r"confirmation\s+de\s+(?:depot|candidature)",
        r"sera\s+etudiee\s+avec\s+(?:attention|soin)",
    ]

    def __init__(self, llm_client: LocalLLMClient | None = None, use_llm: bool = False) -> None:
        self.llm = llm_client
        self.use_llm = use_llm

    def classify(
        self,
        subject: str,
        body: str,
        sender: str = "",
    ) -> EmailClassificationResult:
        norm = _normalize(f"{subject} {body}")

        for pattern in self.REFUSAL_PATTERNS:
            if re.search(pattern, norm):
                return EmailClassificationResult(
                    status=ApplicationStatus.REFUS.value,
                    summary=self._summarize("REFUS", subject, body),
                    confidence=0.95,
                    is_priority_alert=False,
                )

        for pattern in self.INTERVIEW_PATTERNS:
            if re.search(pattern, norm):
                return EmailClassificationResult(
                    status=ApplicationStatus.ENTRETIEN_POSITIF.value,
                    summary=self._summarize("ENTRETIEN_POSITIF", subject, body),
                    confidence=0.94,
                    is_priority_alert=True,
                )

        for pattern in self.ACK_PATTERNS:
            if re.search(pattern, norm):
                return EmailClassificationResult(
                    status=ApplicationStatus.ACCUSE_RECEPTION.value,
                    summary=self._summarize("ACCUSE_RECEPTION", subject, body),
                    confidence=0.90,
                    is_priority_alert=False,
                )

        if self.use_llm and self.llm is not None and self.llm.is_available():
            ai_res = self._classify_with_ollama(subject, body, sender)
            if ai_res is not None:
                return ai_res

        return EmailClassificationResult(
            status="AUTRE",
            summary=f"Email non classé lié au recrutement : {subject[:100]}",
            confidence=0.4,
            is_priority_alert=False,
        )

    def _summarize(self, status: str, subject: str, body: str) -> str:
        clean_body = re.sub(r"\s+", " ", (body or "")).strip()
        snippet = clean_body[:150] + ("…" if len(clean_body) > 150 else "")
        if status == "ENTRETIEN_POSITIF":
            return f"Invitation entretien / test détectée ({subject[:65]}) — {snippet}"
        if status == "REFUS":
            return f"Réponse négative confirmée ({subject[:65]}) — {snippet}"
        if status == "ACCUSE_RECEPTION":
            return f"Accusé de réception enregistré ({subject[:65]}) — dossier en cours d'étude."
        return snippet or subject

    def _classify_with_ollama(
        self, subject: str, body: str, sender: str
    ) -> EmailClassificationResult | None:
        if self.llm is None:
            return None
        prompt = (
            "Classe cet email de recrutement dans UNE seule catégorie exacte : "
            "ENTRETIEN_POSITIF, ACCUSE_RECEPTION, REFUS, ou AUTRE.\n"
            "Réponds UNIQUEMENT en JSON : {\"status\": \"...\", \"summary\": \"résumé français en 1 phrase\"}.\n\n"
            f"Expéditeur : {sender}\nObjet : {subject}\nCorps : {body[:1200]}"
        )
        data = self.llm.generate_json(prompt=prompt, temperature=0.0)
        if not data:
            return None
        raw_status = str(data.get("status", "AUTRE")).upper()
        if raw_status not in {"ENTRETIEN_POSITIF", "ACCUSE_RECEPTION", "REFUS", "AUTRE"}:
            raw_status = "AUTRE"
        return EmailClassificationResult(
            status=raw_status,
            summary=str(data.get("summary") or subject)[:220],
            confidence=0.80,
            is_priority_alert=(raw_status == "ENTRETIEN_POSITIF"),
        )


def build_followup_draft_text(application: Application, candidate_name: str) -> tuple[str, str]:
    subject = f"Relance candidature Alternance 3 ans ESME — {application.title} ({candidate_name})"
    body = (
        f"Madame, Monsieur,\n\n"
        f"Étudiant en cycle ingénieur à l'ESME (École Spéciale de Mécanique et d'Électricité), "
        f"je me permets de revenir vers vous suite à ma candidature déposée il y a deux semaines pour le poste "
        f"« {application.title} » chez {application.company} (contrat d'alternance de 3 ans, rentrée septembre 2027).\n\n"
        f"Toujours très motivé à l'idée de rejoindre vos équipes en {application.domain}, je reste à votre entière "
        f"disposition pour tout complément d'information ou pour convenir d'un premier échange.\n\n"
        f"Bien cordialement,\n{candidate_name}"
    )
    return subject, body


class AgentMailTracker:
    """Monitors Gmail via OAuth2, classifies replies, sends application emails safely with PDF CV, and handles J+14 follow-ups."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)
        self.classifier = EmailResponseClassifier(llm_client=self.llm, use_llm=True)

    def has_gmail_credentials(self) -> bool:
        creds = self.settings.resolve_path(self.settings.gmail_credentials_path)
        token = self.settings.resolve_path(self.settings.gmail_token_path)
        return creds.exists() or token.exists()

    def _get_gmail_service(self) -> Any | None:
        creds_path = self.settings.resolve_path(self.settings.gmail_credentials_path)
        token_path = self.settings.resolve_path(self.settings.gmail_token_path)
        if not creds_path.exists() and not token_path.exists():
            return None

        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError:
            return None

        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), GMAIL_SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            elif creds_path.exists():
                flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), GMAIL_SCOPES)
                creds = flow.run_local_server(port=0)
            else:
                return None
            token_path.write_text(creds.to_json(), encoding="utf-8")

        return build("gmail", "v1", credentials=creds)

    def _fetch_gmail_messages(self, service: Any, max_results: int = 35) -> list[dict[str, str]]:
        query = (
            "newer_than:30d (candidature OR alternance OR apprentissage OR entretien OR "
            "application OR interview OR recrutement)"
        )
        res = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
        messages: list[dict[str, str]] = []
        for item in res.get("messages", []):
            full = service.users().messages().get(userId="me", id=item["id"], format="full").execute()
            headers = {h["name"].lower(): h["value"] for h in full.get("payload", {}).get("headers", [])}
            snippet = full.get("snippet", "")
            body = self._extract_body(full.get("payload", {})) or snippet
            messages.append(
                {
                    "id": item["id"],
                    "sender": headers.get("from", ""),
                    "subject": headers.get("subject", ""),
                    "body": body,
                }
            )
        return messages

    def _extract_body(self, payload: dict[str, Any]) -> str:
        if payload.get("body", {}).get("data"):
            try:
                return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="ignore")
            except Exception:
                return ""
        for part in payload.get("parts", []):
            if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
                try:
                    return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="ignore")
                except Exception:
                    continue
        return ""

    def _create_gmail_draft(
        self,
        service: Any,
        to_email: str,
        subject: str,
        body: str,
        attachment_path: str | Path | None = None,
    ) -> str | None:
        if service is None:
            return None
        try:
            msg = _build_mime_email(to_email, subject, body, attachment_path)
            encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            draft = (
                service.users()
                .drafts()
                .create(userId="me", body={"message": {"raw": encoded}})
                .execute()
            )
            return draft.get("id")
        except Exception:
            return None

    def count_emails_sent_today(self, db: Session) -> int:
        start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        count = db.execute(
            select(func.count(Application.id)).where(
                Application.gmail_message_id.is_not(None),
                Application.sent_email_at >= start_of_day,
            )
        ).scalar_one()
        return int(count or 0)

    def has_already_sent_to_company(self, db: Session, application: Application) -> bool:
        """Anti-duplicate guardrail: verify no application/email was already sent for this company/offer."""
        if application.gmail_message_id:
            return True
        norm_target = _normalize(application.company)
        existing_sent = db.execute(
            select(Application).where(
                (Application.gmail_message_id.is_not(None))
                | (Application.status.in_(ALREADY_SENT_STATUSES))
            )
        ).scalars().all()
        for row in existing_sent:
            if row.id == application.id and row.gmail_message_id is None and row.status not in ALREADY_SENT_STATUSES:
                continue
            if _normalize(row.company) == norm_target:
                return True
        return False

    def send_application_email(
        self,
        db: Session,
        application: Application,
        to_email: str,
        subject: str,
        body: str,
        attachment_path: str | Path | None = None,
        service: Any | None = None,
        enforce_delay: bool = True,
    ) -> dict[str, Any]:
        """
        Send a real email with PDF CV attachment via Gmail API (`users().messages().send()`)
        when `AUTO_SEND_EMAILS=true`, protected by:
          1. Anti-duplicate company/offer check in `applications.db`.
          2. Daily cap (`MAX_DAILY_EMAILS`, default 20).
          3. Randomized anti-spam delay (`EMAIL_MIN_DELAY_SECONDS`..`EMAIL_MAX_DELAY_SECONDS`).
        Falls back to creating a Gmail draft if `AUTO_SEND_EMAILS=false` or `to_email` is empty.
        """
        gmail_svc = service if service is not None else self._get_gmail_service()
        application.followup_draft_body = f"À : {to_email or '(portail / destinataire à préciser)'}\nObjet : {subject}\n\n{body}"

        # 1. Anti-duplicate guardrail
        if self.has_already_sent_to_company(db, application):
            log_agent_event(
                db,
                "Agent_MailTracker",
                f"[ANTI-DOUBLON] Envoi bloqué pour {application.company} : une candidature a déjà été envoyée.",
                level="WARN",
            )
            return {"sent": False, "reason": "duplicate_blocked", "gmail_message_id": None}

        # 2. If AUTO_SEND_EMAILS is disabled or no recipient email -> create draft only
        if not self.settings.auto_send_emails or not (to_email or "").strip():
            draft_id = self._create_gmail_draft(
                gmail_svc,
                to_email=to_email or "",
                subject=subject,
                body=body,
                attachment_path=attachment_path,
            )
            application.followup_draft_id = draft_id
            db.commit()
            db.refresh(application)
            return {
                "sent": False,
                "reason": "draft_only" if not self.settings.auto_send_emails else "missing_recipient_email",
                "draft_id": draft_id,
                "gmail_message_id": None,
            }

        # 3. Daily cap guardrail
        sent_today = self.count_emails_sent_today(db)
        if sent_today >= self.settings.max_daily_emails:
            log_agent_event(
                db,
                "Agent_MailTracker",
                f"[PLAFOND QUOTIDIEN] Limite MAX_DAILY_EMAILS={self.settings.max_daily_emails} atteinte — envoi reporté pour {application.company}.",
                level="WARN",
            )
            return {"sent": False, "reason": "daily_limit_reached", "gmail_message_id": None}

        if gmail_svc is None:
            log_agent_event(
                db,
                "Agent_MailTracker",
                f"[GMAIL NON CONNECTÉ] Impossible d'envoyer l'email pour {application.company} (vérifiez credentials.json / token.json avec le scope gmail.send).",
                level="WARN",
            )
            return {"sent": False, "reason": "gmail_not_connected", "gmail_message_id": None}

        # 4. Anti-spam randomized pacing between consecutive emails
        if enforce_delay and sent_today > 0 and self.settings.email_max_delay_seconds > 0:
            low = max(0, self.settings.email_min_delay_seconds)
            high = max(low, self.settings.email_max_delay_seconds)
            if high > 0:
                time.sleep(random.uniform(low, high))

        # 5. Send real MIME email with PDF CV attachment via Gmail API
        try:
            msg = _build_mime_email(to_email.strip(), subject, body, attachment_path)
            encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            sent_resp = (
                gmail_svc.users()
                .messages()
                .send(userId="me", body={"raw": encoded})
                .execute()
            )
            msg_id = str(sent_resp.get("id") or "")
            now = datetime.now(timezone.utc)
            application.gmail_message_id = msg_id or f"sent-{application.id}"
            application.sent_email_at = now
            application.applied_at = now
            application.status = ApplicationStatus.POSTULE_AUTO.value
            application.action_required_reason = None
            application.last_email_subject = subject[:290]
            application.last_email_summary = f"Email envoyé automatiquement à {to_email} (ID Gmail : {application.gmail_message_id})."
            db.commit()
            db.refresh(application)

            log_agent_event(
                db,
                "Agent_MailTracker",
                f"[EMAIL ENVOYÉ AUTO] Candidature + CV PDF envoyés à {to_email} pour {application.company} (gmail_message_id={application.gmail_message_id}).",
                level="SUCCESS",
            )
            return {
                "sent": True,
                "reason": "sent",
                "gmail_message_id": application.gmail_message_id,
            }
        except Exception as exc:
            log_agent_event(
                db,
                "Agent_MailTracker",
                f"[ERREUR ENVOI GMAIL] {application.company} ({to_email}) : {str(exc)[:180]}",
                level="ERROR",
            )
            return {"sent": False, "reason": f"send_error: {exc}", "gmail_message_id": None}

    def sync(
        self,
        db: Session,
        incoming_emails: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Synchronize real Gmail OAuth2 replies (zero mock emails) and flag 14-day follow-ups."""
        apps = db.execute(select(Application)).scalars().all()
        service = self._get_gmail_service() if incoming_emails is None else None

        if incoming_emails is not None:
            emails = incoming_emails
        elif service is not None:
            emails = self._fetch_gmail_messages(service)
        else:
            emails = []
            log_agent_event(
                db,
                "Agent_MailTracker",
                "API Gmail OAuth2 non configurée (credentials.json absent à la racine) — aucun email simulé.",
                level="WARN",
            )

        if emails:
            log_agent_event(
                db,
                "Agent_MailTracker",
                f"Analyse de {len(emails)} email(s) reçu(s) via Gmail OAuth2.",
            )

        positive_ids: list[int] = []
        refused_ids: list[int] = []
        ack_ids: list[int] = []
        followup_ids: list[int] = []
        now = datetime.now(timezone.utc)

        for msg in emails:
            sender = msg.get("sender", "")
            subject = msg.get("subject", "")
            body = msg.get("body", "")
            matched_app = self._match_application(apps, sender, subject, body)
            if matched_app is None:
                continue

            result = self.classifier.classify(subject=subject, body=body, sender=sender)
            if result.status == "AUTRE":
                continue

            matched_app.status = result.status
            matched_app.last_email_at = now
            matched_app.last_email_subject = subject[:290]
            matched_app.last_email_summary = result.summary
            matched_app.priority_alert = result.is_priority_alert
            db.commit()
            db.refresh(matched_app)

            if result.status == ApplicationStatus.ENTRETIEN_POSITIF.value:
                positive_ids.append(matched_app.id)
                log_agent_event(
                    db,
                    "Agent_MailTracker",
                    f"[ALERTE ENTRETIEN POSITIF] {matched_app.company} — {result.summary}",
                    level="SUCCESS",
                )
            elif result.status == ApplicationStatus.REFUS.value:
                refused_ids.append(matched_app.id)
                log_agent_event(
                    db,
                    "Agent_MailTracker",
                    f"[REFUS] {matched_app.company} — {result.summary}",
                    level="WARN",
                )
            elif result.status == ApplicationStatus.ACCUSE_RECEPTION.value:
                ack_ids.append(matched_app.id)
                log_agent_event(
                    db,
                    "Agent_MailTracker",
                    f"[ACCUSÉ RÉCEPTION] {matched_app.company} — {result.summary}",
                    level="INFO",
                )

        # Check 14-day silence rule -> RELANCE_REQUISE + Gmail follow-up draft
        profile = load_master_profile(self.settings)
        candidate_name = profile.get("identity", {}).get("full_name", "Candidat Ingénieur ESME")
        threshold = now - timedelta(days=self.settings.gmail_followup_days)

        for app in apps:
            if app.status not in (
                ApplicationStatus.POSTULE_AUTO.value,
                ApplicationStatus.ACCUSE_RECEPTION.value,
            ):
                continue
            if app.applied_at is None:
                continue
            applied_dt = (
                app.applied_at.replace(tzinfo=timezone.utc)
                if app.applied_at.tzinfo is None
                else app.applied_at
            )
            if applied_dt <= threshold:
                draft_subject, draft_body = build_followup_draft_text(app, candidate_name)
                draft_id = self._create_gmail_draft(
                    service,
                    to_email="",
                    subject=draft_subject,
                    body=draft_body,
                    attachment_path=app.cv_pdf_path,
                )
                app.status = ApplicationStatus.RELANCE_REQUISE.value
                app.followup_draft_id = draft_id or f"local-draft-{app.id}"
                app.followup_draft_body = f"Objet : {draft_subject}\n\n{draft_body}"
                app.last_email_summary = (
                    f"Aucune réponse après {self.settings.gmail_followup_days} jours — relance préparée."
                )
                db.commit()
                followup_ids.append(app.id)
                log_agent_event(
                    db,
                    "Agent_MailTracker",
                    f"[RELANCE REQUISE] {app.company} (> {self.settings.gmail_followup_days}j sans réponse) — relance créée.",
                    level="WARN",
                )

        return {
            "emails_processed": len(emails),
            "positive_ids": positive_ids,
            "refused_ids": refused_ids,
            "ack_ids": ack_ids,
            "followup_ids": followup_ids,
            "gmail_connected": service is not None,
        }

    def _match_application(
        self,
        applications: list[Application],
        sender: str,
        subject: str,
        body: str,
    ) -> Application | None:
        haystack = _normalize(f"{sender} {subject} {body}")
        for app in applications:
            comp = _normalize(app.company)
            primary_token = comp.split("(")[0].strip()
            tokens = [primary_token]
            first_word = primary_token.split()[0] if primary_token else ""
            if len(first_word) >= 3:
                tokens.append(first_word)
            for tok in tokens:
                if tok and re.search(rf"\b{re.escape(tok)}\b", haystack):
                    return app
        return None

"""
Agent_Applier: Live Playwright ATS form filler using a local persistent Chromium context
(`user_data_dir="./browser_profile"`, gitignored) with strict Security & Compliance handoff.

SECURITY & COMPLIANCE GUARANTEES:
- ZERO plaintext passwords in code or .env: reuses cookies from the user's manual one-time login
  in `./browser_profile/` (via `scripts/login_session.py` or dashboard login button).
- Never solves, bypasses, or automates CAPTCHAs, 2FA/OTP challenges, or password-protected account creation.
- Whenever a portal requires login/account creation, 2FA, or presents a CAPTCHA, immediately pauses
  in `ACTION_REQUIRED` so the user can complete the final step manually.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings, get_settings, load_master_profile
from app.database import Application, ApplicationStatus, log_agent_event

ATS_SELECTORS: dict[str, dict[str, str]] = {
    "greenhouse": {
        "first_name": "#first_name, input[name='job_application[first_name]']",
        "last_name": "#last_name, input[name='job_application[last_name]']",
        "email": "#email, input[name='job_application[email]']",
        "phone": "#phone, input[name='job_application[phone]']",
        "resume_upload": "input[type='file'][name*='resume'], input[type='file']#resume",
        "cover_letter": "textarea[name*='cover_letter'], textarea#cover_letter_text",
        "submit": "#submit_app, button[type='submit']",
    },
    "lever": {
        "full_name": "input[name='name']",
        "email": "input[name='email']",
        "phone": "input[name='phone']",
        "resume_upload": "input[type='file'][name='resume']",
        "cover_letter": "textarea[name='comments']",
        "submit": "button.postings-btn[type='submit']",
    },
    "smartrecruiters": {
        "first_name": "input[name='firstName'], input[data-test='first-name']",
        "last_name": "input[name='lastName'], input[data-test='last-name']",
        "email": "input[name='email'], input[data-test='email']",
        "phone": "input[name='phoneNumber'], input[data-test='phone']",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea[name='message'], textarea[data-test='hiring-manager-message']",
        "submit": "button[data-test='submit-application']",
    },
    "workday": {
        "first_name": "input[data-automation-id='legalNameSection_firstName']",
        "last_name": "input[data-automation-id='legalNameSection_lastName']",
        "email": "input[data-automation-id='email']",
        "phone": "input[data-automation-id='phone-number']",
        "resume_upload": "input[data-automation-id='file-upload-input-ref']",
        "submit": "button[data-automation-id='bottom-navigation-next-button']",
    },
    "wttj": {
        "first_name": "input[name='firstname']",
        "last_name": "input[name='lastname']",
        "email": "input[name='email']",
        "phone": "input[name='phone']",
        "resume_upload": "input[type='file'][name='resume']",
        "cover_letter": "textarea[name='cover_letter']",
        "submit": "button[type='submit']",
    },
    "hellowork": {
        "first_name": "input[name='firstName'], input[id*='firstname' i]",
        "last_name": "input[name='lastName'], input[id*='lastname' i]",
        "email": "input[type='email'], input[name='email']",
        "phone": "input[type='tel'], input[name*='phone' i]",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea[name*='message' i], textarea[name*='motivation' i], textarea",
        "submit": "button[type='submit']",
    },
    "indeed": {
        "full_name": "input[name='applicant.name'], input[id*='name' i]",
        "email": "input[type='email'], input[name='applicant.email']",
        "phone": "input[type='tel'], input[name='applicant.phoneNumber']",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea",
        "submit": "button[type='submit']",
    },
    "generic": {
        "first_name": "input[name*='first' i], input[name*='prenom' i], input[autocomplete='given-name']",
        "last_name": "input[name*='last' i], input[name*='nom' i], input[autocomplete='family-name']",
        "full_name": "input[name='name'], input[autocomplete='name']",
        "email": "input[type='email'], input[name*='mail' i]",
        "phone": "input[type='tel'], input[name*='phone' i], input[name*='tel' i]",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea",
        "submit": "button[type='submit']",
    },
}

COMPLIANCE_GUARD_MARKERS = [
    (
        "CAPTCHA détecté",
        ["recaptcha", "hcaptcha", "turnstile", "g-recaptcha", "captcha", "verify you are human"],
    ),
    (
        "Validation 2FA / OTP requise",
        ["two-factor", "2fa", "verification code", "code de vérification", "authenticator"],
    ),
    (
        "Création de compte / connexion requise",
        [
            "create account",
            "créer un compte",
            "create a password",
            "mot de passe",
            "sign in to apply",
            "se connecter pour postuler",
        ],
    ),
]


def detect_compliance_gate(page_html: str) -> str | None:
    """Return a human-readable reason if the page contains a CAPTCHA, 2FA, or account-creation gate."""
    lower = (page_html or "").lower()
    for reason, markers in COMPLIANCE_GUARD_MARKERS:
        if any(marker in lower for marker in markers):
            return reason
    return None


class AgentApplier:
    """Automates ATS applications with Playwright persistent local profile and strict compliance stops."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def browser_profile_path(self) -> Path:
        path = self.settings.resolve_path(self.settings.browser_profile_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def has_persistent_session(self) -> bool:
        path = self.settings.resolve_path(self.settings.browser_profile_dir)
        return path.exists() and any(path.iterdir())

    def apply(
        self,
        db: Session,
        application: Application,
        force_visible_browser: bool = False,
    ) -> dict[str, Any]:
        """Run live Playwright form pre-fill using persistent `./browser_profile` cookies."""
        profile = load_master_profile(self.settings)
        return self._apply_with_playwright(
            db=db,
            application=application,
            profile=profile,
            force_visible_browser=force_visible_browser,
        )

    def _apply_with_playwright(
        self,
        db: Session,
        application: Application,
        profile: dict[str, Any],
        force_visible_browser: bool = False,
    ) -> dict[str, Any]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return self._mark_action_required(
                db,
                application,
                "Playwright n'est pas installé (`playwright install chromium`).",
            )

        ats = (application.ats_type or "generic").lower()
        selectors = ATS_SELECTORS.get(ats, ATS_SELECTORS["generic"])
        identity = profile.get("identity", {})
        headless = False if force_visible_browser else self.settings.playwright_headless
        user_data_dir = str(self.browser_profile_path)

        try:
            with sync_playwright() as pw:
                # Persistent context reuses cookies from local browser_profile/ (no passwords in code!)
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    headless=headless,
                    locale="fr-FR",
                )
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(application.offer_url, wait_until="domcontentloaded", timeout=25000)

                html = page.content()
                gate_reason = detect_compliance_gate(html)

                # Pre-fill standard candidate identity & documents safely
                self._safe_fill(page, selectors.get("first_name"), identity.get("first_name", ""))
                self._safe_fill(page, selectors.get("last_name"), identity.get("last_name", ""))
                self._safe_fill(page, selectors.get("full_name"), identity.get("full_name", ""))
                self._safe_fill(page, selectors.get("email"), identity.get("email", ""))
                self._safe_fill(page, selectors.get("phone"), identity.get("phone", ""))
                self._safe_fill(page, selectors.get("cover_letter"), application.cover_letter or "")

                if application.cv_pdf_path and Path(application.cv_pdf_path).exists():
                    upload_sel = selectors.get("resume_upload")
                    if upload_sel:
                        try:
                            locator = page.locator(upload_sel).first
                            if locator.count() > 0:
                                locator.set_input_files(application.cv_pdf_path)
                        except Exception:
                            pass

                # Strict compliance gate: never bypass CAPTCHA / 2FA / login wall
                if gate_reason or not self.settings.playwright_auto_submit:
                    final_reason = (
                        f"{gate_reason} — Session persistante utilisée, validation humaine requise en 1 clic."
                        if gate_reason
                        else "Mode validation humaine actif (PLAYWRIGHT_AUTO_SUBMIT=false) — formulaire pré-rempli, prêt à confirmer."
                    )
                    context.close()
                    return self._mark_action_required(db, application, final_reason)

                submit_sel = selectors.get("submit")
                if submit_sel and page.locator(submit_sel).count() > 0:
                    page.locator(submit_sel).first.click()
                    page.wait_for_timeout(2000)

                context.close()
                application.status = ApplicationStatus.POSTULE_AUTO.value
                application.action_required_reason = None
                application.applied_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(application)

                log_agent_event(
                    db,
                    "Agent_Applier",
                    f"[POSTULÉ AUTO] Candidature soumise via profil persistant Playwright pour {application.company}.",
                    level="SUCCESS",
                )
                return {"application_id": application.id, "status": application.status}
        except Exception as exc:
            return self._mark_action_required(
                db,
                application,
                f"Validation manuelle requise sur le portail ({str(exc)[:130]}).",
            )

    def _safe_fill(self, page: Any, selector: str | None, value: str) -> None:
        if not selector or not value:
            return
        try:
            locator = page.locator(selector).first
            if locator.count() > 0:
                locator.fill(value)
        except Exception:
            pass

    def _mark_action_required(
        self, db: Session, application: Application, reason: str
    ) -> dict[str, Any]:
        application.status = ApplicationStatus.ACTION_REQUIRED.value
        application.action_required_reason = reason
        if application.applied_at is None:
            application.applied_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(application)
        log_agent_event(
            db,
            "Agent_Applier",
            f"[ACTION_REQUIRED] {application.company} — {reason}",
            level="WARN",
        )
        return {"application_id": application.id, "status": application.status, "reason": reason}

"""
Agent_Applier: Compliant Playwright ATS form filler using a local persistent Chromium context
(`user_data_dir="./browser_profile"`, gitignored).

DESIGN & COMPLIANCE:
- Eliminates false positives from passive/invisible reCAPTCHA v3 script tags by checking for
  genuinely active, visible challenge widgets (`iframe` bframe / hCaptcha / Turnstile / login walls).
- Never solves, computes, or bypasses real CAPTCHAs or anti-bot challenges, and never spoofs
  browser automation properties.
- When no real CAPTCHA/2FA/login wall blocks the form and `PLAYWRIGHT_AUTO_SUBMIT=true`, fills
  identity, school (ESME), availability (Alternance 3 ans — Septembre 2027), uploads the ATS PDF CV,
  clicks submit, and marks `POSTULE_AUTO`.
- If a portal is genuinely gated by a real CAPTCHA/login wall and an official recruiting email is
  configured with `AUTO_SEND_EMAILS=true`, falls back cleanly to sending the application + PDF CV
  via the official Gmail API (`Agent_MailTracker`). Otherwise pauses in `ACTION_REQUIRED`.
"""

from __future__ import annotations

import re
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
        "school": "input[name*='school' i], input[aria-label*='school' i], input[aria-label*='école' i]",
        "resume_upload": "input[type='file'][name*='resume'], input[type='file']#resume",
        "cover_letter": "textarea[name*='cover_letter'], textarea#cover_letter_text",
        "submit": "#submit_app, button[type='submit'], input[type='submit']",
    },
    "lever": {
        "full_name": "input[name='name']",
        "email": "input[name='email']",
        "phone": "input[name='phone']",
        "school": "input[name*='org' i], input[name*='school' i]",
        "resume_upload": "input[type='file'][name='resume']",
        "cover_letter": "textarea[name='comments']",
        "submit": "button.postings-btn[type='submit'], button[type='submit']",
    },
    "smartrecruiters": {
        "first_name": "input[name='firstName'], input[data-test='first-name']",
        "last_name": "input[name='lastName'], input[data-test='last-name']",
        "email": "input[name='email'], input[data-test='email']",
        "phone": "input[name='phoneNumber'], input[data-test='phone']",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea[name='message'], textarea[data-test='hiring-manager-message']",
        "submit": "button[data-test='submit-application'], button[type='submit']",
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
        "open_apply": "button:has-text('Postuler'), a:has-text('Postuler')",
        "first_name": "input[name='firstName'], input[id*='firstname' i]",
        "last_name": "input[name='lastName'], input[id*='lastname' i]",
        "email": "input[type='email'], input[name='email']",
        "phone": "input[type='tel'], input[name*='phone' i]",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea[name*='message' i], textarea[name*='motivation' i], textarea",
        "submit": "button:has-text('Envoyer ma candidature'), button:has-text('Valider ma candidature'), button[type='submit']",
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
        "school": "input[name*='school' i], input[name*='ecole' i]",
        "resume_upload": "input[type='file']",
        "cover_letter": "textarea",
        "submit": (
            "button[type='submit'], input[type='submit'], "
            "button:has-text('Postuler'), button:has-text('Envoyer'), "
            "button:has-text('Submit Application'), button:has-text('Submit')"
        ),
    },
}

# Active visible challenge selectors checked in Playwright DOM (avoids passive reCAPTCHA v3 false positives!)
VISIBLE_CAPTCHA_SELECTORS: list[tuple[str, str]] = [
    ("Challenge reCAPTCHA actif affiché", "iframe[src*='recaptcha/api2/bframe'], iframe[title*='recaptcha challenge' i]"),
    ("Challenge hCaptcha actif affiché", "iframe[src*='hcaptcha.com/captcha'], iframe[data-hcaptcha-response]"),
    ("Challenge Cloudflare Turnstile actif affiché", "iframe[src*='challenges.cloudflare.com']"),
    ("Challenge FriendlyCaptcha actif affiché", ".frc-captcha"),
]

# Static HTML patterns matching ONLY genuinely interactive/blocking challenges (NOT passive reCAPTCHA v3 <script> tags!)
ACTIVE_HTML_GATE_PATTERNS: list[tuple[str, list[str]]] = [
    (
        "Challenge CAPTCHA actif détecté",
        [
            r"<iframe[^>]+recaptcha/api2/bframe",
            r"<iframe[^>]+hcaptcha\.com",
            r"<iframe[^>]+challenges\.cloudflare\.com",
            r"class=[\"'][^\"']*\bfrc-captcha\b",
            r"class=[\"'][^\"']*\bg-recaptcha\b(?![^>]*data-size=[\"']invisible[\"'])",
            r"verify\s+you\s+are\s+human",
        ],
    ),
    (
        "Validation 2FA / OTP requise",
        [
            r"two[\s-]factor\s+authentication",
            r"enter\s+your\s+(?:2fa|verification)\s+code",
            r"code\s+de\s+v[ée]rification\s+(?:sms|2fa|envoy[ée])",
            r"authenticator\s+app",
        ],
    ),
    (
        "Création de compte / connexion requise",
        [
            r"<(?:button|a|h1|h2)[^>]*>\s*(?:cr[ée]er\s+un\s+compte|create\s+(?:an?\s+)?account|sign\s+in\s+to\s+apply|se\s+connecter\s+pour\s+postuler)",
            r"type=[\"']password[\"'][^>]*required",
        ],
    ),
]


def detect_compliance_gate(page_html: str) -> str | None:
    """
    Detect genuinely blocking CAPTCHA widgets, 2FA prompts, or mandatory account-creation walls
    in HTML while ignoring passive/invisible reCAPTCHA v3 script tags or privacy-policy mentions.
    """
    if not page_html:
        return None
    # Strip <script> and <style> blocks so passive reCAPTCHA v3 script URLs / JS strings never false-positive
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", "", page_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", "", cleaned, flags=re.IGNORECASE | re.DOTALL)

    for reason, patterns in ACTIVE_HTML_GATE_PATTERNS:
        for pat in patterns:
            if re.search(pat, cleaned, flags=re.IGNORECASE):
                return reason
    return None


def _detect_visible_gate_in_page(page: Any) -> str | None:
    """Check Playwright DOM for actually visible CAPTCHA challenge iframes or mandatory login inputs."""
    for reason, selector in VISIBLE_CAPTCHA_SELECTORS:
        try:
            loc = page.locator(selector).first
            if loc.count() > 0 and loc.is_visible():
                return reason
        except Exception:
            continue

    try:
        pwd = page.locator("input[type='password']").first
        if pwd.count() > 0 and pwd.is_visible():
            return "Connexion / création de compte avec mot de passe requise"
    except Exception:
        pass

    return None


def extract_recruiting_email(text: str) -> str | None:
    """Extract an explicit recruiting/HR email address from an offer description if present."""
    if not text:
        return None
    matches = re.findall(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b", text)
    for email in matches:
        low = email.lower()
        if any(skip in low for skip in ("no-reply", "noreply", "example.com", "privacy", "dpo@")):
            continue
        return email
    return None


class AgentApplier:
    """Automates compliant ATS form submission using persistent `./browser_profile` + Gmail fallback."""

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
        fallback_email: str | None = None,
    ) -> dict[str, Any]:
        """Run live Playwright form fill & submission (with Gmail email fallback if portal is gated)."""
        profile = load_master_profile(self.settings)
        return self._apply_with_playwright(
            db=db,
            application=application,
            profile=profile,
            force_visible_browser=force_visible_browser,
            fallback_email=fallback_email,
        )

    def _try_gmail_fallback(
        self,
        db: Session,
        application: Application,
        gate_reason: str,
        fallback_email: str | None = None,
    ) -> dict[str, Any] | None:
        """If a portal is genuinely blocked and a direct recruiting email exists, submit via Gmail API."""
        if not self.settings.auto_send_emails:
            return None
        target_email = fallback_email or extract_recruiting_email(application.description)
        if not target_email:
            return None

        from app.agents.mail_tracker import AgentMailTracker

        tracker = AgentMailTracker(settings=self.settings)
        profile = load_master_profile(self.settings)
        full_name = profile.get("identity", {}).get("full_name", "Candidat Ingénieur ESME")
        subject = (
            f"Candidature Alternance 3 ans (Rentrée Sept. 2027 — ESME) — "
            f"{application.title} ({full_name})"
        )
        send_res = tracker.send_application_email(
            db=db,
            application=application,
            to_email=target_email,
            subject=subject,
            body=application.cover_letter or "",
            attachment_path=application.cv_pdf_path,
        )
        if send_res.get("sent"):
            log_agent_event(
                db,
                "Agent_Applier",
                f"[BASCULE GMAIL AUTO] Portail bloqué ({gate_reason}) -> candidature + CV PDF envoyés directement à {target_email} pour {application.company}.",
                level="SUCCESS",
            )
            return {
                "application_id": application.id,
                "status": application.status,
                "channel": "gmail_fallback",
                "gmail_message_id": send_res.get("gmail_message_id"),
            }
        return None

    def _apply_with_playwright(
        self,
        db: Session,
        application: Application,
        profile: dict[str, Any],
        force_visible_browser: bool = False,
        fallback_email: str | None = None,
    ) -> dict[str, Any]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            fb = self._try_gmail_fallback(db, application, "Playwright absent", fallback_email)
            if fb:
                return fb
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
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    headless=headless,
                    locale="fr-FR",
                    viewport={"width": 1366, "height": 860},
                )
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(application.offer_url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(1200)

                # For 2-step portals like HelloWork, click the initial "Postuler" trigger to reveal the form
                open_apply_sel = selectors.get("open_apply")
                if open_apply_sel:
                    try:
                        trigger = page.locator(open_apply_sel).first
                        if trigger.count() > 0 and trigger.is_visible():
                            trigger.click()
                            page.wait_for_timeout(1500)
                    except Exception:
                        pass

                # Fill standard candidate identity, ESME academic profile & documents
                self._safe_fill(page, selectors.get("first_name"), identity.get("first_name", ""))
                self._safe_fill(page, selectors.get("last_name"), identity.get("last_name", ""))
                self._safe_fill(page, selectors.get("full_name"), identity.get("full_name", ""))
                self._safe_fill(page, selectors.get("email"), identity.get("email", ""))
                self._safe_fill(page, selectors.get("phone"), identity.get("phone", ""))
                self._safe_fill(page, selectors.get("school"), self.settings.academic_school_full)
                self._safe_fill(page, selectors.get("cover_letter"), application.cover_letter or "")
                self._fill_dynamic_controls(page, identity)

                cv_uploaded = False
                if application.cv_pdf_path and Path(application.cv_pdf_path).exists():
                    upload_sel = selectors.get("resume_upload")
                    if upload_sel:
                        try:
                            locator = page.locator(upload_sel).first
                            if locator.count() > 0:
                                locator.set_input_files(application.cv_pdf_path)
                                cv_uploaded = True
                        except Exception:
                            pass

                # Check ONLY for genuinely visible/active CAPTCHA, 2FA, or mandatory password login gates
                gate_reason = _detect_visible_gate_in_page(page) or detect_compliance_gate(page.content())
                if gate_reason:
                    context.close()
                    fb = self._try_gmail_fallback(db, application, gate_reason, fallback_email)
                    if fb:
                        return fb
                    return self._mark_action_required(
                        db,
                        application,
                        f"{gate_reason} — validation manuelle requise sur le portail (aucun contournement CAPTCHA).",
                    )

                # Autonomous submission when PLAYWRIGHT_AUTO_SUBMIT=true and submit button is visible
                submit_sel = selectors.get("submit")
                submitted = False
                screenshot_path: Path | None = None
                if self.settings.playwright_auto_submit and submit_sel:
                    try:
                        btn = page.locator(submit_sel).first
                        if btn.count() > 0 and btn.is_visible() and btn.is_enabled():
                            btn.click()
                            page.wait_for_timeout(2500)
                            # Re-check if clicking submit triggered a real active CAPTCHA challenge
                            post_gate = _detect_visible_gate_in_page(page)
                            if post_gate:
                                context.close()
                                fb = self._try_gmail_fallback(db, application, post_gate, fallback_email)
                                if fb:
                                    return fb
                                return self._mark_action_required(
                                    db,
                                    application,
                                    f"{post_gate} après soumission — validation manuelle requise.",
                                )
                            submitted = True
                            screenshot_path = self._capture_confirmation_screenshot(page, application)
                    except Exception:
                        submitted = False

                context.close()

                if submitted:
                    application.status = ApplicationStatus.POSTULE_AUTO.value
                    application.action_required_reason = None
                    application.applied_at = datetime.now(timezone.utc)
                    if screenshot_path:
                        application.confirmation_screenshot_path = str(screenshot_path)
                    db.commit()
                    db.refresh(application)

                    log_agent_event(
                        db,
                        "Agent_Applier",
                        f"[POSTULÉ AUTO] Formulaire soumis automatiquement pour {application.company} (CV uploadé={cv_uploaded}, capture={'OUI' if screenshot_path else 'NON'}).",
                        level="SUCCESS",
                    )
                    return {
                        "application_id": application.id,
                        "status": application.status,
                        "confirmation_screenshot": str(screenshot_path) if screenshot_path else None,
                    }

                # No submit button found on landing page -> try Gmail fallback or flag manual portal step
                fb = self._try_gmail_fallback(
                    db, application, "Bouton de soumission directe non détecté sur cette page", fallback_email
                )
                if fb:
                    return fb
                return self._mark_action_required(
                    db,
                    application,
                    "Formulaire multi-étapes ou bouton de soumission absent sur la page d'accueil — ouvrez le portail pour finaliser.",
                )
        except Exception as exc:
            fb = self._try_gmail_fallback(db, application, str(exc)[:100], fallback_email)
            if fb:
                return fb
            return self._mark_action_required(
                db,
                application,
                f"Validation manuelle requise sur le portail ({str(exc)[:130]}).",
            )

    def _fill_dynamic_controls(self, page: Any, identity: dict[str, Any]) -> None:
        """Dynamically fill common optional ATS fields: LinkedIn, GitHub, city, France dropdowns, RGPD checkboxes."""
        extra_inputs = [
            ("input[name*='linkedin' i], input[aria-label*='linkedin' i]", identity.get("linkedin", "")),
            ("input[name*='github' i], input[aria-label*='github' i]", identity.get("github", "")),
            ("input[name*='city' i], input[name*='ville' i], input[name*='location' i]", "Île-de-France"),
            ("input[name*='availability' i], input[name*='disponibil' i]", "Septembre 2027 — Alternance 3 ans"),
        ]
        for sel, val in extra_inputs:
            self._safe_fill(page, sel, val)

        # Select 'France' on visible country dropdowns if present
        try:
            selects = page.locator("select")
            for idx in range(min(selects.count(), 8)):
                sel_loc = selects.nth(idx)
                if not sel_loc.is_visible():
                    continue
                opts_text = sel_loc.inner_text().lower()
                if "france" in opts_text:
                    try:
                        sel_loc.select_option(label="France")
                    except Exception:
                        pass
        except Exception:
            pass

        # Check visible required RGPD / privacy consent checkboxes
        try:
            boxes = page.locator("input[type='checkbox'][required]")
            for idx in range(min(boxes.count(), 4)):
                cb = boxes.nth(idx)
                if cb.is_visible() and not cb.is_checked():
                    cb.check()
        except Exception:
            pass

    def _capture_confirmation_screenshot(self, page: Any, application: Application) -> Path | None:
        """Save a confirmation screenshot under output/confirmations/ (strictly gitignored)."""
        try:
            conf_dir = self.settings.resolve_path(self.settings.confirmations_dir)
            conf_dir.mkdir(parents=True, exist_ok=True)
            safe_comp = re.sub(r"[^a-zA-Z0-9]+", "_", application.company or "offre").strip("_")[:30]
            out_path = conf_dir / f"confirm_{safe_comp}_{application.id}.png"
            page.screenshot(path=str(out_path), full_page=False)
            return out_path
        except Exception:
            return None

    def _safe_fill(self, page: Any, selector: str | None, value: str) -> None:
        if not selector or not value:
            return
        try:
            locator = page.locator(selector).first
            if locator.count() > 0 and locator.is_visible():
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

"""
Agent_ContactFinder: Multi-step OSINT contact discovery, corporate email pattern inference,
and DNS/MX verification agent for Île-de-France IT & HR decision makers.

STRICT RGPD & ANTI-BOUNCE GUARANTEES:
- Strictly rejects ALL personal/consumer webmail addresses (@gmail.com, @outlook.com, @yahoo.fr, etc.).
- Stores ONLY corporate-domain professional contacts in SQLite `discovered_contacts`.
- Prioritizes per company:
    1. Nominative HR / Campus Manager (VERIFIED / LIKELY_PATTERN)
    2. Nominative IT Manager — Cloud / Cyber / Data / SI (VERIFIED / LIKELY_PATTERN)
    3. Verified dedicated Generic HR inbox (GENERIC_HR)
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import DiscoveredContact, log_agent_event
from app.services.cv_parser import normalize_text
from app.services.email_enricher import (
    enrich_via_apollo_api,
    enrich_via_hunter_api,
    generate_candidate_email,
    infer_domain_pattern,
)
from app.services.email_verifier import (
    compute_priority_rank,
    resolve_mx_records,
    verify_corporate_email,
)
from app.services.osint_search import (
    PublicCrawlResult,
    RawDiscoveredPerson,
    crawl_public_company_pages,
    extract_company_domain,
    is_generic_hr_email,
    is_personal_email,
    search_public_decision_makers,
)


class AgentContactFinder:
    """Discovers, enriches, verifies, and ranks corporate HR & IT Manager contacts in SQLite."""

    def __init__(
        self,
        settings: Settings | None = None,
        mx_checker=resolve_mx_records,
        crawler=crawl_public_company_pages,
        searcher=search_public_decision_makers,
    ) -> None:
        self.settings = settings or get_settings()
        self.mx_checker = mx_checker
        self.crawler = crawler
        self.searcher = searcher

    def _load_target_companies(self) -> list[dict[str, Any]]:
        path = self.settings.resolve_path(self.settings.target_companies_idf_path)
        if not path.exists():
            return []
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []

    def get_best_contact_for_company(
        self,
        db: Session,
        company_name: str,
        min_confidence: int | None = None,
    ) -> DiscoveredContact | None:
        """Return highest-priority discovered contact for `company_name` (lowest priority_rank, highest confidence)."""
        threshold = self.settings.min_email_confidence if min_confidence is None else min_confidence
        norm_target = normalize_text(company_name)
        rows = db.execute(
            select(DiscoveredContact).order_by(
                DiscoveredContact.priority_rank.asc(),
                DiscoveredContact.confidence_score.desc(),
                DiscoveredContact.id.asc(),
            )
        ).scalars().all()
        matching = [
            r
            for r in rows
            if normalize_text(r.company_name) == norm_target
            or norm_target.split("(")[0].strip() in normalize_text(r.company_name)
        ]
        eligible = [r for r in matching if r.confidence_score >= threshold]
        if eligible:
            return eligible[0]
        return matching[0] if matching else None

    def find_contacts_for_company(
        self,
        db: Session,
        company_name: str,
        website_url: str = "",
        explicit_domain: str = "",
        max_contacts: int = 5,
        enable_delay: bool = True,
    ) -> dict[str, Any]:
        """Run full OSINT + pattern inference + DNS MX verification pipeline for a single company."""
        domain = (explicit_domain or "").strip().lower() or extract_company_domain(company_name, website_url)
        if is_personal_email(f"probe@{domain}"):
            log_agent_event(
                db,
                "Agent_ContactFinder",
                f"[REJET RGPD] Domaine personnel interdit ignoré pour {company_name} : {domain}",
                level="WARN",
            )
            return {
                "company": company_name,
                "domain": domain,
                "saved_count": 0,
                "verified_count": 0,
                "contacts": [],
            }

        log_agent_event(
            db,
            "Agent_ContactFinder",
            f"Recherche OSINT lancée pour {company_name} (domaine pro : {domain}).",
        )

        # Step 1: Crawl public company pages (/carrieres, /recrutement, /contact, /mentions-legales, /presse)
        crawl: PublicCrawlResult = self.crawler(domain=domain, base_url=website_url)
        sample_nominative = [e for e, _ in crawl.nominative_emails]

        # Step 2: Optional Hunter.io & Apollo.io API enrichment (only if keys set in .env)
        hunter_data = enrich_via_hunter_api(domain, settings=self.settings)
        apollo_people = enrich_via_apollo_api(domain, settings=self.settings)

        pattern, pattern_confirmed = infer_domain_pattern(sample_nominative, domain)
        if hunter_data and hunter_data.get("pattern"):
            pattern = hunter_data["pattern"]
            pattern_confirmed = True

        # Step 3: Public DuckDuckGo OSINT search for IDF HR/Campus Managers & IT Managers
        osint_people: list[RawDiscoveredPerson] = self.searcher(
            company=company_name,
            domain=domain,
            max_results=max_contacts,
            enable_delay=enable_delay,
        )

        # Collect candidate records as (email, full_name, role, dept_target, linkedin, source_url, evidence)
        candidates: list[tuple[str, str, str, str, str | None, str | None, str]] = []

        # 3a. Published generic HR boxes from company pages (e.g. alternance@, campus@, recrutement@)
        for email, src_url in crawl.generic_hr_emails:
            candidates.append(
                (email, "Équipe Recrutement / Alternance", "Boîte Recrutement Officielle", "RH / Campus", None, src_url, "public_page")
            )

        # 3b. Published nominative corporate emails from company pages
        for email, src_url in crawl.nominative_emails[:3]:
            inferred_name = email.split("@")[0].replace(".", " ").replace("-", " ").title()
            candidates.append(
                (email, inferred_name, "Contact Entreprise (page publique)", "RH / Campus", None, src_url, "public_page")
            )

        # 3c. Optional Hunter / Apollo API verified contacts
        if hunter_data:
            for item in hunter_data.get("emails", []):
                dept = "Manager IT" if any(k in normalize_text(item["role"]) for k in ("cloud", "cyber", "rssi", "dsi", "data", "infra", "engineering")) else "RH / Campus"
                candidates.append(
                    (
                        item["email"],
                        item["full_name"] or "Contact Recrutement",
                        item["role"],
                        dept,
                        item.get("linkedin_url"),
                        f"https://hunter.io/domain-search/{domain}",
                        "api_verified",
                    )
                )
        for item in apollo_people:
            dept = "Manager IT" if any(k in normalize_text(item["role"]) for k in ("cloud", "cyber", "rssi", "dsi", "data", "infra", "engineering")) else "RH / Campus"
            candidates.append(
                (
                    item["email"],
                    item["full_name"] or "Contact Recrutement",
                    item["role"],
                    dept,
                    item.get("linkedin_url"),
                    "https://apollo.io",
                    "api_verified",
                )
            )

        # 3d. OSINT public people -> match direct public email or generate corporate pattern email
        for person in osint_people:
            if person.found_email:
                candidates.append(
                    (
                        person.found_email,
                        person.full_name or "Équipe Recrutement",
                        person.role,
                        person.department_target,
                        person.linkedin_url,
                        person.source_url,
                        "public_page",
                    )
                )
            elif person.full_name:
                gen = generate_candidate_email(person.full_name, domain, pattern=pattern)
                if gen:
                    ev = "confirmed_pattern" if pattern_confirmed else "inferred"
                    candidates.append(
                        (
                            gen,
                            person.full_name,
                            person.role,
                            person.department_target,
                            person.linkedin_url,
                            person.source_url,
                            ev,
                        )
                    )

        # Step 4: Verify every candidate via DNS MX + RGPD corporate-only rule & persist deduplicated
        saved_contacts: list[dict[str, Any]] = []
        seen_emails: set[str] = set()

        for email, full_name, role, dept_target, linkedin_url, source_url, evidence in candidates:
            low_email = (email or "").strip().lower()
            if not low_email or low_email in seen_emails:
                continue
            if is_personal_email(low_email):
                continue
            seen_emails.add(low_email)

            ver = verify_corporate_email(low_email, evidence=evidence, mx_checker=self.mx_checker)
            if not ver.is_valid_syntax or not ver.is_corporate:
                continue

            prio = compute_priority_rank(
                department_target=dept_target,
                verification_status=ver.verification_status,
                is_generic=is_generic_hr_email(low_email),
            )

            existing = db.execute(
                select(DiscoveredContact).where(DiscoveredContact.email == low_email)
            ).scalar_one_or_none()

            if existing is not None:
                # Upgrade confidence if newly verified higher
                if ver.confidence_score > existing.confidence_score:
                    existing.confidence_score = ver.confidence_score
                    existing.verification_status = ver.verification_status
                    existing.priority_rank = prio
                    db.commit()
                    db.refresh(existing)
                saved_contacts.append(existing.to_dict())
                continue

            row = DiscoveredContact(
                company_name=company_name,
                domain=domain,
                full_name=full_name[:195],
                role=role[:195],
                department_target=dept_target[:115],
                email=low_email,
                linkedin_url=linkedin_url[:495] if linkedin_url else None,
                source_url=source_url[:495] if source_url else None,
                confidence_score=ver.confidence_score,
                verification_status=ver.verification_status,
                priority_rank=prio,
                used_for_application=False,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            saved_contacts.append(row.to_dict())

        # Sort returned contacts by priority rank & confidence
        saved_contacts.sort(key=lambda c: (c["priority_rank"], -c["confidence_score"]))
        verified_cnt = sum(1 for c in saved_contacts if c["confidence_score"] >= self.settings.min_email_confidence)

        log_agent_event(
            db,
            "Agent_ContactFinder",
            f"OSINT terminé pour {company_name} ({domain}) : {len(saved_contacts)} contact(s) pro trouvé(s), dont {verified_cnt} fiable(s) >= {self.settings.min_email_confidence}%.",
            level="SUCCESS" if verified_cnt > 0 else "INFO",
        )
        return {
            "company": company_name,
            "domain": domain,
            "pattern_detected": pattern,
            "pattern_confirmed": pattern_confirmed,
            "saved_count": len(saved_contacts),
            "verified_count": verified_cnt,
            "contacts": saved_contacts,
        }

    def run_batch(
        self,
        db: Session,
        company_name: str | None = None,
        explicit_domain: str = "",
        max_companies: int = 5,
        enable_delay: bool = True,
    ) -> dict[str, Any]:
        """Run contact discovery for one specific company OR a batch from `data/target_companies_idf.json`."""
        if company_name and company_name.strip():
            res = self.find_contacts_for_company(
                db=db,
                company_name=company_name.strip(),
                explicit_domain=explicit_domain,
                enable_delay=enable_delay,
            )
            return {
                "companies_scanned": 1,
                "total_contacts_found": res["saved_count"],
                "total_verified": res["verified_count"],
                "results": [res],
            }

        targets = self._load_target_companies()
        # Prioritize companies that don't yet have any discovered contacts
        existing_companies = {
            normalize_text(c)
            for c in db.execute(select(DiscoveredContact.company_name)).scalars().all()
        }
        prioritized = [
            t for t in targets if normalize_text(t.get("company", "")) not in existing_companies
        ] + [
            t for t in targets if normalize_text(t.get("company", "")) in existing_companies
        ]

        results: list[dict[str, Any]] = []
        total_found = 0
        total_verified = 0
        for target in prioritized[:max_companies]:
            comp = (target.get("company") or "").strip()
            if not comp:
                continue
            res = self.find_contacts_for_company(
                db=db,
                company_name=comp,
                website_url=str(target.get("spontaneous_url") or ""),
                enable_delay=enable_delay,
            )
            results.append(res)
            total_found += res["saved_count"]
            total_verified += res["verified_count"]

        return {
            "companies_scanned": len(results),
            "total_contacts_found": total_found,
            "total_verified": total_verified,
            "results": results,
        }

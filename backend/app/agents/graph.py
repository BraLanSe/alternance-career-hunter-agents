"""LangGraph multi-agent orchestrator wiring all specialized agents in live production mode."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.applier import AgentApplier
from app.agents.coach import AgentCoach
from app.agents.contact_finder import AgentContactFinder
from app.agents.mail_tracker import AgentMailTracker
from app.agents.scout import AgentScout, RawJobOffer
from app.agents.spontaneous import AgentSpontaneous
from app.agents.state import HuntWorkflowState, MailSyncWorkflowState
from app.agents.tailor import AgentTailor
from app.config import Settings, get_settings
from app.database import Application, ApplicationStatus
from app.llm import LocalLLMClient

try:
    from langgraph.graph import END, START, StateGraph

    LANGGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover
    LANGGRAPH_AVAILABLE = False


class CareerHunterOrchestrator:
    """
    Orchestrates the production multi-agent pipelines around applications.db:
      1. Live Hunt Pipeline: Agent_Scout -> Agent_Tailor (ATS + fact_check_cv) -> Agent_Applier
      2. Spontaneous Pipeline: Agent_Spontaneous (target_companies_idf.json -> ATS CV -> Portal/Gmail)
      3. Mail Sync Pipeline: Agent_MailTracker (Gmail OAuth2) -> Agent_Coach (on ENTRETIEN_POSITIF)
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.llm = LocalLLMClient(self.settings)
        self.scout = AgentScout(settings=self.settings, llm_client=self.llm)
        self.tailor = AgentTailor(settings=self.settings, llm_client=self.llm)
        self.applier = AgentApplier(settings=self.settings)
        self.mail_tracker = AgentMailTracker(settings=self.settings, llm_client=self.llm)
        self.coach = AgentCoach(settings=self.settings, llm_client=self.llm)
        self.contact_finder = AgentContactFinder(settings=self.settings)
        self.spontaneous = AgentSpontaneous(
            settings=self.settings,
            llm_client=self.llm,
            tailor=self.tailor,
            applier=self.applier,
            mail_tracker=self.mail_tracker,
            contact_finder=self.contact_finder,
        )

    def run_hunt_pipeline(
        self,
        db: Session,
        raw_offers: list[RawJobOffer] | None = None,
        run_applier: bool = True,
    ) -> dict[str, Any]:
        """Run Agent_Scout (live) -> Agent_Tailor (ATS anti-hallucination) -> Agent_Applier."""

        def node_scout(state: HuntWorkflowState) -> HuntWorkflowState:
            res = self.scout.run(db, raw_offers=raw_offers)
            return {
                **state,
                "discovered_ids": res["discovered_ids"],
                "rejected_count": res["rejected_count"],
                "rejected_reasons": res["rejected"],
                "summary": {"scout": res},
            }

        def node_tailor(state: HuntWorkflowState) -> HuntWorkflowState:
            pending = db.execute(
                select(Application).where(Application.status == ApplicationStatus.DISCOVERED.value)
            ).scalars().all()
            tailored_ids: list[int] = []
            for app in pending:
                self.tailor.tailor_application(db, app)
                tailored_ids.append(app.id)
            summary = dict(state.get("summary") or {})
            summary["tailor"] = {"tailored_count": len(tailored_ids), "tailored_ids": tailored_ids}
            return {**state, "tailored_ids": tailored_ids, "summary": summary}

        def node_applier(state: HuntWorkflowState) -> HuntWorkflowState:
            if not run_applier:
                summary = dict(state.get("summary") or {})
                summary["applier"] = {
                    "applied_auto_count": 0,
                    "action_required_count": 0,
                    "skipped": True,
                }
                return {**state, "applied_ids": [], "action_required_ids": [], "summary": summary}

            ready = db.execute(
                select(Application).where(Application.status == ApplicationStatus.TAILORED.value)
            ).scalars().all()
            applied_ids: list[int] = []
            action_required_ids: list[int] = []
            for app in ready:
                res = self.applier.apply(db, app)
                if res["status"] == ApplicationStatus.POSTULE_AUTO.value:
                    applied_ids.append(app.id)
                elif res["status"] == ApplicationStatus.ACTION_REQUIRED.value:
                    action_required_ids.append(app.id)
            summary = dict(state.get("summary") or {})
            summary["applier"] = {
                "applied_auto_count": len(applied_ids),
                "action_required_count": len(action_required_ids),
                "applied_ids": applied_ids,
                "action_required_ids": action_required_ids,
            }
            return {
                **state,
                "applied_ids": applied_ids,
                "action_required_ids": action_required_ids,
                "summary": summary,
            }

        initial_state: HuntWorkflowState = {"mode": "live", "errors": []}

        if LANGGRAPH_AVAILABLE:
            builder = StateGraph(HuntWorkflowState)
            builder.add_node("scout", node_scout)
            builder.add_node("tailor", node_tailor)
            builder.add_node("applier", node_applier)
            builder.add_edge(START, "scout")
            builder.add_edge("scout", "tailor")
            builder.add_edge("tailor", "applier")
            builder.add_edge("applier", END)
            graph = builder.compile()
            final_state = graph.invoke(initial_state)
        else:  # pragma: no cover
            st = node_scout(initial_state)
            st = node_tailor(st)
            final_state = node_applier(st)

        return dict(final_state.get("summary") or {})

    def run_contact_discovery(
        self,
        db: Session,
        company_name: str | None = None,
        explicit_domain: str = "",
        max_companies: int = 5,
    ) -> dict[str, Any]:
        return self.contact_finder.run_batch(
            db=db,
            company_name=company_name,
            explicit_domain=explicit_domain,
            max_companies=max_companies,
        )

    def run_spontaneous_pipeline(
        self,
        db: Session,
        max_companies: int = 5,
        company_names: list[str] | None = None,
        discover_contacts: bool = False,
        submit_via_playwright: bool = False,
        create_gmail_drafts: bool = True,
    ) -> dict[str, Any]:
        """Run LangGraph ContactFinder (optional) -> Spontaneous pipeline."""
        if LANGGRAPH_AVAILABLE and discover_contacts:
            from typing import TypedDict

            class _SpontState(TypedDict, total=False):
                discovery: dict[str, Any]
                spontaneous: dict[str, Any]

            def node_discover(state: _SpontState) -> _SpontState:
                d_res = self.contact_finder.run_batch(
                    db=db,
                    company_name=company_names[0] if company_names and len(company_names) == 1 else None,
                    max_companies=max_companies,
                )
                return {**state, "discovery": d_res}

            def node_spontaneous(state: _SpontState) -> _SpontState:
                s_res = self.spontaneous.run(
                    db,
                    max_companies=max_companies,
                    company_names=company_names,
                    discover_contacts=False,
                    submit_via_playwright=submit_via_playwright,
                    create_gmail_drafts=create_gmail_drafts,
                )
                return {**state, "spontaneous": s_res}

            builder = StateGraph(_SpontState)
            builder.add_node("contact_finder", node_discover)
            builder.add_node("spontaneous", node_spontaneous)
            builder.add_edge(START, "contact_finder")
            builder.add_edge("contact_finder", "spontaneous")
            builder.add_edge("spontaneous", END)
            final = builder.compile().invoke({})
            return dict(final.get("spontaneous") or {})

        return self.spontaneous.run(
            db,
            max_companies=max_companies,
            company_names=company_names,
            discover_contacts=discover_contacts,
            submit_via_playwright=submit_via_playwright,
            create_gmail_drafts=create_gmail_drafts,
        )

    def run_mail_sync_pipeline(
        self,
        db: Session,
        incoming_emails: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Run Agent_MailTracker (Gmail OAuth2) -> Agent_Coach (triggered on ENTRETIEN_POSITIF)."""

        def node_mail_tracker(state: MailSyncWorkflowState) -> MailSyncWorkflowState:
            res = self.mail_tracker.sync(db, incoming_emails=incoming_emails)
            return {
                **state,
                "emails_processed": res["emails_processed"],
                "positive_ids": res["positive_ids"],
                "refused_ids": res["refused_ids"],
                "ack_ids": res["ack_ids"],
                "followup_ids": res["followup_ids"],
                "summary": {"mail_tracker": res},
            }

        def node_coach(state: MailSyncWorkflowState) -> MailSyncWorkflowState:
            positives = db.execute(
                select(Application).where(
                    Application.status == ApplicationStatus.ENTRETIEN_POSITIF.value,
                    Application.interview_prep_json.is_(None),
                )
            ).scalars().all()
            coached_ids: list[int] = []
            for app in positives:
                self.coach.generate_prep(db, app)
                coached_ids.append(app.id)
            summary = dict(state.get("summary") or {})
            summary["coach"] = {"coached_count": len(coached_ids), "coached_ids": coached_ids}
            return {**state, "coached_ids": coached_ids, "summary": summary}

        initial_state: MailSyncWorkflowState = {"mode": "live", "errors": []}

        if LANGGRAPH_AVAILABLE:
            builder = StateGraph(MailSyncWorkflowState)
            builder.add_node("mail_tracker", node_mail_tracker)
            builder.add_node("coach", node_coach)
            builder.add_edge(START, "mail_tracker")
            builder.add_edge("mail_tracker", "coach")
            builder.add_edge("coach", END)
            graph = builder.compile()
            final_state = graph.invoke(initial_state)
        else:  # pragma: no cover
            st = node_mail_tracker(initial_state)
            final_state = node_coach(st)

        return dict(final_state.get("summary") or {})

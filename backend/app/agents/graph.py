"""LangGraph multi-agent orchestrator wiring the 5 specialized agents together."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.applier import AgentApplier
from app.agents.coach import AgentCoach
from app.agents.mail_tracker import AgentMailTracker
from app.agents.scout import AgentScout
from app.agents.state import HuntWorkflowState, MailSyncWorkflowState
from app.agents.tailor import AgentTailor
from app.config import Settings, get_settings
from app.database import Application, ApplicationStatus
from app.llm import LocalLLMClient

try:
    from langgraph.graph import END, START, StateGraph

    LANGGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover - graceful fallback if langgraph is absent
    LANGGRAPH_AVAILABLE = False


class CareerHunterOrchestrator:
    """
    Orchestrates two multi-agent LangGraph pipelines around applications.db:
      1. Hunt Pipeline: Agent_Scout -> Agent_Tailor -> Agent_Applier
      2. Mail Sync Pipeline: Agent_MailTracker -> Agent_Coach (triggered on ENTRETIEN_POSITIF)
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.llm = LocalLLMClient(self.settings)
        self.scout = AgentScout(settings=self.settings, llm_client=self.llm)
        self.tailor = AgentTailor(settings=self.settings, llm_client=self.llm)
        self.applier = AgentApplier(settings=self.settings)
        self.mail_tracker = AgentMailTracker(settings=self.settings, llm_client=self.llm)
        self.coach = AgentCoach(settings=self.settings, llm_client=self.llm)

    def run_hunt_pipeline(self, db: Session, mode: str | None = None) -> dict[str, Any]:
        """Run Agent_Scout -> Agent_Tailor -> Agent_Applier as a LangGraph StateGraph."""
        effective_mode = mode or self.settings.app_mode

        def node_scout(state: HuntWorkflowState) -> HuntWorkflowState:
            res = self.scout.run(db, mode=state.get("mode"))
            return {
                **state,
                "discovered_ids": res["discovered_ids"],
                "rejected_count": res["rejected_count"],
                "rejected_reasons": res["rejected"],
                "summary": {"scout": res},
            }

        def node_tailor(state: HuntWorkflowState) -> HuntWorkflowState:
            # Tailor newly discovered applications AND any previously discovered untailored rows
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
            ready = db.execute(
                select(Application).where(Application.status == ApplicationStatus.TAILORED.value)
            ).scalars().all()
            applied_ids: list[int] = []
            action_required_ids: list[int] = []
            for app in ready:
                res = self.applier.apply(db, app, mode=state.get("mode"))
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

        initial_state: HuntWorkflowState = {"mode": effective_mode, "errors": []}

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

    def run_mail_sync_pipeline(
        self,
        db: Session,
        incoming_emails: list[dict[str, str]] | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        """Run Agent_MailTracker -> Agent_Coach (automatically triggered for ENTRETIEN_POSITIF)."""
        effective_mode = mode or self.settings.app_mode

        def node_mail_tracker(state: MailSyncWorkflowState) -> MailSyncWorkflowState:
            res = self.mail_tracker.sync(
                db, incoming_emails=incoming_emails, mode=state.get("mode")
            )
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
            # Generate interview prep for every ENTRETIEN_POSITIF application that doesn't have one yet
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

        initial_state: MailSyncWorkflowState = {"mode": effective_mode, "errors": []}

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

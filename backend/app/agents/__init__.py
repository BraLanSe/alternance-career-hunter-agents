"""Multi-agent package exposing the 5 specialized agents and LangGraph orchestrator."""

from app.agents.applier import AgentApplier
from app.agents.coach import AgentCoach
from app.agents.mail_tracker import AgentMailTracker, EmailClassificationResult, EmailResponseClassifier
from app.agents.scout import AgentScout, RawJobOffer, estimate_alternance_salary
from app.agents.tailor import AgentTailor

__all__ = [
    "AgentApplier",
    "AgentCoach",
    "AgentMailTracker",
    "AgentScout",
    "AgentTailor",
    "EmailClassificationResult",
    "EmailResponseClassifier",
    "RawJobOffer",
    "estimate_alternance_salary",
]

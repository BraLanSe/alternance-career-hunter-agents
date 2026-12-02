"""Multi-agent package exposing the 6 specialized agents and LangGraph orchestrator."""

from app.agents.applier import AgentApplier
from app.agents.coach import AgentCoach
from app.agents.contact_finder import AgentContactFinder
from app.agents.mail_tracker import AgentMailTracker, EmailClassificationResult, EmailResponseClassifier
from app.agents.scout import AgentScout, RawJobOffer, estimate_alternance_salary
from app.agents.spontaneous import AgentSpontaneous
from app.agents.tailor import AgentTailor

__all__ = [
    "AgentApplier",
    "AgentCoach",
    "AgentContactFinder",
    "AgentMailTracker",
    "AgentScout",
    "AgentSpontaneous",
    "AgentTailor",
    "EmailClassificationResult",
    "EmailResponseClassifier",
    "RawJobOffer",
    "estimate_alternance_salary",
]

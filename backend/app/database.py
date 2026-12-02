"""SQLite persistence layer (applications.db) using SQLAlchemy 2.0 — empty by default."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Generator

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import get_settings


class ApplicationStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    TAILORED = "TAILORED"
    POSTULE_AUTO = "POSTULE_AUTO"
    ACTION_REQUIRED = "ACTION_REQUIRED"
    ACCUSE_RECEPTION = "ACCUSE_RECEPTION"
    ENTRETIEN_POSITIF = "ENTRETIEN_POSITIF"
    REFUS = "REFUS"
    RELANCE_REQUISE = "RELANCE_REQUISE"


class ApplicationType(str, Enum):
    OFFRE = "OFFRE"
    SPONTANEE = "SPONTANEE"


class Base(DeclarativeBase):
    pass


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    application_type: Mapped[str] = mapped_column(
        String(20), default=ApplicationType.OFFRE.value, index=True
    )
    company: Mapped[str] = mapped_column(String(200), index=True)
    company_badge: Mapped[str] = mapped_column(String(100), default="Client Final / Grand Groupe")
    sector: Mapped[str] = mapped_column(String(120), default="Industrie & Tech")
    title: Mapped[str] = mapped_column(String(300))
    domain: Mapped[str] = mapped_column(String(120), index=True)

    city: Mapped[str] = mapped_column(String(120))
    department_code: Mapped[str] = mapped_column(String(4), index=True)
    department_name: Mapped[str] = mapped_column(String(80))

    salary_monthly_gross: Mapped[float] = mapped_column(Float, default=1450.0)
    salary_annual_gross: Mapped[float] = mapped_column(Float, default=17400.0)
    salary_is_estimated: Mapped[bool] = mapped_column(Boolean, default=True)
    salary_note: Mapped[str] = mapped_column(String(255), default="")

    source_portal: Mapped[str] = mapped_column(String(80), default="Direct")
    ats_type: Mapped[str] = mapped_column(String(60), default="workday")
    offer_url: Mapped[str] = mapped_column(String(1000))
    description: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[str] = mapped_column(
        String(40), default=ApplicationStatus.DISCOVERED.value, index=True
    )
    action_required_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

    cv_pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cover_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    ats_match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fact_check_passed: Mapped[bool] = mapped_column(Boolean, default=True)
    match_score: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    match_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    contract_duration: Mapped[str | None] = mapped_column(String(80), nullable=True)
    start_date_detected: Mapped[str | None] = mapped_column(String(80), nullable=True)
    confirmation_screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_email_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_email_subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_email_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    gmail_message_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    sent_email_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    contact_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_role: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    followup_draft_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    followup_draft_body: Mapped[str | None] = mapped_column(Text, nullable=True)

    interview_prep_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority_alert: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict[str, Any]:
        prep_data = None
        if self.interview_prep_json:
            try:
                prep_data = json.loads(self.interview_prep_json)
            except json.JSONDecodeError:
                prep_data = None
        return {
            "id": self.id,
            "external_id": self.external_id,
            "application_type": self.application_type or ApplicationType.OFFRE.value,
            "company": self.company,
            "company_badge": self.company_badge,
            "sector": self.sector,
            "title": self.title,
            "domain": self.domain,
            "city": self.city,
            "department_code": self.department_code,
            "department_name": self.department_name,
            "salary_monthly_gross": round(self.salary_monthly_gross, 0),
            "salary_annual_gross": round(self.salary_annual_gross, 0),
            "salary_is_estimated": self.salary_is_estimated,
            "salary_note": self.salary_note,
            "source_portal": self.source_portal,
            "ats_type": self.ats_type,
            "offer_url": self.offer_url,
            "description": self.description,
            "status": self.status,
            "action_required_reason": self.action_required_reason,
            "cv_pdf_path": self.cv_pdf_path,
            "has_cv": bool(self.cv_pdf_path and Path(self.cv_pdf_path).exists()),
            "cover_letter": self.cover_letter,
            "ats_match_score": self.ats_match_score,
            "fact_check_passed": self.fact_check_passed,
            "match_score": self.match_score,
            "match_reason": self.match_reason,
            "contract_duration": self.contract_duration,
            "start_date_detected": self.start_date_detected,
            "confirmation_screenshot_path": self.confirmation_screenshot_path,
            "has_confirmation_screenshot": bool(
                self.confirmation_screenshot_path and Path(self.confirmation_screenshot_path).exists()
            ),
            "applied_at": self.applied_at.isoformat() if self.applied_at else None,
            "last_email_at": self.last_email_at.isoformat() if self.last_email_at else None,
            "last_email_subject": self.last_email_subject,
            "last_email_summary": self.last_email_summary,
            "gmail_message_id": self.gmail_message_id,
            "sent_email_at": self.sent_email_at.isoformat() if self.sent_email_at else None,
            "contact_name": self.contact_name,
            "contact_role": self.contact_role,
            "contact_email": self.contact_email,
            "followup_draft_id": self.followup_draft_id,
            "followup_draft_body": self.followup_draft_body,
            "interview_prep": prep_data,
            "has_interview_prep": prep_data is not None,
            "priority_alert": self.priority_alert,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class DiscoveredContact(Base):
    __tablename__ = "discovered_contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(200), index=True)
    domain: Mapped[str] = mapped_column(String(200), index=True)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(200), default="")
    department_target: Mapped[str] = mapped_column(String(120), default="RH / Campus")
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confidence_score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    verification_status: Mapped[str] = mapped_column(String(40), default="UNVERIFIED", index=True)
    priority_rank: Mapped[int] = mapped_column(Integer, default=3, index=True)
    used_for_application: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "company_name": self.company_name,
            "domain": self.domain,
            "full_name": self.full_name,
            "role": self.role,
            "department_target": self.department_target,
            "email": self.email,
            "linkedin_url": self.linkedin_url,
            "source_url": self.source_url,
            "confidence_score": self.confidence_score,
            "verification_status": self.verification_status,
            "priority_rank": self.priority_rank,
            "used_for_application": self.used_for_application,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AgentLog(Base):
    __tablename__ = "agent_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_name: Mapped[str] = mapped_column(String(80), index=True)
    level: Mapped[str] = mapped_column(String(20), default="INFO")
    message: Mapped[str] = mapped_column(Text)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )

    def to_dict(self) -> dict[str, Any]:
        details = None
        if self.details_json:
            try:
                details = json.loads(self.details_json)
            except json.JSONDecodeError:
                details = None
        return {
            "id": self.id,
            "agent_name": self.agent_name,
            "level": self.level,
            "message": self.message,
            "details": details,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


_engine = None
_SessionLocal = None


def _ensure_schema_columns(engine: Any) -> None:
    """Safely add newly introduced columns on existing local SQLite databases without losing data."""
    inspector = inspect(engine)
    if "applications" not in inspector.get_table_names():
        return
    existing_cols = {c["name"] for c in inspector.get_columns("applications")}
    migrations = [
        ("application_type", "VARCHAR(20) DEFAULT 'OFFRE'"),
        ("ats_match_score", "INTEGER"),
        ("fact_check_passed", "BOOLEAN DEFAULT 1"),
        ("gmail_message_id", "VARCHAR(120)"),
        ("sent_email_at", "DATETIME"),
        ("match_score", "INTEGER"),
        ("match_reason", "TEXT"),
        ("contract_duration", "VARCHAR(80)"),
        ("start_date_detected", "VARCHAR(80)"),
        ("confirmation_screenshot_path", "VARCHAR(500)"),
        ("contact_name", "VARCHAR(200)"),
        ("contact_role", "VARCHAR(200)"),
        ("contact_email", "VARCHAR(255)"),
    ]
    with engine.begin() as conn:
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(text(f"ALTER TABLE applications ADD COLUMN {col_name} {col_def}"))


def init_db(db_path: str | Path | None = None) -> sessionmaker[Session]:
    global _engine, _SessionLocal
    cfg = get_settings()
    resolved = Path(db_path) if db_path else cfg.resolve_path(cfg.database_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{resolved.as_posix()}"
    _engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=_engine)
    _ensure_schema_columns(_engine)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)
    return _SessionLocal


def get_session_factory() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        return init_db()
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def log_agent_event(
    db: Session,
    agent_name: str,
    message: str,
    level: str = "INFO",
    details: dict[str, Any] | None = None,
) -> AgentLog:
    entry = AgentLog(
        agent_name=agent_name,
        level=level,
        message=message,
        details_json=json.dumps(details, ensure_ascii=False) if details else None,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def get_recent_logs(db: Session, limit: int = 80) -> list[dict[str, Any]]:
    rows = db.execute(
        select(AgentLog).order_by(AgentLog.id.desc()).limit(limit)
    ).scalars().all()
    return [r.to_dict() for r in reversed(rows)]

"""APScheduler background jobs for periodic scouting and Gmail synchronization."""

from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler

from app.agents.graph import CareerHunterOrchestrator
from app.config import get_settings
from app.database import get_session_factory, log_agent_event

_scheduler: BackgroundScheduler | None = None


def _scheduled_hunt() -> None:
    factory = get_session_factory()
    db = factory()
    try:
        orchestrator = CareerHunterOrchestrator()
        orchestrator.run_hunt_pipeline(db)
    except Exception as exc:
        log_agent_event(db, "Scheduler", f"Erreur cycle Hunt planifié : {exc}", level="ERROR")
    finally:
        db.close()


def _scheduled_mail_sync() -> None:
    factory = get_session_factory()
    db = factory()
    try:
        orchestrator = CareerHunterOrchestrator()
        orchestrator.run_mail_sync_pipeline(db)
    except Exception as exc:
        log_agent_event(db, "Scheduler", f"Erreur synchro Gmail planifiée : {exc}", level="ERROR")
    finally:
        db.close()


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    cfg = get_settings()
    if not cfg.enable_scheduler:
        return None
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    _scheduler = BackgroundScheduler(timezone="Europe/Paris")
    _scheduler.add_job(
        _scheduled_hunt,
        trigger="interval",
        minutes=cfg.scout_interval_minutes,
        id="hunt_cycle",
        replace_existing=True,
    )
    _scheduler.add_job(
        _scheduled_mail_sync,
        trigger="interval",
        minutes=cfg.mail_sync_interval_minutes,
        id="mail_sync_cycle",
        replace_existing=True,
    )
    _scheduler.start()
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None

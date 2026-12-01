"""Shared LangGraph state definitions for the career hunter multi-agent workflows."""

from __future__ import annotations

from typing import Any, TypedDict


class HuntWorkflowState(TypedDict, total=False):
    mode: str
    discovered_ids: list[int]
    rejected_count: int
    rejected_reasons: list[dict[str, str]]
    tailored_ids: list[int]
    applied_ids: list[int]
    action_required_ids: list[int]
    errors: list[str]
    summary: dict[str, Any]


class MailSyncWorkflowState(TypedDict, total=False):
    mode: str
    emails_processed: int
    positive_ids: list[int]
    refused_ids: list[int]
    ack_ids: list[int]
    followup_ids: list[int]
    coached_ids: list[int]
    errors: list[str]
    summary: dict[str, Any]

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


SUPPORTED_LANGUAGES = ("pt", "fr", "en", "kea")  # Português, Francês, Inglês, Kriolu de Santiago


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    VERIFIED = "verified"
    FAILED = "failed"


class GoalStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    PAUSED = "paused"
    FAILED = "failed"


@dataclass
class PlanStep:
    step_id: str
    description: str
    tool_name: str
    tool_input: dict[str, Any] = field(default_factory=dict)
    status: StepStatus = StepStatus.PENDING
    attempts: int = 0
    max_attempts: int = 2
    evidence: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class ExecutionPlan:
    plan_id: str
    account_id: str
    goal_title: str
    goal_description: str
    language: str = "pt"
    steps: list[PlanStep] = field(default_factory=list)
    status: GoalStatus = GoalStatus.ACTIVE
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass
class MemoryRecord:
    record_id: str
    account_id: str
    category: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


def make_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass
class TaskPlan:
    plan_id: str
    account_id: str
    goal_title: str
    goal_description: str
    steps: list[str]
    requires_approval: bool = False
    created_at: str = field(default_factory=utc_now_iso)

"""Work orchestration engine: Maker + Checker dual-agent execution & external CLI adapters."""

from agent.work.store import WorkStore
from agent.work.workers import detect_available_engines
from agent.work.orchestrator import (
    WorkOrchestrator,
    get_work_orchestrator,
    get_work_store,
    reset_work,
)

__all__ = [
    "WorkOrchestrator",
    "WorkStore",
    "detect_available_engines",
    "get_work_orchestrator",
    "get_work_store",
    "reset_work",
]

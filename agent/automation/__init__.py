"""Unified system automation registry, scheduler loop, and inbox delivery."""

from agent.automation.service import (
    SYSTEM_AUTOMATION_DEFAULTS,
    SystemAutomationService,
    get_automation_service,
    reset_automation_service,
    start_system_automation_loop,
)

__all__ = [
    "SYSTEM_AUTOMATION_DEFAULTS",
    "SystemAutomationService",
    "get_automation_service",
    "reset_automation_service",
    "start_system_automation_loop",
]

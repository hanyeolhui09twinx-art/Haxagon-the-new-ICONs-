"""API routers."""

from .audit import router as audit_router
from .commands import router as commands_router
from .content import router as content_router
from .learning import router as learning_router
from .memory import router as memory_router
from .scenario_analysis import router as scenario_analysis_router
from .system import router as system_router
from .tasks import router as tasks_router

__all__ = [
    "audit_router",
    "commands_router",
    "content_router",
    "learning_router",
    "memory_router",
    "scenario_analysis_router",
    "system_router",
    "tasks_router",
]

"""Modular FastAPI routers for the Stage 3 local workbench API."""

from .context import WorkbenchContext
from .data_dashboard import build_data_dashboard_router
from .packages_queue import build_packages_queue_router
from .stage5_ops import build_stage5_ops_router
from .system_relay import build_system_relay_router

__all__ = [
    "WorkbenchContext",
    "build_data_dashboard_router",
    "build_packages_queue_router",
    "build_stage5_ops_router",
    "build_system_relay_router",
]

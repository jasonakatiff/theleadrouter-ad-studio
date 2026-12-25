# @moved-to backend/app/slices/delivery/routes_http.py
"""Compatibility shim forwarding legacy delivery routes to app.slices.delivery."""

from app.delivery.provider import DeliveryProvider
from app.delivery.queue import utcnow
from app.slices.delivery import (
    DeliveryRoute,
    _load_report_views,
    _save_report_views,
    delivery_router as router,
    job_json,
    owned_workspace_job,
    page,
    problem,
    visible_workspace_jobs,
)

__all__ = [
    "DeliveryProvider",
    "DeliveryRoute",
    "_load_report_views",
    "_save_report_views",
    "job_json",
    "owned_workspace_job",
    "page",
    "problem",
    "router",
    "utcnow",
    "visible_workspace_jobs",
]

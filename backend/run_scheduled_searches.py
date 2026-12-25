#!/usr/bin/env python3
"""
Cron job script to run scheduled searches across active workspaces under RLS.

Add to crontab to run every hour:
0 * * * * cd /path/to/backend && /path/to/venv/bin/python run_scheduled_searches.py

Or use Railway's cron job feature with this command:
python run_scheduled_searches.py
"""

import asyncio
import logging
import os
import sys

# Add the parent directory to the path so we can import app modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy import select

from app.database import SessionLocal, engine
from app.slices.research import (
    SavedSearch,
    run_scheduled_searches as execute_workspace_scheduled_searches,
)
from app.slices.rls import activate_system_rls, activate_workspace_rls, clear_rls_context
from app.telemetry.instrumentation import install_instrumentation
from app.telemetry.runtime import capture_exception, collector

# Configure logging (keep httpx/httpcore at WARNING so query-string tokens are never logged)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def run_all_workspace_scheduled_searches(session_factory=SessionLocal) -> None:
    """Execute due scheduled searches per workspace under isolated PostgreSQL RLS."""
    with session_factory() as discovery_db:
        activate_system_rls(discovery_db)
        try:
            workspace_ids = list(
                discovery_db.scalars(
                    select(SavedSearch.workspace_id)
                    .where(
                        SavedSearch.is_active.is_(True),
                        SavedSearch.search_type.in_(("scheduled_daily", "scheduled_weekly")),
                    )
                    .distinct()
                )
            )
            discovery_db.rollback()
        finally:
            clear_rls_context(discovery_db)

    for ws_id in workspace_ids:
        with session_factory() as ws_db:
            activate_workspace_rls(ws_db, ws_id)
            try:
                await execute_workspace_scheduled_searches(ws_db, ws_id)
            finally:
                clear_rls_context(ws_db)


async def main() -> None:
    """Run scheduled searches across all workspaces."""
    install_instrumentation(engine)
    collector.start()
    try:
        logger.info("Starting scheduled search job")
        await run_all_workspace_scheduled_searches(SessionLocal)
        logger.info("Scheduled search job completed")
    except Exception as e:
        capture_exception(e, "scheduler.main")
        logger.error(f"Error running scheduled searches: {str(e)}", exc_info=True)
        sys.exit(1)
    finally:
        collector.stop()


if __name__ == "__main__":
    asyncio.run(main())

"""Development bootstrap: ensure schema exists and demo data is seeded.

Migrations remain the source of truth for schema changes (``alembic upgrade
head``). ``create_all`` here is a convenience no-op when migrations have been
applied and a safety net for a fresh local database. Production environments
skip this entirely.
"""

from __future__ import annotations

import logging

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory
from app.models import Base
from app.services.seed import seed_demo_data

logger = logging.getLogger(__name__)


def bootstrap_database() -> None:
    """Prepare the local development database, never crashing application startup."""
    if get_settings().is_production:
        return
    try:
        engine = get_engine()
        Base.metadata.create_all(engine)
        with get_session_factory(engine)() as session:
            seeded = seed_demo_data(session)
        if seeded:
            logger.info("Seeded RegulaFlow demo workspace.")
    except Exception:
        logger.exception(
            "Database bootstrap skipped; check DATABASE_URL and that PostgreSQL is running."
        )

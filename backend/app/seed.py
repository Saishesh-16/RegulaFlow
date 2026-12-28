"""Seed the local RegulaFlow database with the demo workspace.

Usage (from ``backend/``)::

    .venv\Scripts\python.exe -m app.seed
"""

from __future__ import annotations

from app.core.bootstrap import bootstrap_database
from app.core.database import get_engine, get_session_factory
from app.services.seed import seed_demo_data


def main() -> None:
    bootstrap_database()
    with get_session_factory(get_engine())() as session:
        seeded = seed_demo_data(session)
    if seeded:
        print("Seeded RegulaFlow demo workspace.")
    else:
        print("Database already contains an organization; nothing was seeded.")


if __name__ == "__main__":
    main()

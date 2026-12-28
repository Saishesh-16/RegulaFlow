"""Synchronous SQLAlchemy database foundation.

This module wires SQLAlchemy 2.x to PostgreSQL through Psycopg 3
(``postgresql+psycopg://``). It deliberately keeps every artifact lazy: no
engine, connection, or session is created at import time. Engines and
session factories are produced only when explicitly requested, so importing
this module — including during collection of the test suite — never opens a
database connection.

Connection credentials are never hardcoded and never logged; the database
URL is carried as ``SecretStr`` in settings and only unwrapped at the point
of engine construction.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_POOL_SIZE = 5
_MAX_OVERFLOW = 10


def _build_engine(database_url: str) -> Engine:
    """Construct a synchronous SQLAlchemy engine for the given URL.

    The URL is accepted explicitly (rather than read from settings here) so
    that callers — including tests — can build disposable engines without
    touching the process-wide cached engine. Creating the engine performs no
    network I/O; connections are established lazily on first use.
    """

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured; refusing to construct a "
            "database engine without connection details."
        )
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=_POOL_SIZE,
        max_overflow=_MAX_OVERFLOW,
        future=True,
    )


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return the process-wide cached engine built from application settings."""
    database_url = get_settings().database_url.get_secret_value()
    return _build_engine(database_url)


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Return a session factory bound to ``engine`` (or the shared engine).

    Passing an explicit engine lets callers — including tests — obtain an
    isolated factory tied to a disposable engine without disturbing the
    cached process-wide engine.
    """

    bound_engine = engine if engine is not None else get_engine()
    return sessionmaker(
        bind=bound_engine,
        expire_on_commit=False,
        future=True,
    )


def get_session() -> Iterator[Session]:
    """Yield a session that is always closed, never left dangling."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()


def dispose_engine() -> None:
    """Dispose the cached engine and drop the cache entry (test teardown aid)."""
    get_engine.cache_clear()

"""Database configuration and connectivity tests.

Unit tests construct configuration and engine/session machinery without ever
opening a connection. Integration tests probe the configured PostgreSQL
instance and skip — never pass — whenever it is unreachable, so genuine
connectivity is only ever reported from a real, successful query. No mocks
are used anywhere in this module.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.core.config import Settings, get_settings
from app.core.database import _build_engine, get_session_factory
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

_UNIT_TEST_URL = (
    "postgresql+psycopg://regulaflow:unit-test-password@127.0.0.1:5432/regulaflow"
)


def test_settings_parses_database_url_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", _UNIT_TEST_URL)

    settings = Settings(_env_file=None)

    assert settings.database_url.get_secret_value() == _UNIT_TEST_URL
    assert "unit-test-password" not in repr(settings)


def test_engine_builder_rejects_empty_database_url() -> None:
    with pytest.raises(RuntimeError):
        _build_engine("")


def test_engine_builder_uses_psycopg3_dialect_without_connecting() -> None:
    engine = _build_engine(_UNIT_TEST_URL)
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.dialect.name == "postgresql"
        assert engine.pool.size() == 5
    finally:
        engine.dispose()


def test_session_factory_binds_engine_without_connecting() -> None:
    engine = _build_engine(_UNIT_TEST_URL)
    try:
        factory = get_session_factory(engine)

        assert isinstance(factory, sessionmaker)
        assert factory.kw.get("bind") is engine
        session = factory()
        assert isinstance(session, Session)
        session.close()
    finally:
        engine.dispose()


@pytest.fixture()
def db_connection() -> Iterator[object]:
    """Yield a live PostgreSQL connection, skipping when the database is down."""
    database_url = get_settings().database_url.get_secret_value()
    if not database_url:
        pytest.skip("DATABASE_URL is not configured; integration checks skipped")
    try:
        engine = _build_engine(database_url)
    except RuntimeError:
        pytest.skip("DATABASE_URL is empty; integration checks skipped")
    connection = None
    try:
        connection = engine.connect()
    except OperationalError:
        engine.dispose()
        pytest.skip(
            "PostgreSQL is unreachable (connection refused); "
            "integration checks skipped"
        )
    try:
        yield connection
    finally:
        if connection is not None:
            connection.close()
        engine.dispose()


def test_postgresql_connectivity(db_connection: object) -> None:
    result = db_connection.execute(text("SELECT 1")).scalar()

    assert result == 1


def test_postgresql_major_version_is_16(db_connection: object) -> None:
    server_version = db_connection.execute(
        text("SELECT current_setting('server_version')")
    ).scalar()

    assert server_version.split(".")[0] == "16"


def test_pgvector_extension_is_available(db_connection: object) -> None:
    db_connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    db_connection.commit()

    extension_name = db_connection.execute(
        text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
    ).scalar()

    assert extension_name == "vector"

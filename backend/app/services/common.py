"""Small shared helpers used across services and routes."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models import AuditLog

DEFAULT_ACTOR_EMAIL = "v.mehra@aurobank.example"


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def slugify(value: str) -> str:
    """Convert free text into a lowercase URL-safe slug fragment."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:180] or "item"


def new_slug(value: str) -> str:
    """Return a globally unique slug derived from ``value``."""
    return f"{slugify(value)}-{uuid4().hex[:8]}"


def iso(value: datetime | None) -> str | None:
    """Render a datetime as an ISO-8601 string (or ``None``)."""
    return value.isoformat() if value is not None else None


def record_audit(
    session: Session,
    *,
    organization_id: UUID | None,
    user_id: UUID | None,
    action: str,
    target_type: str | None,
    target_id: Any = None,
    status: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage an append-only audit log entry on the session."""
    entry = AuditLog(
        organization_id=organization_id,
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        status=status,
        detail=detail,
    )
    session.add(entry)
    return entry

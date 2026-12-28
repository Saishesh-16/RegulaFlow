"""Audit log endpoints (read-only: entries are appended by other routes)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import CurrentOrg, DbSession
from app.models import AuditLog, User

router = APIRouter(tags=["audit"])


@router.get("/audit-logs")
def list_audit_logs(
    session: DbSession,
    org: CurrentOrg,
    action: Annotated[str | None, Query(max_length=200)] = None,
    target_type: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict]:
    stmt = (
        select(AuditLog, User.full_name)
        .outerjoin(User, AuditLog.user_id == User.id)
        .where((AuditLog.organization_id == org.id) | (AuditLog.organization_id.is_(None)))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
    )
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if target_type:
        stmt = stmt.where(AuditLog.target_type == target_type.strip())
    rows = session.execute(stmt).all()
    return [
        {
            "id": entry.id,
            "action": entry.action,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "status": entry.status,
            "detail": entry.detail,
            "actor_id": entry.user_id,
            "actor_name": actor_name,
            "created_at": entry.created_at,
        }
        for entry, actor_name in rows
    ]

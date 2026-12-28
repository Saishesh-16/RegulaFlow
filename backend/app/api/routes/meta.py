"""Workspace metadata and dashboard summary endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import func, select, text

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import (
    AgentRun,
    ApprovalRequest,
    AuditLog,
    ComplianceAssessment,
    ComplianceGap,
    Control,
    Department,
    Evidence,
    ObligationControlMapping,
    Organization,
    OrganizationMembership,
    Policy,
    Process,
    Product,
    RegulatoryCircular,
    RegulatoryDocument,
    RegulatoryObligation,
    RegulatoryRequirement,
    Role,
    User,
)
from app.services.a2a import a2a_capabilities

router = APIRouter(tags=["workspace"])


@router.get("/meta")
def read_meta(session: DbSession, org: CurrentOrg, actor: CurrentUser) -> dict:
    """Return workspace context: tenant, acting user, users, roles and bank context."""
    organizations = session.scalars(
        select(Organization).where(Organization.is_active.is_(True)).order_by(Organization.name)
    ).all()
    users = session.scalars(
        select(User).where(User.is_active.is_(True)).order_by(User.full_name)
    ).all()
    role_rows = session.execute(
        select(OrganizationMembership.user_id, Role.name)
        .join(Role, OrganizationMembership.role_id == Role.id, isouter=True)
        .where(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.is_active.is_(True),
        )
    ).all()
    role_by_user = {user_id: role_name for user_id, role_name in role_rows}

    departments = session.scalars(
        select(Department).where(Department.organization_id == org.id).order_by(Department.name)
    ).all()
    products = session.scalars(
        select(Product).where(Product.organization_id == org.id).order_by(Product.name)
    ).all()
    policies = session.scalars(
        select(Policy).where(Policy.organization_id == org.id).order_by(Policy.name)
    ).all()
    process_rows = session.execute(
        select(Process, Product.name)
        .join(Product, Process.product_id == Product.id, isouter=True)
        .where(Process.organization_id == org.id)
        .order_by(Process.name)
    ).all()

    server_version = session.scalar(text("SELECT version()")) or ""
    table_count = session.scalar(
        text(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
        )
    )

    return {
        "organization": {"id": org.id, "name": org.name, "slug": org.slug},
        "organizations": [
            {"id": item.id, "name": item.name, "slug": item.slug} for item in organizations
        ],
        "current_user": {
            "id": actor.id,
            "full_name": actor.full_name,
            "email": actor.email,
            "role": role_by_user.get(actor.id),
        },
        "users": [
            {
                "id": user.id,
                "full_name": user.full_name,
                "email": user.email,
                "role": role_by_user.get(user.id),
            }
            for user in users
        ],
        "context": {
            "departments": [{"id": item.id, "name": item.name} for item in departments],
            "products": [{"id": item.id, "name": item.name} for item in products],
            "policies": [{"id": item.id, "name": item.name} for item in policies],
            "processes": [
                {"id": process.id, "name": process.name, "product": product_name}
                for process, product_name in process_rows
            ],
        },
        "database": {
            "server_version": server_version.split(",")[0] if server_version else "unknown",
            "table_count": int(table_count or 0),
        },
        "a2a": a2a_capabilities(),
    }


@router.get("/dashboard")
def read_dashboard(session: DbSession, org: CurrentOrg) -> dict:
    """Return KPI counts, risk distribution and recent activity for the dashboard."""

    def scalar_count(stmt) -> int:  # type: ignore[no-untyped-def]
        value = session.scalar(stmt)
        return int(value or 0)

    obligations_org = RegulatoryObligation.organization_id == org.id
    counts = {
        "circulars": scalar_count(
            select(func.count(RegulatoryCircular.circular_id)).where(
                RegulatoryCircular.is_active.is_(True)
            )
        ),
        "documents": scalar_count(
            select(func.count(RegulatoryDocument.document_id)).where(
                RegulatoryDocument.is_active.is_(True)
            )
        ),
        "requirements": scalar_count(
            select(func.count(RegulatoryRequirement.requirement_id)).where(
                RegulatoryRequirement.is_current.is_(True)
            )
        ),
        "obligations": scalar_count(
            select(func.count(RegulatoryObligation.id)).where(
                obligations_org, RegulatoryObligation.is_active.is_(True)
            )
        ),
        "controls": scalar_count(
            select(func.count(Control.id)).where(Control.organization_id == org.id)
        ),
        "mappings": scalar_count(
            select(func.count(ObligationControlMapping.id))
            .join(
                RegulatoryObligation,
                ObligationControlMapping.obligation_id == RegulatoryObligation.id,
            )
            .where(obligations_org)
        ),
        "assessments": scalar_count(
            select(func.count(ComplianceAssessment.id)).where(
                ComplianceAssessment.organization_id == org.id,
                ComplianceAssessment.is_active.is_(True),
            )
        ),
        "open_gaps": scalar_count(
            select(func.count(ComplianceGap.id)).where(
                ComplianceGap.organization_id == org.id,
                ComplianceGap.is_resolved.is_(False),
            )
        ),
        "evidence": scalar_count(
            select(func.count(Evidence.id)).where(Evidence.organization_id == org.id)
        ),
        "pending_approvals": scalar_count(
            select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.organization_id == org.id,
                ApprovalRequest.status == "pending",
            )
        ),
        "agent_runs": scalar_count(
            select(func.count(AgentRun.run_id)).where(AgentRun.organization_id == org.id)
        ),
        "audit_events": scalar_count(
            select(func.count(AuditLog.id)).where(
                (AuditLog.organization_id == org.id) | (AuditLog.organization_id.is_(None))
            )
        ),
    }

    average_score = session.scalar(
        select(func.avg(ComplianceAssessment.score)).where(
            ComplianceAssessment.organization_id == org.id,
            ComplianceAssessment.is_active.is_(True),
            ComplianceAssessment.score.is_not(None),
        )
    )

    risk_rows = session.execute(
        select(RegulatoryObligation.risk_level, func.count(RegulatoryObligation.id))
        .where(obligations_org, RegulatoryObligation.is_active.is_(True))
        .group_by(RegulatoryObligation.risk_level)
    ).all()
    risk_counts = {(level or "unspecified").lower(): int(count) for level, count in risk_rows}
    risk_order = ["high", "medium", "low", "unspecified"]
    obligations_by_risk = [
        {"risk_level": level, "count": risk_counts[level]}
        for level in risk_order
        if level in risk_counts
    ]

    activity_rows = session.execute(
        select(AuditLog, User.full_name)
        .outerjoin(User, AuditLog.user_id == User.id)
        .where((AuditLog.organization_id == org.id) | (AuditLog.organization_id.is_(None)))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(8)
    ).all()
    recent_activity = [
        {
            "id": entry.id,
            "action": entry.action,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "status": entry.status,
            "detail": entry.detail,
            "actor_name": actor_name,
            "created_at": entry.created_at,
        }
        for entry, actor_name in activity_rows
    ]

    return {
        "counts": counts,
        "compliance_score": round(float(average_score), 1) if average_score is not None else None,
        "obligations_by_risk": obligations_by_risk,
        "recent_activity": recent_activity,
    }

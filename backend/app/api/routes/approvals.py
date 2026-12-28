"""Approval workflow endpoints with separation of duties and decision history."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import ApprovalHistory, ApprovalRequest, User
from app.services.common import new_slug, record_audit, utcnow

router = APIRouter(prefix="/approvals", tags=["approvals"])

ApprovalStatus = Literal["pending", "approved", "rejected"]
Decision = Literal["approved", "rejected"]


class ApprovalCreate(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    description: str | None = None
    assignee_id: UUID


class ApprovalDecision(BaseModel):
    decision: Decision
    comments: str | None = None


def _approval_rows(
    session: DbSession, org: CurrentOrg, approval_id: int | None = None
) -> list[tuple]:
    requester = aliased(User)
    assignee = aliased(User)
    stmt = (
        select(
            ApprovalRequest,
            requester.full_name,
            requester.email,
            assignee.full_name,
            assignee.email,
        )
        .join(requester, ApprovalRequest.requester_id == requester.id)
        .join(assignee, ApprovalRequest.assignee_id == assignee.id)
        .where(ApprovalRequest.organization_id == org.id)
        .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
    )
    if approval_id is not None:
        stmt = stmt.where(ApprovalRequest.id == approval_id)
    return session.execute(stmt).all()


def _approval_dict(row: tuple) -> dict:
    request, requester_name, requester_email, assignee_name, assignee_email = row
    return {
        "id": request.id,
        "title": request.title,
        "description": request.description,
        "status": request.status,
        "requester_id": request.requester_id,
        "requester_name": requester_name,
        "requester_email": requester_email,
        "assignee_id": request.assignee_id,
        "assignee_name": assignee_name,
        "assignee_email": assignee_email,
        "decision_date": request.decision_date,
        "decision_comments": request.decision_comments,
        "created_at": request.created_at,
    }


@router.get("")
def list_approvals(
    session: DbSession,
    org: CurrentOrg,
    approval_status: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
) -> list[dict]:
    rows = _approval_rows(session, org)
    if approval_status is not None:
        rows = [row for row in rows if row[0].status == approval_status]
    return [_approval_dict(row) for row in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_approval(
    payload: ApprovalCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    assignee = session.get(User, payload.assignee_id)
    if assignee is None or not assignee.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Approver not found."
        )
    if assignee.id == actor.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Separation of duties: the approver must be a different user from the "
            "requester.",
        )
    title = payload.title.strip()
    request = ApprovalRequest(
        organization_id=org.id,
        requester_id=actor.id,
        assignee_id=assignee.id,
        name=title[:255],
        slug=new_slug(title),
        title=title,
        description=payload.description,
        status="pending",
    )
    session.add(request)
    session.flush()
    session.add(
        ApprovalHistory(
            approval_request_id=request.id,
            organization_id=org.id,
            requester_id=actor.id,
            assignee_id=assignee.id,
            previous_status="draft",
            new_status="pending",
            changed_at=utcnow(),
            comments=f"Submitted by {actor.full_name} for {assignee.full_name}'s review.",
        )
    )
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="approval.requested",
        target_type="approval",
        target_id=request.id,
        status="pending",
        detail={"title": request.title, "assignee": assignee.full_name},
    )
    session.commit()
    return _approval_dict(_approval_rows(session, org, request.id)[0])


@router.post("/{approval_id}/decision")
def decide_approval(
    approval_id: int,
    payload: ApprovalDecision,
    session: DbSession,
    org: CurrentOrg,
    actor: CurrentUser,
) -> dict:
    request = session.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == org.id,
        )
    )
    if request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found."
        )
    if request.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval request has already been {request.status}.",
        )
    if actor.id != request.assignee_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned approver can decide this approval request.",
        )

    previous_status = request.status
    request.status = payload.decision
    request.decision_date = utcnow()
    request.decision_comments = payload.comments
    session.add(
        ApprovalHistory(
            approval_request_id=request.id,
            organization_id=org.id,
            requester_id=request.requester_id,
            assignee_id=request.assignee_id,
            previous_status=previous_status,
            new_status=payload.decision,
            changed_at=request.decision_date,
            comments=payload.comments,
        )
    )
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action=f"approval.{payload.decision}",
        target_type="approval",
        target_id=request.id,
        status=payload.decision,
        detail={"title": request.title, "comments": payload.comments},
    )
    session.commit()
    return _approval_dict(_approval_rows(session, org, request.id)[0])


@router.get("/{approval_id}/history")
def approval_history(approval_id: int, session: DbSession, org: CurrentOrg) -> list[dict]:
    request = session.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.organization_id == org.id,
        )
    )
    if request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found."
        )
    entries = session.scalars(
        select(ApprovalHistory)
        .where(ApprovalHistory.approval_request_id == request.id)
        .order_by(ApprovalHistory.changed_at.asc(), ApprovalHistory.history_id.asc())
    ).all()
    user_ids = {entry.requester_id for entry in entries} | {entry.assignee_id for entry in entries}
    users = {
        user.id: user.full_name
        for user in session.scalars(select(User).where(User.id.in_(user_ids))).all()
    }
    result = []
    for entry in entries:
        actor_id = entry.requester_id if entry.new_status == "pending" else entry.assignee_id
        result.append(
            {
                "history_id": entry.history_id,
                "previous_status": entry.previous_status,
                "new_status": entry.new_status,
                "comments": entry.comments,
                "changed_at": entry.changed_at,
                "actor_id": actor_id,
                "actor_name": users.get(actor_id),
            }
        )
    return result

"""Assessments, compliance gaps, remediation tasks and evidence endpoints."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import (
    ComplianceAssessment,
    ComplianceGap,
    Control,
    Evidence,
    RegulatoryDocument,
    RegulatoryObligation,
    RemediationTask,
    User,
)
from app.services.common import new_slug, record_audit, utcnow

router = APIRouter(tags=["compliance"])

TaskStatus = Literal["pending", "in_progress", "done"]

# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class AssessmentCreate(BaseModel):
    obligation_id: int
    score: int = Field(ge=0, le=100)
    reviewer_notes: str | None = None
    assessment_date: datetime | None = None


class GapCreate(BaseModel):
    obligation_id: int
    description: str = Field(min_length=3)
    name: str | None = Field(default=None, max_length=255)
    remediation_deadline: datetime | None = None


class GapUpdate(BaseModel):
    is_resolved: bool


class TaskCreate(BaseModel):
    gap_id: int
    name: str = Field(min_length=3, max_length=255)
    assignee_id: UUID | None = None
    status: TaskStatus = "pending"
    due_date: datetime | None = None


class TaskUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=255)
    status: TaskStatus | None = None
    assignee_id: UUID | None = None
    due_date: datetime | None = None


class EvidenceCreate(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    description: str | None = None
    obligation_id: int | None = None
    assessment_id: int | None = None
    control_id: int | None = None
    source_document_id: UUID | None = None
    file_path: str | None = Field(default=None, max_length=500)
    file_type: str | None = Field(default=None, max_length=50)


# ---------------------------------------------------------------------------
# Shared lookups and serializers
# ---------------------------------------------------------------------------


def _get_obligation(session: Session, org: CurrentOrg, obligation_id: int) -> RegulatoryObligation:
    obligation = session.scalar(
        select(RegulatoryObligation).where(
            RegulatoryObligation.id == obligation_id,
            RegulatoryObligation.organization_id == org.id,
        )
    )
    if obligation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Obligation not found."
        )
    return obligation


def _assessment_dicts(
    session: Session, org: CurrentOrg, assessment_id: int | None = None
) -> list[dict]:
    stmt = (
        select(
            ComplianceAssessment,
            RegulatoryObligation.name,
            RegulatoryObligation.risk_level,
        )
        .join(
            RegulatoryObligation,
            ComplianceAssessment.obligation_id == RegulatoryObligation.id,
        )
        .where(ComplianceAssessment.organization_id == org.id)
        .order_by(ComplianceAssessment.assessment_date.desc(), ComplianceAssessment.id.desc())
    )
    if assessment_id is not None:
        stmt = stmt.where(ComplianceAssessment.id == assessment_id)
    rows = session.execute(stmt).all()
    return [
        {
            "id": assessment.id,
            "name": assessment.name,
            "obligation_id": assessment.obligation_id,
            "obligation_name": obligation_name,
            "risk_level": risk_level,
            "assessment_date": assessment.assessment_date,
            "score": assessment.score,
            "reviewer_notes": assessment.reviewer_notes,
            "is_active": assessment.is_active,
            "created_at": assessment.created_at,
        }
        for assessment, obligation_name, risk_level in rows
    ]


def _gap_rows(session: Session, org: CurrentOrg, gap_id: int | None = None) -> list[tuple]:
    stmt = (
        select(ComplianceGap, RegulatoryObligation.name, RegulatoryObligation.risk_level)
        .join(RegulatoryObligation, ComplianceGap.obligation_id == RegulatoryObligation.id)
        .where(ComplianceGap.organization_id == org.id)
        .order_by(
            ComplianceGap.is_resolved.asc(),
            ComplianceGap.remediation_deadline.asc().nullslast(),
            ComplianceGap.id.desc(),
        )
    )
    if gap_id is not None:
        stmt = stmt.where(ComplianceGap.id == gap_id)
    return session.execute(stmt).all()


def _serialize_gaps(session: Session, org: CurrentOrg, rows: list[tuple]) -> list[dict]:
    task_counts = Counter(
        session.scalars(
            select(RemediationTask.gap_id).where(RemediationTask.organization_id == org.id)
        )
    )
    return [
        {
            "id": gap.id,
            "name": gap.name,
            "description": gap.description,
            "obligation_id": gap.obligation_id,
            "obligation_name": obligation_name,
            "risk_level": risk_level,
            "remediation_deadline": gap.remediation_deadline,
            "is_resolved": gap.is_resolved,
            "task_count": task_counts[gap.id],
            "created_at": gap.created_at,
        }
        for gap, obligation_name, risk_level in rows
    ]


def _task_rows(session: Session, org: CurrentOrg, task_id: int | None = None) -> list[tuple]:
    stmt = (
        select(
            RemediationTask,
            ComplianceGap.name,
            ComplianceGap.description,
            RegulatoryObligation.name,
            User.full_name,
        )
        .join(ComplianceGap, RemediationTask.gap_id == ComplianceGap.id)
        .join(RegulatoryObligation, ComplianceGap.obligation_id == RegulatoryObligation.id)
        .outerjoin(User, RemediationTask.assignee_id == User.id)
        .where(RemediationTask.organization_id == org.id)
        .order_by(RemediationTask.due_date.asc().nullslast(), RemediationTask.id.desc())
    )
    if task_id is not None:
        stmt = stmt.where(RemediationTask.id == task_id)
    return session.execute(stmt).all()


def _serialize_tasks(rows: list[tuple]) -> list[dict]:
    return [
        {
            "id": task.id,
            "name": task.name,
            "gap_id": task.gap_id,
            "gap_name": gap_name,
            "gap_description": gap_description,
            "obligation_name": obligation_name,
            "assignee_id": task.assignee_id,
            "assignee_name": assignee_name,
            "status": task.status,
            "due_date": task.due_date,
            "completed_at": task.completed_at,
            "created_at": task.created_at,
        }
        for task, gap_name, gap_description, obligation_name, assignee_name in rows
    ]


def _evidence_rows(
    session: Session, org: CurrentOrg, evidence_id: int | None = None
) -> list[tuple]:
    stmt = (
        select(
            Evidence,
            RegulatoryObligation.name,
            Control.name,
            RegulatoryDocument.title,
            ComplianceAssessment.score,
        )
        .outerjoin(RegulatoryObligation, Evidence.obligation_id == RegulatoryObligation.id)
        .outerjoin(Control, Evidence.control_id == Control.id)
        .outerjoin(
            RegulatoryDocument, Evidence.source_document_id == RegulatoryDocument.document_id
        )
        .outerjoin(ComplianceAssessment, Evidence.assessment_id == ComplianceAssessment.id)
        .where(Evidence.organization_id == org.id)
        .order_by(Evidence.uploaded_at.desc(), Evidence.id.desc())
    )
    if evidence_id is not None:
        stmt = stmt.where(Evidence.id == evidence_id)
    return session.execute(stmt).all()


def _serialize_evidence(rows: list[tuple]) -> list[dict]:
    return [
        {
            "id": evidence.id,
            "title": evidence.title,
            "description": evidence.description,
            "obligation_id": evidence.obligation_id,
            "obligation_name": obligation_name,
            "assessment_id": evidence.assessment_id,
            "assessment_score": assessment_score,
            "control_id": evidence.control_id,
            "control_name": control_name,
            "source_document_id": evidence.source_document_id,
            "source_document_title": source_document_title,
            "file_path": evidence.file_path,
            "file_type": evidence.file_type,
            "uploaded_at": evidence.uploaded_at,
            "created_at": evidence.created_at,
        }
        for (
            evidence,
            obligation_name,
            control_name,
            source_document_title,
            assessment_score,
        ) in rows
    ]


def _get_task(session: Session, org: CurrentOrg, task_id: int) -> RemediationTask:
    task = session.scalar(
        select(RemediationTask).where(
            RemediationTask.id == task_id, RemediationTask.organization_id == org.id
        )
    )
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Remediation task not found."
        )
    return task


def _get_gap(session: Session, org: CurrentOrg, gap_id: int) -> ComplianceGap:
    gap = session.scalar(
        select(ComplianceGap).where(
            ComplianceGap.id == gap_id, ComplianceGap.organization_id == org.id
        )
    )
    if gap is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Compliance gap not found."
        )
    return gap


# ---------------------------------------------------------------------------
# Assessments
# ---------------------------------------------------------------------------


@router.get("/assessments")
def list_assessments(session: DbSession, org: CurrentOrg) -> list[dict]:
    return _assessment_dicts(session, org)


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
def create_assessment(
    payload: AssessmentCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    obligation = _get_obligation(session, org, payload.obligation_id)
    assessed_at = payload.assessment_date or utcnow()
    name = f"{obligation.name} – Assessment {assessed_at:%d %b %Y}"[:255]
    assessment = ComplianceAssessment(
        organization_id=org.id,
        obligation_id=obligation.id,
        name=name,
        slug=new_slug(name),
        assessment_date=assessed_at,
        score=payload.score,
        reviewer_notes=payload.reviewer_notes,
        is_active=True,
    )
    session.add(assessment)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="assessment.created",
        target_type="assessment",
        target_id=assessment.id,
        status="completed",
        detail={"obligation": obligation.name, "score": assessment.score},
    )
    session.commit()
    return _assessment_dicts(session, org, assessment.id)[0]


# ---------------------------------------------------------------------------
# Compliance gaps
# ---------------------------------------------------------------------------


@router.get("/gaps")
def list_gaps(
    session: DbSession,
    org: CurrentOrg,
    resolved: Annotated[bool | None, Query()] = None,
) -> list[dict]:
    rows = _gap_rows(session, org)
    if resolved is not None:
        rows = [row for row in rows if row[0].is_resolved is resolved]
    return _serialize_gaps(session, org, rows)


@router.post("/gaps", status_code=status.HTTP_201_CREATED)
def create_gap(
    payload: GapCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    obligation = _get_obligation(session, org, payload.obligation_id)
    name = (payload.name or payload.description[:80]).strip()[:255]
    gap = ComplianceGap(
        organization_id=org.id,
        obligation_id=obligation.id,
        name=name,
        slug=new_slug(name),
        description=payload.description.strip(),
        remediation_deadline=payload.remediation_deadline,
        is_resolved=False,
    )
    session.add(gap)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="gap.created",
        target_type="gap",
        target_id=gap.id,
        status="open",
        detail={"obligation": obligation.name, "name": gap.name},
    )
    session.commit()
    return _serialize_gaps(session, org, _gap_rows(session, org, gap.id))[0]


@router.patch("/gaps/{gap_id}")
def update_gap(
    gap_id: int, payload: GapUpdate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    gap = _get_gap(session, org, gap_id)
    gap.is_resolved = payload.is_resolved
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="gap.resolved" if payload.is_resolved else "gap.reopened",
        target_type="gap",
        target_id=gap.id,
        status="resolved" if payload.is_resolved else "open",
        detail={"name": gap.name},
    )
    session.commit()
    return _serialize_gaps(session, org, _gap_rows(session, org, gap.id))[0]


# ---------------------------------------------------------------------------
# Remediation tasks
# ---------------------------------------------------------------------------


@router.get("/remediation-tasks")
def list_tasks(session: DbSession, org: CurrentOrg) -> list[dict]:
    return _serialize_tasks(_task_rows(session, org))


@router.post("/remediation-tasks", status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    gap = _get_gap(session, org, payload.gap_id)
    assignee_id = payload.assignee_id
    if assignee_id is not None:
        assignee = session.get(User, assignee_id)
        if assignee is None or not assignee.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assignee not found."
            )
    task = RemediationTask(
        organization_id=org.id,
        gap_id=gap.id,
        assignee_id=assignee_id,
        name=payload.name.strip(),
        slug=new_slug(payload.name),
        status=payload.status,
        due_date=payload.due_date,
        completed_at=utcnow() if payload.status == "done" else None,
    )
    session.add(task)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="task.created",
        target_type="task",
        target_id=task.id,
        status=task.status,
        detail={"name": task.name, "gap": gap.name},
    )
    session.commit()
    return _serialize_tasks(_task_rows(session, org, task.id))[0]


@router.patch("/remediation-tasks/{task_id}")
def update_task(
    task_id: int, payload: TaskUpdate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    task = _get_task(session, org, task_id)
    changes: dict[str, object] = {}
    if payload.name is not None:
        task.name = payload.name.strip()
        changes["name"] = task.name
    if payload.status is not None:
        task.status = payload.status
        task.completed_at = utcnow() if payload.status == "done" else None
        changes["status"] = payload.status
    if payload.assignee_id is not None:
        assignee = session.get(User, payload.assignee_id)
        if assignee is None or not assignee.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assignee not found."
            )
        task.assignee_id = payload.assignee_id
        changes["assignee_id"] = str(payload.assignee_id)
    if payload.due_date is not None:
        task.due_date = payload.due_date
        changes["due_date"] = payload.due_date.isoformat()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="task.updated",
        target_type="task",
        target_id=task.id,
        status=task.status,
        detail={"name": task.name, "changes": changes},
    )
    session.commit()
    return _serialize_tasks(_task_rows(session, org, task.id))[0]


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------


@router.get("/evidence")
def list_evidence(session: DbSession, org: CurrentOrg) -> list[dict]:
    return _serialize_evidence(_evidence_rows(session, org))


@router.post("/evidence", status_code=status.HTTP_201_CREATED)
def create_evidence(
    payload: EvidenceCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    assessment: ComplianceAssessment | None = None
    obligation: RegulatoryObligation | None = None
    control: Control | None = None

    if payload.assessment_id is not None:
        assessment = session.scalar(
            select(ComplianceAssessment).where(
                ComplianceAssessment.id == payload.assessment_id,
                ComplianceAssessment.organization_id == org.id,
            )
        )
        if assessment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found."
            )
    if payload.obligation_id is not None:
        obligation = _get_obligation(session, org, payload.obligation_id)
    if assessment is None and obligation is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Evidence must be linked to at least one obligation or assessment.",
        )
    if assessment is not None:
        if obligation is not None and obligation.id != assessment.obligation_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Obligation and assessment do not belong to the same obligation.",
            )
        if obligation is None:
            obligation = _get_obligation(session, org, assessment.obligation_id)
    if payload.control_id is not None:
        control = session.scalar(
            select(Control).where(
                Control.id == payload.control_id, Control.organization_id == org.id
            )
        )
        if control is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Control not found."
            )
    if payload.source_document_id is not None:
        document = session.get(RegulatoryDocument, payload.source_document_id)
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Source document not found."
            )

    title = payload.title.strip()
    evidence = Evidence(
        organization_id=org.id,
        obligation_id=obligation.id if obligation else None,
        assessment_id=assessment.id if assessment else None,
        control_id=control.id if control else None,
        source_document_id=payload.source_document_id,
        name=title[:255],
        slug=new_slug(title),
        title=title,
        description=payload.description,
        file_path=payload.file_path,
        file_type=payload.file_type,
    )
    session.add(evidence)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="evidence.created",
        target_type="evidence",
        target_id=evidence.id,
        status="completed",
        detail={"title": evidence.title, "obligation_id": evidence.obligation_id},
    )
    session.commit()
    return _serialize_evidence(_evidence_rows(session, org, evidence.id))[0]

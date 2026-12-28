"""Obligations, controls and obligation-control mapping endpoints."""

from __future__ import annotations

from collections import Counter
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import (
    ComplianceAssessment,
    ComplianceGap,
    Control,
    ObligationControlMapping,
    RegulatoryDocument,
    RegulatoryObligation,
    RegulatoryRequirement,
)
from app.services.common import new_slug, record_audit

router = APIRouter(tags=["obligations"])

RiskLevel = Literal["high", "medium", "low"]


class ObligationCreate(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    description: str = Field(min_length=3)
    requirement_id: UUID
    risk_level: RiskLevel = "medium"


class ObligationUpdate(BaseModel):
    description: str | None = Field(default=None, min_length=3)
    risk_level: RiskLevel | None = None
    is_active: bool | None = None


class ControlCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)


class MappingCreate(BaseModel):
    obligation_id: int
    control_id: int
    mapping_notes: str | None = None
    weight: int | None = Field(default=1, ge=1, le=10)


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def _serialize_obligations(
    session: DbSession, org: CurrentOrg, obligations: list[RegulatoryObligation]
) -> list[dict]:
    if not obligations:
        return []
    obligation_ids = [obligation.id for obligation in obligations]
    requirement_ids = list({obligation.requirement_id for obligation in obligations})

    requirement_rows = session.execute(
        select(RegulatoryRequirement, RegulatoryDocument.title)
        .join(
            RegulatoryDocument,
            RegulatoryRequirement.document_id == RegulatoryDocument.document_id,
        )
        .where(RegulatoryRequirement.requirement_id.in_(requirement_ids))
    ).all()
    requirement_map = {
        requirement.requirement_id: (requirement, document_title)
        for requirement, document_title in requirement_rows
    }

    mapping_counts = Counter(
        session.scalars(
            select(ObligationControlMapping.obligation_id).where(
                ObligationControlMapping.obligation_id.in_(obligation_ids)
            )
        )
    )
    assessment_counts = Counter(
        session.scalars(
            select(ComplianceAssessment.obligation_id).where(
                ComplianceAssessment.organization_id == org.id,
                ComplianceAssessment.is_active.is_(True),
                ComplianceAssessment.obligation_id.in_(obligation_ids),
            )
        )
    )
    open_gap_counts = Counter(
        session.scalars(
            select(ComplianceGap.obligation_id).where(
                ComplianceGap.organization_id == org.id,
                ComplianceGap.is_resolved.is_(False),
                ComplianceGap.obligation_id.in_(obligation_ids),
            )
        )
    )

    result = []
    for obligation in obligations:
        requirement, document_title = requirement_map.get(
            obligation.requirement_id, (None, None)
        )
        result.append(
            {
                "id": obligation.id,
                "name": obligation.name,
                "description": obligation.description,
                "risk_level": obligation.risk_level,
                "is_active": obligation.is_active,
                "requirement_id": obligation.requirement_id,
                "requirement_reference": requirement.reference_code if requirement else None,
                "requirement_section": requirement.section_reference if requirement else None,
                "requirement_clause": requirement.clause_text if requirement else None,
                "document_id": requirement.document_id if requirement else None,
                "document_title": document_title,
                "control_count": mapping_counts[obligation.id],
                "assessment_count": assessment_counts[obligation.id],
                "open_gap_count": open_gap_counts[obligation.id],
                "created_at": obligation.created_at,
            }
        )
    return result


def _get_obligation(
    session: DbSession, org: CurrentOrg, obligation_id: int
) -> RegulatoryObligation:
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


def _mapping_rows(
    session: DbSession, org: CurrentOrg, mapping_id: int | None = None
) -> list[tuple]:
    stmt = (
        select(
            ObligationControlMapping,
            RegulatoryObligation.name,
            RegulatoryObligation.risk_level,
            Control.name,
        )
        .join(
            RegulatoryObligation,
            ObligationControlMapping.obligation_id == RegulatoryObligation.id,
        )
        .join(Control, ObligationControlMapping.control_id == Control.id)
        .where(RegulatoryObligation.organization_id == org.id)
        .order_by(ObligationControlMapping.id.desc())
    )
    if mapping_id is not None:
        stmt = stmt.where(ObligationControlMapping.id == mapping_id)
    return session.execute(stmt).all()


def _mapping_dict(row: tuple) -> dict:
    mapping, obligation_name, risk_level, control_name = row
    return {
        "id": mapping.id,
        "obligation_id": mapping.obligation_id,
        "obligation_name": obligation_name,
        "risk_level": risk_level,
        "control_id": mapping.control_id,
        "control_name": control_name,
        "mapping_notes": mapping.mapping_notes,
        "weight": mapping.weight,
    }


# ---------------------------------------------------------------------------
# Obligations
# ---------------------------------------------------------------------------


@router.get("/obligations")
def list_obligations(session: DbSession, org: CurrentOrg) -> list[dict]:
    obligations = session.scalars(
        select(RegulatoryObligation)
        .where(RegulatoryObligation.organization_id == org.id)
        .order_by(RegulatoryObligation.created_at.desc(), RegulatoryObligation.name)
    ).all()
    return _serialize_obligations(session, org, list(obligations))


@router.post("/obligations", status_code=status.HTTP_201_CREATED)
def create_obligation(
    payload: ObligationCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    requirement = session.get(RegulatoryRequirement, payload.requirement_id)
    if requirement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found."
        )
    duplicate = session.scalar(
        select(RegulatoryObligation).where(
            RegulatoryObligation.organization_id == org.id,
            RegulatoryObligation.name == payload.name.strip(),
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An obligation with this name already exists.",
        )
    obligation = RegulatoryObligation(
        organization_id=org.id,
        requirement_id=requirement.requirement_id,
        name=payload.name.strip(),
        slug=new_slug(payload.name),
        description=payload.description.strip(),
        risk_level=payload.risk_level,
        is_active=True,
    )
    session.add(obligation)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="obligation.created",
        target_type="obligation",
        target_id=obligation.id,
        status="completed",
        detail={"name": obligation.name, "risk_level": obligation.risk_level},
    )
    session.commit()
    session.refresh(obligation)
    return _serialize_obligations(session, org, [obligation])[0]


@router.patch("/obligations/{obligation_id}")
def update_obligation(
    obligation_id: int,
    payload: ObligationUpdate,
    session: DbSession,
    org: CurrentOrg,
    actor: CurrentUser,
) -> dict:
    obligation = _get_obligation(session, org, obligation_id)
    changes: dict[str, object] = {}
    if payload.description is not None:
        obligation.description = payload.description.strip()
        changes["description"] = obligation.description
    if payload.risk_level is not None:
        obligation.risk_level = payload.risk_level
        changes["risk_level"] = obligation.risk_level
    if payload.is_active is not None:
        obligation.is_active = payload.is_active
        changes["is_active"] = obligation.is_active
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="obligation.updated",
        target_type="obligation",
        target_id=obligation.id,
        status="completed",
        detail={"name": obligation.name, "changes": changes},
    )
    session.commit()
    session.refresh(obligation)
    return _serialize_obligations(session, org, [obligation])[0]


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------


@router.get("/controls")
def list_controls(session: DbSession, org: CurrentOrg) -> list[dict]:
    controls = session.scalars(
        select(Control)
        .where(Control.organization_id == org.id)
        .order_by(Control.name)
    ).all()
    rows = _mapping_rows(session, org)
    names_by_control: dict[int, list[str]] = {}
    for mapping, obligation_name, _risk_level, _control_name in rows:
        names_by_control.setdefault(mapping.control_id, []).append(obligation_name)
    return [
        {
            "id": control.id,
            "name": control.name,
            "created_at": control.created_at,
            "mapping_count": len(names_by_control.get(control.id, [])),
            "mapped_obligations": names_by_control.get(control.id, []),
        }
        for control in controls
    ]


@router.post("/controls", status_code=status.HTTP_201_CREATED)
def create_control(
    payload: ControlCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    duplicate = session.scalar(
        select(Control).where(
            Control.organization_id == org.id,
            Control.name == payload.name.strip(),
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A control with this name already exists.",
        )
    control = Control(
        organization_id=org.id,
        name=payload.name.strip(),
        slug=new_slug(payload.name),
    )
    session.add(control)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="control.created",
        target_type="control",
        target_id=control.id,
        status="completed",
        detail={"name": control.name},
    )
    session.commit()
    session.refresh(control)
    return {
        "id": control.id,
        "name": control.name,
        "created_at": control.created_at,
        "mapping_count": 0,
        "mapped_obligations": [],
    }


# ---------------------------------------------------------------------------
# Obligation-control mappings
# ---------------------------------------------------------------------------


@router.get("/controls/mappings")
def list_mappings(session: DbSession, org: CurrentOrg) -> list[dict]:
    return [_mapping_dict(row) for row in _mapping_rows(session, org)]


@router.post("/controls/mappings", status_code=status.HTTP_201_CREATED)
def create_mapping(
    payload: MappingCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    obligation = _get_obligation(session, org, payload.obligation_id)
    control = session.scalar(
        select(Control).where(
            Control.id == payload.control_id, Control.organization_id == org.id
        )
    )
    if control is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Control not found."
        )
    duplicate = session.scalar(
        select(ObligationControlMapping).where(
            ObligationControlMapping.obligation_id == obligation.id,
            ObligationControlMapping.control_id == control.id,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This control is already mapped to the obligation.",
        )
    mapping = ObligationControlMapping(
        obligation_id=obligation.id,
        control_id=control.id,
        mapping_notes=payload.mapping_notes,
        weight=payload.weight if payload.weight is not None else 1,
    )
    session.add(mapping)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="mapping.created",
        target_type="obligation",
        target_id=obligation.id,
        status="completed",
        detail={"obligation": obligation.name, "control": control.name},
    )
    session.commit()
    rows = _mapping_rows(session, org, mapping.id)
    return _mapping_dict(rows[0])


@router.delete("/controls/mappings/{mapping_id}")
def delete_mapping(
    mapping_id: int, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    rows = _mapping_rows(session, org, mapping_id)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found."
        )
    mapping, obligation_name, _risk_level, control_name = rows[0]
    session.delete(mapping)
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="mapping.deleted",
        target_type="obligation",
        target_id=mapping.obligation_id,
        status="completed",
        detail={"obligation": obligation_name, "control": control_name},
    )
    session.commit()
    return {"deleted": True, "id": mapping_id}

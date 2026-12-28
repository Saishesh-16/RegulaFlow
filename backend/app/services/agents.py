"""Deterministic, offline automation agents.

Phase 1 automation is rule-based and runs locally: no LLM or external service
is required. Every run persists its steps and output payload so automated
processing can be audited end to end.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    AgentRun,
    AgentStep,
    ComplianceGap,
    ObligationControlMapping,
    Organization,
    RegulatoryCircular,
    RegulatoryDocument,
    RegulatoryObligation,
    RegulatoryRequirement,
    User,
)
from app.services.common import record_audit, utcnow

AGENT_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "name": "obligation_derivation",
        "title": "Obligation derivation",
        "description": (
            "Scans current regulatory requirements and identifies those with no active "
            "obligation, proposing a name and risk level for each."
        ),
        "tags": ["regulatory", "obligations", "derivation", "compliance"],
        "examples": [
            "Derive obligations from the current regulatory requirements.",
            "Which current requirements are not covered by an active obligation?",
        ],
        "input_fields": [],
    },
    {
        "name": "gap_triage",
        "title": "Gap triage",
        "description": (
            "Reviews unresolved compliance gaps and prioritises them as critical, high "
            "or medium using remediation deadlines and obligation risk."
        ),
        "tags": ["compliance", "gaps", "triage", "prioritisation", "risk"],
        "examples": [
            "Triage open compliance gaps by deadline and risk.",
            "Which unresolved gaps are overdue or due within 14 days?",
        ],
        "input_fields": [],
    },
    {
        "name": "impact_analysis",
        "title": "Impact analysis",
        "description": (
            "Traces a regulatory document or circular through to affected obligations, "
            "control coverage and requirements that still lack an obligation. Supply "
            "document_id and/or circular_id as a JSON DataPart "
            "(application/json) or in metadata.inputPayload."
        ),
        "tags": ["regulatory", "impact", "obligations", "controls", "documents"],
        "examples": [
            "Assess the impact of a regulatory document on obligations and controls.",
            "Trace affected obligations and control coverage for a circular.",
        ],
        "input_fields": ["document_id", "circular_id"],
    },
)

AGENT_NAMES = tuple(str(item["name"]) for item in AGENT_DEFINITIONS)

_HIGH_RISK_KEYWORDS = (
    "kyc",
    "customer due diligence",
    "money laundering",
    "aml",
    "fraud",
    "cyber",
    "incident",
    "outsourcing",
    "liquidity",
    "capital",
    "grievance",
    "report",
    "board-approved",
    "security",
)


def _obligation_derivation(
    session: Session, organization: Organization
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    """Find current requirements that have no active organization obligation."""
    rows = session.execute(
        select(
            RegulatoryRequirement,
            RegulatoryDocument.title,
            RegulatoryCircular.reference_number,
        )
        .join(
            RegulatoryDocument,
            RegulatoryRequirement.document_id == RegulatoryDocument.document_id,
        )
        .join(
            RegulatoryCircular,
            RegulatoryDocument.circular_id == RegulatoryCircular.circular_id,
            isouter=True,
        )
        .where(RegulatoryRequirement.is_current.is_(True))
        .order_by(RegulatoryCircular.reference_number, RegulatoryRequirement.reference_code)
    ).all()

    covered = set(
        session.scalars(
            select(RegulatoryObligation.requirement_id).where(
                RegulatoryObligation.organization_id == organization.id,
                RegulatoryObligation.is_active.is_(True),
            )
        )
    )

    suggestions: list[dict[str, Any]] = []
    for requirement, document_title, circular_ref in rows:
        if requirement.requirement_id in covered:
            continue
        haystack = (
            f"{requirement.reference_code} {requirement.section_reference or ''} "
            f"{requirement.clause_text}"
        ).lower()
        risk = "high" if any(word in haystack for word in _HIGH_RISK_KEYWORDS) else "medium"
        section = requirement.section_reference or requirement.reference_code
        suggested_name = f"Comply with {section} – {document_title}"[:240]
        suggestions.append(
            {
                "requirement_id": str(requirement.requirement_id),
                "reference_code": requirement.reference_code,
                "section_reference": requirement.section_reference,
                "document_title": document_title,
                "circular_reference": circular_ref,
                "suggested_name": suggested_name,
                "risk_level": risk,
                "clause_excerpt": requirement.clause_text[:180],
            }
        )

    total = len(rows)
    uncovered = len(suggestions)
    output: dict[str, Any] = {
        "agent": "obligation_derivation",
        "total_current_requirements": total,
        "covered_requirements": total - uncovered,
        "uncovered_requirements": uncovered,
        "suggestions": suggestions,
    }
    steps = [
        ("load_requirements", {"current_requirements": total}),
        (
            "match_existing_obligations",
            {"covered": total - uncovered, "uncovered": uncovered},
        ),
        ("draft_obligations", {"suggestions": uncovered}),
    ]
    return steps, output


def _gap_triage(
    session: Session, organization: Organization
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    """Prioritise unresolved compliance gaps by deadline and obligation risk."""
    now = utcnow()
    soon = now + timedelta(days=14)
    rows = session.execute(
        select(
            ComplianceGap,
            RegulatoryObligation.name,
            RegulatoryObligation.risk_level,
        )
        .join(RegulatoryObligation, ComplianceGap.obligation_id == RegulatoryObligation.id)
        .where(
            ComplianceGap.organization_id == organization.id,
            ComplianceGap.is_resolved.is_(False),
        )
        .order_by(ComplianceGap.remediation_deadline.asc().nullslast())
    ).all()

    items: list[dict[str, Any]] = []
    overdue = 0
    due_soon = 0
    for gap, obligation_name, risk_level in rows:
        deadline = gap.remediation_deadline
        if deadline is not None and deadline < now:
            priority = "critical"
            overdue += 1
        elif deadline is not None and deadline <= soon:
            priority = "high"
            due_soon += 1
        elif (risk_level or "").lower() == "high":
            priority = "high"
        else:
            priority = "medium"
        items.append(
            {
                "gap_id": gap.id,
                "name": gap.name,
                "obligation_name": obligation_name,
                "risk_level": risk_level,
                "priority": priority,
                "remediation_deadline": deadline.isoformat() if deadline else None,
                "days_to_deadline": (deadline - now).days if deadline else None,
            }
        )

    output: dict[str, Any] = {
        "agent": "gap_triage",
        "open_gaps": len(rows),
        "overdue": overdue,
        "due_soon": due_soon,
        "items": items,
    }
    steps = [
        ("load_open_gaps", {"open_gaps": len(rows)}),
        (
            "prioritise_by_deadline",
            {
                "overdue": overdue,
                "due_within_14_days": due_soon,
                "critical_or_high": sum(
                    1 for item in items if item["priority"] in ("critical", "high")
                ),
            },
        ),
    ]
    return steps, output


def _impact_analysis(
    session: Session, organization: Organization, payload: dict[str, Any]
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    """Trace a document or circular scope through to obligations and controls."""
    scope: dict[str, Any] = {"document_id": None, "circular_id": None}
    stmt = (
        select(RegulatoryRequirement, RegulatoryDocument.title)
        .join(
            RegulatoryDocument,
            RegulatoryRequirement.document_id == RegulatoryDocument.document_id,
        )
        .where(RegulatoryRequirement.is_current.is_(True))
    )

    document_id = payload.get("document_id")
    if document_id:
        try:
            doc_uuid = UUID(str(document_id))
        except ValueError as exc:
            raise ValueError("document_id must be a valid UUID.") from exc
        document = session.get(RegulatoryDocument, doc_uuid)
        if document is None:
            raise ValueError("Document not found.")
        stmt = stmt.where(RegulatoryRequirement.document_id == doc_uuid)
        scope["document_id"] = str(doc_uuid)
        scope["document_title"] = document.title

    circular_id = payload.get("circular_id")
    if circular_id:
        try:
            circ_uuid = UUID(str(circular_id))
        except ValueError as exc:
            raise ValueError("circular_id must be a valid UUID.") from exc
        circular = session.get(RegulatoryCircular, circ_uuid)
        if circular is None:
            raise ValueError("Circular not found.")
        stmt = stmt.where(RegulatoryDocument.circular_id == circ_uuid)
        scope["circular_id"] = str(circ_uuid)
        scope["circular_reference"] = circular.reference_number

    requirement_rows = session.execute(
        stmt.order_by(RegulatoryDocument.title, RegulatoryRequirement.reference_code)
    ).all()
    requirement_ids = [requirement.requirement_id for requirement, _ in requirement_rows]

    affected: list[dict[str, Any]] = []
    covered_requirement_ids: set[UUID] = set()
    if requirement_ids:
        obligation_rows = session.execute(
            select(RegulatoryObligation, RegulatoryRequirement.reference_code)
            .join(
                RegulatoryRequirement,
                RegulatoryObligation.requirement_id == RegulatoryRequirement.requirement_id,
            )
            .where(
                RegulatoryObligation.organization_id == organization.id,
                RegulatoryObligation.is_active.is_(True),
                RegulatoryObligation.requirement_id.in_(requirement_ids),
            )
            .order_by(RegulatoryObligation.name)
        ).all()
        obligation_ids = [obligation.id for obligation, _ in obligation_rows]
        mapping_counts: dict[int, int] = {}
        if obligation_ids:
            mapping_counts = {
                int(obligation_id): int(count)
                for obligation_id, count in session.execute(
                    select(
                        ObligationControlMapping.obligation_id,
                        func.count(ObligationControlMapping.id),
                    )
                    .where(ObligationControlMapping.obligation_id.in_(obligation_ids))
                    .group_by(ObligationControlMapping.obligation_id)
                ).all()
            }
        for obligation, requirement_reference in obligation_rows:
            covered_requirement_ids.add(obligation.requirement_id)
            control_count = mapping_counts.get(obligation.id, 0)
            affected.append(
                {
                    "obligation_id": obligation.id,
                    "obligation_name": obligation.name,
                    "requirement_reference": requirement_reference,
                    "risk_level": obligation.risk_level,
                    "control_count": control_count,
                    "covered": control_count > 0,
                }
            )

    uncovered_requirements = [
        {
            "requirement_id": str(requirement.requirement_id),
            "reference_code": requirement.reference_code,
            "document_title": document_title,
        }
        for requirement, document_title in requirement_rows
        if requirement.requirement_id not in covered_requirement_ids
    ]

    output: dict[str, Any] = {
        "agent": "impact_analysis",
        "scope": scope,
        "requirements_in_scope": len(requirement_rows),
        "affected_obligations": affected,
        "unmapped_obligation_count": sum(1 for item in affected if not item["covered"]),
        "requirements_without_obligation": uncovered_requirements,
    }
    steps = [
        (
            "resolve_scope",
            {
                "requirements_in_scope": len(requirement_rows),
                "scope": scope,
            },
        ),
        ("trace_obligations", {"affected_obligations": len(affected)}),
        (
            "check_control_coverage",
            {
                "unmapped_obligations": output["unmapped_obligation_count"],
                "requirements_without_obligation": len(uncovered_requirements),
            },
        ),
    ]
    return steps, output


def execute_agent_run(
    session: Session,
    *,
    organization: Organization,
    actor: User,
    agent_name: str,
    input_payload: dict[str, Any] | None = None,
) -> AgentRun:
    """Execute a deterministic agent synchronously and persist the run."""
    payload = input_payload or {}
    started_at = utcnow()
    run = AgentRun(
        organization_id=organization.id,
        user_id=actor.id,
        agent_name=agent_name,
        status="running",
        input_payload=payload,
        started_at=started_at,
    )
    session.add(run)
    session.flush()

    try:
        if agent_name == "obligation_derivation":
            steps, output = _obligation_derivation(session, organization)
        elif agent_name == "gap_triage":
            steps, output = _gap_triage(session, organization)
        elif agent_name == "impact_analysis":
            steps, output = _impact_analysis(session, organization, payload)
        else:
            raise ValueError(f"Unknown agent '{agent_name}'.")

        for step_name, output_data in steps:
            now = utcnow()
            session.add(
                AgentStep(
                    run_id=run.run_id,
                    organization_id=organization.id,
                    step_name=step_name,
                    status="completed",
                    output_data=output_data,
                    started_at=now,
                    completed_at=now,
                )
            )
        run.status = "completed"
        run.output_payload = output
        run.completed_at = utcnow()
        record_audit(
            session,
            organization_id=organization.id,
            user_id=actor.id,
            action="agent_run.completed",
            target_type="agent_run",
            target_id=run.run_id,
            status="completed",
            detail={"agent_name": agent_name},
        )
        session.commit()
        session.refresh(run)
        return run
    except ValueError as exc:
        session.rollback()
        failed = AgentRun(
            organization_id=organization.id,
            user_id=actor.id,
            agent_name=agent_name,
            status="failed",
            input_payload=payload,
            output_payload={"error": str(exc)},
            started_at=started_at,
            completed_at=utcnow(),
        )
        session.add(failed)
        session.flush()
        record_audit(
            session,
            organization_id=organization.id,
            user_id=actor.id,
            action="agent_run.failed",
            target_type="agent_run",
            target_id=failed.run_id,
            status="failed",
            detail={"agent_name": agent_name, "error": str(exc)},
        )
        session.commit()
        raise

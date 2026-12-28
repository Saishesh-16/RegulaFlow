"""Automation agent run endpoints."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import AgentRun, AgentStep, User
from app.services.agents import AGENT_DEFINITIONS, execute_agent_run

router = APIRouter(prefix="/agents", tags=["automation"])

AgentName = Literal["obligation_derivation", "gap_triage", "impact_analysis"]


class AgentRunCreate(BaseModel):
    agent_name: AgentName = "obligation_derivation"
    input_payload: dict[str, Any] = Field(default_factory=dict)


@router.get("/catalog")
def agent_catalog() -> list[dict]:
    """List the deterministic agents and the inputs they accept."""
    return [
        {
            "name": item["name"],
            "title": item["title"],
            "description": item["description"],
            "tags": list(item["tags"]),
            "examples": list(item["examples"]),
            "input_fields": list(item["input_fields"]),
            "protocols": ["rest", "a2a"],
        }
        for item in AGENT_DEFINITIONS
    ]


def _step_dict(step: AgentStep) -> dict:
    return {
        "step_id": step.step_id,
        "step_name": step.step_name,
        "status": step.status,
        "output_data": step.output_data,
        "error_message": step.error_message,
        "started_at": step.started_at,
        "completed_at": step.completed_at,
    }


@router.get("/runs")
def list_runs(session: DbSession, org: CurrentOrg) -> list[dict]:
    rows = session.execute(
        select(AgentRun, User.full_name)
        .outerjoin(User, AgentRun.user_id == User.id)
        .where(AgentRun.organization_id == org.id)
        .order_by(AgentRun.started_at.desc())
    ).all()
    run_ids = [agent_run.run_id for agent_run, _user_name in rows]
    step_counts: dict[UUID, int] = {}
    if run_ids:
        for step in session.scalars(
            select(AgentStep).where(AgentStep.run_id.in_(run_ids))
        ).all():
            step_counts[step.run_id] = step_counts.get(step.run_id, 0) + 1
    return [
        {
            "run_id": agent_run.run_id,
            "agent_name": agent_run.agent_name,
            "status": agent_run.status,
            "user_id": agent_run.user_id,
            "user_name": user_name,
            "input_payload": agent_run.input_payload,
            "output_payload": agent_run.output_payload,
            "started_at": agent_run.started_at,
            "completed_at": agent_run.completed_at,
            "step_count": step_counts.get(agent_run.run_id, 0),
        }
        for agent_run, user_name in rows
    ]


@router.get("/runs/{run_id}")
def get_run(run_id: UUID, session: DbSession, org: CurrentOrg) -> dict:
    row = session.execute(
        select(AgentRun, User.full_name)
        .outerjoin(User, AgentRun.user_id == User.id)
        .where(AgentRun.run_id == run_id, AgentRun.organization_id == org.id)
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Agent run not found."
        )
    agent_run, user_name = row
    steps = session.scalars(
        select(AgentStep)
        .where(AgentStep.run_id == agent_run.run_id)
        .order_by(AgentStep.step_id)
    ).all()
    return {
        "run_id": agent_run.run_id,
        "agent_name": agent_run.agent_name,
        "status": agent_run.status,
        "user_id": agent_run.user_id,
        "user_name": user_name,
        "input_payload": agent_run.input_payload,
        "output_payload": agent_run.output_payload,
        "started_at": agent_run.started_at,
        "completed_at": agent_run.completed_at,
        "step_count": len(steps),
        "steps": [_step_dict(step) for step in steps],
    }


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    payload: AgentRunCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    try:
        agent_run = execute_agent_run(
            session,
            organization=org,
            actor=actor,
            agent_name=payload.agent_name,
            input_payload=payload.input_payload,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    steps = session.scalars(
        select(AgentStep)
        .where(AgentStep.run_id == agent_run.run_id)
        .order_by(AgentStep.step_id)
    ).all()
    return {
        "run_id": agent_run.run_id,
        "agent_name": agent_run.agent_name,
        "status": agent_run.status,
        "user_id": agent_run.user_id,
        "user_name": actor.full_name,
        "input_payload": agent_run.input_payload,
        "output_payload": agent_run.output_payload,
        "started_at": agent_run.started_at,
        "completed_at": agent_run.completed_at,
        "step_count": len(steps),
        "steps": [_step_dict(step) for step in steps],
    }

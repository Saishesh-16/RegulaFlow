"""Regulatory library endpoints: circulars, documents, requirements, relationships."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentOrg, CurrentUser, DbSession
from app.models import (
    DocumentVersion,
    RegulatoryCircular,
    RegulatoryDocument,
    RegulatoryObligation,
    RegulatoryRelationship,
    RegulatoryRequirement,
)
from app.services.common import record_audit

router = APIRouter(prefix="/library", tags=["library"])


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class CircularCreate(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    reference_number: str = Field(min_length=2, max_length=200)
    publication_date: datetime | None = None
    effective_date: datetime | None = None
    summary: str | None = None
    url: str | None = Field(default=None, max_length=500)


class DocumentCreate(BaseModel):
    circular_id: UUID
    title: str = Field(min_length=3, max_length=500)
    reference_code: str | None = Field(default=None, max_length=200)
    publication_date: datetime | None = None
    effective_date: datetime | None = None
    is_public_domain: bool = True


class RequirementCreate(BaseModel):
    document_id: UUID
    reference_code: str = Field(min_length=1, max_length=200)
    clause_text: str = Field(min_length=5)
    section_reference: str | None = Field(default=None, max_length=200)


class RelationshipCreate(BaseModel):
    source_requirement_id: UUID
    target_requirement_id: UUID
    relationship_type: str = Field(min_length=2, max_length=80)


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def _circular_dict(
    circular: RegulatoryCircular, document_count: int = 0, requirement_count: int = 0
) -> dict:
    return {
        "circular_id": circular.circular_id,
        "title": circular.title,
        "reference_number": circular.reference_number,
        "publication_date": circular.publication_date,
        "effective_date": circular.effective_date,
        "summary": circular.summary,
        "url": circular.url,
        "is_active": circular.is_active,
        "document_count": document_count,
        "requirement_count": requirement_count,
    }


def _requirement_dict(
    requirement: RegulatoryRequirement,
    document_title: str | None,
    circular_reference: str | None,
    obligation_count: int = 0,
) -> dict:
    return {
        "requirement_id": requirement.requirement_id,
        "document_id": requirement.document_id,
        "document_title": document_title,
        "circular_reference": circular_reference,
        "reference_code": requirement.reference_code,
        "section_reference": requirement.section_reference,
        "clause_text": requirement.clause_text,
        "is_current": requirement.is_current,
        "obligation_count": obligation_count,
        "created_at": requirement.created_at,
    }


def _document_dict(
    document: RegulatoryDocument,
    circular: RegulatoryCircular | None,
    requirement_count: int,
    version_number: int | None,
) -> dict:
    return {
        "document_id": document.document_id,
        "circular_id": document.circular_id,
        "circular_title": circular.title if circular else None,
        "circular_reference": circular.reference_number if circular else None,
        "title": document.title,
        "reference_code": document.reference_code,
        "publication_date": document.publication_date,
        "effective_date": document.effective_date,
        "is_public_domain": document.is_public_domain,
        "is_active": document.is_active,
        "requirement_count": requirement_count,
        "current_version": version_number,
        "created_at": document.created_at,
    }


def _load_requirement(
    session: DbSession, requirement_id: UUID
) -> RegulatoryRequirement:
    requirement = session.get(RegulatoryRequirement, requirement_id)
    if requirement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found."
        )
    return requirement


def _requirement_context(
    session: DbSession, requirement: RegulatoryRequirement
) -> tuple[str | None, str | None]:
    row = session.execute(
        select(RegulatoryDocument.title, RegulatoryCircular.reference_number)
        .join(
            RegulatoryCircular,
            RegulatoryDocument.circular_id == RegulatoryCircular.circular_id,
            isouter=True,
        )
        .where(RegulatoryDocument.document_id == requirement.document_id)
    ).first()
    if row is None:
        return None, None
    return row[0], row[1]


# ---------------------------------------------------------------------------
# Circulars
# ---------------------------------------------------------------------------


@router.get("/circulars")
def list_circulars(session: DbSession) -> list[dict]:
    circulars = session.scalars(
        select(RegulatoryCircular).order_by(
            RegulatoryCircular.publication_date.desc().nullslast(),
            RegulatoryCircular.title,
        )
    ).all()
    documents = session.scalars(select(RegulatoryDocument)).all()
    requirements = session.scalars(select(RegulatoryRequirement)).all()
    doc_counts = Counter(doc.circular_id for doc in documents)
    doc_circular = {doc.document_id: doc.circular_id for doc in documents}
    req_counts = Counter(doc_circular[req.document_id] for req in requirements)
    return [
        _circular_dict(circular, doc_counts[circular.circular_id], req_counts[circular.circular_id])
        for circular in circulars
    ]


@router.post("/circulars", status_code=status.HTTP_201_CREATED)
def create_circular(
    payload: CircularCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    circular = RegulatoryCircular(
        title=payload.title.strip(),
        reference_number=payload.reference_number.strip(),
        publication_date=payload.publication_date,
        effective_date=payload.effective_date,
        summary=payload.summary,
        url=payload.url,
        is_active=True,
    )
    session.add(circular)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="circular.ingested",
        target_type="circular",
        target_id=circular.circular_id,
        status="completed",
        detail={"reference_number": circular.reference_number, "title": circular.title},
    )
    session.commit()
    session.refresh(circular)
    return _circular_dict(circular)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


@router.get("/documents")
def list_documents(
    session: DbSession,
    circular_id: Annotated[UUID | None, Query()] = None,
) -> list[dict]:
    rows = session.execute(
        select(RegulatoryDocument, RegulatoryCircular)
        .join(
            RegulatoryCircular,
            RegulatoryDocument.circular_id == RegulatoryCircular.circular_id,
            isouter=True,
        )
        .order_by(RegulatoryDocument.created_at.desc())
    ).all()
    documents = session.scalars(select(RegulatoryDocument)).all()
    doc_ids = [doc.document_id for doc in documents]
    requirement_counts = Counter(
        requirement.document_id
        for requirement in session.scalars(
            select(RegulatoryRequirement).where(RegulatoryRequirement.is_current.is_(True))
        ).all()
    )
    versions = (
        session.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id.in_(doc_ids))
        ).all()
        if doc_ids
        else []
    )
    current_versions: dict[UUID, int] = {}
    for version in versions:
        doc_id = version.document_id
        current_versions[doc_id] = max(current_versions.get(doc_id, 0), version.version_number)

    result = []
    for document, circular in rows:
        if circular_id is not None and document.circular_id != circular_id:
            continue
        result.append(
            _document_dict(
                document,
                circular,
                requirement_counts[document.document_id],
                current_versions.get(document.document_id),
            )
        )
    return result


@router.get("/documents/{document_id}")
def get_document(document_id: UUID, session: DbSession) -> dict:
    document = session.get(RegulatoryDocument, document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found."
        )
    circular = session.get(RegulatoryCircular, document.circular_id)
    versions = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.document_id)
        .order_by(DocumentVersion.version_number.desc())
    ).all()
    requirements = session.scalars(
        select(RegulatoryRequirement)
        .where(RegulatoryRequirement.document_id == document.document_id)
        .order_by(RegulatoryRequirement.reference_code)
    ).all()
    payload = _document_dict(
        document,
        circular,
        sum(1 for requirement in requirements if requirement.is_current),
        versions[0].version_number if versions else None,
    )
    payload["versions"] = [
        {
            "version_id": version.version_id,
            "version_number": version.version_number,
            "is_current": version.is_current,
            "version_created_at": version.version_created_at,
        }
        for version in versions
    ]
    payload["requirements"] = [
        _requirement_dict(
            requirement,
            document.title,
            circular.reference_number if circular else None,
            sum(
                1
                for obligation in session.scalars(
                    select(RegulatoryObligation).where(
                        RegulatoryObligation.requirement_id == requirement.requirement_id
                    )
                ).all()
            ),
        )
        for requirement in requirements
    ]
    return payload


@router.post("/documents", status_code=status.HTTP_201_CREATED)
def create_document(
    payload: DocumentCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    circular = session.get(RegulatoryCircular, payload.circular_id)
    if circular is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Circular not found."
        )
    document = RegulatoryDocument(
        circular_id=circular.circular_id,
        title=payload.title.strip(),
        reference_code=payload.reference_code,
        publication_date=payload.publication_date or circular.publication_date,
        effective_date=payload.effective_date or circular.effective_date,
        is_public_domain=payload.is_public_domain,
        is_active=True,
    )
    session.add(document)
    session.flush()
    version = DocumentVersion(
        document_id=document.document_id, version_number=1, is_current=True
    )
    session.add(version)
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="document.created",
        target_type="document",
        target_id=document.document_id,
        status="completed",
        detail={"title": document.title, "circular": circular.reference_number},
    )
    session.commit()
    session.refresh(document)
    return _document_dict(document, circular, 0, 1)


# ---------------------------------------------------------------------------
# Requirements
# ---------------------------------------------------------------------------


@router.get("/requirements")
def list_requirements(
    session: DbSession,
    org: CurrentOrg,
    document_id: Annotated[UUID | None, Query()] = None,
) -> list[dict]:
    stmt = (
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
        .order_by(RegulatoryRequirement.created_at.desc(), RegulatoryRequirement.reference_code)
    )
    if document_id is not None:
        stmt = stmt.where(RegulatoryRequirement.document_id == document_id)
    rows = session.execute(stmt).all()

    obligation_counts = Counter(
        session.scalars(
            select(RegulatoryObligation.requirement_id).where(
                RegulatoryObligation.organization_id == org.id
            )
        )
    )
    return [
        _requirement_dict(
            requirement, document_title, circular_reference,
            obligation_counts[requirement.requirement_id],
        )
        for requirement, document_title, circular_reference in rows
    ]


@router.post("/requirements", status_code=status.HTTP_201_CREATED)
def create_requirement(
    payload: RequirementCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    document = session.get(RegulatoryDocument, payload.document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found."
        )
    duplicate = session.scalar(
        select(RegulatoryRequirement).where(
            RegulatoryRequirement.document_id == document.document_id,
            RegulatoryRequirement.reference_code == payload.reference_code.strip(),
            RegulatoryRequirement.is_current.is_(True),
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A current requirement with reference "
                f"'{payload.reference_code.strip()}' already exists for this document."
            ),
        )
    requirement = RegulatoryRequirement(
        document_id=document.document_id,
        reference_code=payload.reference_code.strip(),
        clause_text=payload.clause_text.strip(),
        section_reference=payload.section_reference,
        is_current=True,
    )
    session.add(requirement)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="requirement.extracted",
        target_type="requirement",
        target_id=requirement.requirement_id,
        status="completed",
        detail={"reference_code": requirement.reference_code, "document": document.title},
    )
    session.commit()
    session.refresh(requirement)
    circular = session.get(RegulatoryCircular, document.circular_id)
    return _requirement_dict(
        requirement, document.title, circular.reference_number if circular else None
    )


# ---------------------------------------------------------------------------
# Requirement relationships
# ---------------------------------------------------------------------------


@router.get("/relationships")
def list_relationships(session: DbSession) -> list[dict]:
    source = aliased(RegulatoryRequirement)
    target = aliased(RegulatoryRequirement)
    rows = session.execute(
        select(RegulatoryRelationship, source.reference_code, target.reference_code)
        .join(source, RegulatoryRelationship.source_requirement_id == source.requirement_id)
        .join(target, RegulatoryRelationship.target_requirement_id == target.requirement_id)
        .order_by(RegulatoryRelationship.created_at.desc())
    ).all()
    return [
        {
            "relationship_id": relationship.relationship_id,
            "source_requirement_id": relationship.source_requirement_id,
            "source_reference": source_reference,
            "target_requirement_id": relationship.target_requirement_id,
            "target_reference": target_reference,
            "relationship_type": relationship.relationship_type,
            "created_at": relationship.created_at,
        }
        for relationship, source_reference, target_reference in rows
    ]


@router.post("/relationships", status_code=status.HTTP_201_CREATED)
def create_relationship(
    payload: RelationshipCreate, session: DbSession, org: CurrentOrg, actor: CurrentUser
) -> dict:
    if payload.source_requirement_id == payload.target_requirement_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A requirement cannot be related to itself.",
        )
    source = _load_requirement(session, payload.source_requirement_id)
    target = _load_requirement(session, payload.target_requirement_id)
    relationship = RegulatoryRelationship(
        source_requirement_id=source.requirement_id,
        target_requirement_id=target.requirement_id,
        relationship_type=payload.relationship_type.strip(),
    )
    session.add(relationship)
    session.flush()
    record_audit(
        session,
        organization_id=org.id,
        user_id=actor.id,
        action="relationship.created",
        target_type="requirement",
        target_id=source.requirement_id,
        status="completed",
        detail={
            "relationship_type": relationship.relationship_type,
            "source": source.reference_code,
            "target": target.reference_code,
        },
    )
    session.commit()
    session.refresh(relationship)
    return {
        "relationship_id": relationship.relationship_id,
        "source_requirement_id": relationship.source_requirement_id,
        "source_reference": source.reference_code,
        "target_requirement_id": relationship.target_requirement_id,
        "target_reference": target.reference_code,
        "relationship_type": relationship.relationship_type,
        "created_at": relationship.created_at,
    }

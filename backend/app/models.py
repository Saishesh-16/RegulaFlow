"""SQLAlchemy 2.x models for RegulaFlow.

This module defines all ORM models and a shared MetaData object that
Alembic's env.py can import for ``target_metadata``.
"""

from __future__ import annotations

from sqlalchemy import (
    TIMESTAMP,
    UUID,
    Boolean,
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


# ---------------------------------------------------------------------------
# Helper mixins
# ---------------------------------------------------------------------------


class TimestampsMixin:
    """Added `created_at` and `updated_at` columns to every model."""

    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        server_onupdate=func.now(),
        nullable=False,
    )


class NameSlugModel:
    """Mixin providing `name` and `slug` columns with basic constraints."""

    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)


# ---------------------------------------------------------------------------
# Core identity domain
# ---------------------------------------------------------------------------


class Organization(Base, TimestampsMixin, NameSlugModel):
    """Organizational unit (tenant). No RLS on this table by design — it is
    the tenant anchor referenced by composite foreign keys."""

    __tablename__ = "organizations"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_organizations_slug", "slug"),
        Index("ix_organizations_is_active", "is_active"),
    )


class User(Base, TimestampsMixin):
    """Global user identity. No RLS — enforced at the application layer."""

    __tablename__ = "users"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    email = Column(String(255), unique=True, nullable=False)
    full_name = Column(String(255), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    default_organization_id = Column(
        UUID(as_uuid=True), nullable=True
    )  # hint only; actual tenant from SET LOCAL

    __table_args__ = (
        Index("ix_users_email", "email"),
        Index("ix_users_is_active", "is_active"),
    )


class OrganizationMembership(Base, TimestampsMixin):
    """Membership links a user to an organization with a role."""

    __tablename__ = "organization_memberships"

    id = Column(UUID(as_uuid=True), primary_key=True, default=func.gen_random_uuid())
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=False)
    role_id = Column(UUID(as_uuid=True), nullable=True)

    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        ForeignKeyConstraint(["user_id"], ["users.id"]),
        ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="SET NULL"),
        Index(
            "ix_org_memberships_org_user",
            "organization_id",
            "user_id",
            unique=True,
        ),
        Index("ix_org_memberships_org_id", "organization_id"),
        Index("ix_org_memberships_user_id", "user_id"),
        Index("ix_org_memberships_is_active", "is_active"),
    )


class Role(Base, TimestampsMixin, NameSlugModel):
    """Role belongs to exactly one organization."""

    __tablename__ = "roles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=func.gen_random_uuid())
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
        ),
        Index("ix_roles_org_name", "organization_id", "name", unique=True),
        Index("ix_roles_org_id", "organization_id"),
    )


class Permission(Base):
    """Global permission catalogue — not tenant-scoped."""

    __tablename__ = "permissions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(120), unique=True, nullable=False)
    description = Column(Text, nullable=True)


class RolePermission(Base):
    """Many-to-many link between roles and permissions."""

    __tablename__ = "role_permissions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    role_id = Column(UUID(as_uuid=True), nullable=False)
    permission_id = Column(Integer, nullable=False)

    __table_args__ = (
        Index("ix_role_permissions_role_id", "role_id"),
        Index("ix_role_permissions_permission_id", "permission_id"),
        UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
    )


# ---------------------------------------------------------------------------
# Refresh-token domain (tenant-scoped, RLS-protected)
# ---------------------------------------------------------------------------


class RefreshTokenFamily(Base, TimestampsMixin):
    """One family = one user+organization membership at creation time.

    The `organization_id` column is the authoritative tenant column.
    RLS policy `pol_app_tenant` scopes all queries to the
    `app.current_organization_id` setting.
    """

    __tablename__ = "refresh_token_families"

    family_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    organization_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # denormalized; enforced by composite FK
    user_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to users.id
    membership_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to organization_memberships.id

    is_revoked = Column(Boolean, nullable=False, default=False)
    revoked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    revocation_reason = Column(String(80), nullable=True)
    current_rotation_counter = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index(
            "ix_refresh_token_families_org_family",
            "organization_id",
            "family_id",
            unique=True,
        ),
        Index("ix_refresh_token_families_user_id", "user_id"),
        Index("ix_refresh_token_families_is_revoked", "is_revoked"),
        ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        ForeignKeyConstraint(["user_id"], ["users.id"]),
        ForeignKeyConstraint(["membership_id"], ["organization_memberships.id"]),
    )


class RefreshToken(Base, TimestampsMixin):
    """A refresh token belonging to a family.

    `organization_id` is denormalized — it must match
    `refresh_token_families.organization_id` for the same `family_id`.
    A composite foreign key enforces this invariant.
    RLS policy `pol_app_tenant` scopes queries to
    `app.current_organization_id`.
    """

    __tablename__ = "refresh_tokens"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    family_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to refresh_token_families.family_id
    organization_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # denormalized; must equal family's org_id

    token_hash = Column(String(256), unique=True, nullable=False)
    rotation_counter = Column(Integer, nullable=False, default=0)
    is_revoked = Column(Boolean, nullable=False, default=False)
    revoked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    revocation_reason = Column(String(80), nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    issued_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_refresh_tokens_hash", "token_hash"),
        Index("ix_refresh_tokens_family_org", "family_id", "organization_id"),
        Index("ix_refresh_tokens_family_org_active", "family_id", "organization_id", "is_revoked"),
        ForeignKeyConstraint(
            ["organization_id", "family_id"],
            ["refresh_token_families.organization_id", "refresh_token_families.family_id"],
            ondelete="RESTRICT",
        ),
    )


# ---------------------------------------------------------------------------
# Shared regulatory domain (platform-owned, read-only for app)
# ---------------------------------------------------------------------------


class RegulatoryCircular(Base):
    """An RBI circular/notification/publication."""

    __tablename__ = "regulatory_circulars"

    circular_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    title = Column(String(500), nullable=False)
    reference_number = Column(String(200), nullable=False)
    publication_date = Column(TIMESTAMP(timezone=True), nullable=True)
    effective_date = Column(TIMESTAMP(timezone=True), nullable=True)
    summary = Column(Text, nullable=True)
    url = Column(String(500), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_circulars_reference", "reference_number"),
        Index("ix_circulars_active", "is_active"),
    )


class RegulatoryDocument(Base, TimestampsMixin):
    """A parsed regulatory document derived from a circular."""

    __tablename__ = "regulatory_documents"

    document_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    circular_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to regulatory_circulars.circular_id
    title = Column(String(500), nullable=False)
    reference_code = Column(String(200), nullable=True)
    publication_date = Column(TIMESTAMP(timezone=True), nullable=True)
    effective_date = Column(TIMESTAMP(timezone=True), nullable=True)
    copyright_notice = Column(String(500), nullable=True)
    is_public_domain = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_documents_circular", "circular_id"),
        Index("ix_documents_reference", "reference_code"),
        Index("ix_documents_active", "is_active"),
    )


class DocumentVersion(Base, TimestampsMixin):
    """A version of a regulatory document."""

    __tablename__ = "document_versions"

    version_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    document_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to regulatory_documents.document_id
    version_number = Column(Integer, nullable=False)
    version_created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    superseded_at = Column(TIMESTAMP(timezone=True), nullable=True)
    is_current = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_versions_document", "document_id"),
        Index("ix_versions_current", "document_id", "is_current"),
    )


class DocumentChunk(Base, TimestampsMixin):
    """A chunk of text from a document version, with page range and optional embedding."""

    __tablename__ = "document_chunks"

    chunk_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    version_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to document_versions.version_id
    chunk_index = Column(Integer, nullable=False)
    page_start = Column(Integer, nullable=False)
    page_end = Column(Integer, nullable=False)
    section_reference = Column(String(200), nullable=True)
    content = Column(Text, nullable=False)
    token_count = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("ix_chunks_version", "version_id"),
        Index("ix_chunks_page_range", "page_start", "page_end"),
        Index("ix_chunks_section", "section_reference"),
    )


class RegulatoryRequirement(Base, TimestampsMixin):
    """A regulatory requirement extracted from a document/chunk."""

    __tablename__ = "regulatory_requirements"

    requirement_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    document_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to regulatory_documents.document_id
    reference_code = Column(String(200), nullable=False)  # NOT NULL
    clause_text = Column(Text, nullable=False)
    section_reference = Column(String(200), nullable=True)
    is_current = Column(Boolean, nullable=False, default=True)
    previous_version_id = Column(
        UUID(as_uuid=True), nullable=True
    )  # self-referencing FK for version history

    __table_args__ = (
        # At-most-one-current per document
        UniqueConstraint(
            "document_id",
            "reference_code",
            "is_current",
            name="uq_requirements_document_current",
            deferrable=True,
            initially="IMMEDIATE",
        ),
        Index("ix_requirements_document", "document_id"),
        Index("ix_requirements_current", "is_current"),
        Index("ix_requirements_previous", "previous_version_id"),
    )


class RegulatoryRelationship(Base):
    """Cross-reference between requirements (e.g. derived-from, amends)."""

    __tablename__ = "regulatory_relationships"

    relationship_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    source_requirement_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to regulatory_requirements.requirement_id
    target_requirement_id = Column(
        UUID(as_uuid=True), nullable=False
    )  # FK to regulatory_requirements.requirement_id
    relationship_type = Column(String(80), nullable=False)  # e.g. "amends", "derives_from"
    created_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["source_requirement_id"],
            ["regulatory_requirements.requirement_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["target_requirement_id"],
            ["regulatory_requirements.requirement_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_relationships_source", "source_requirement_id"),
        Index("ix_relationships_target", "target_requirement_id"),
    )


# ---------------------------------------------------------------------------
# Bank context domain (tenant-scoped, RLS-protected)
# ---------------------------------------------------------------------------


class Department(Base, TimestampsMixin, NameSlugModel):
    """Department within an organization."""

    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("ix_departments_org", "organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_dept_org_name"),
    )


class Product(Base, TimestampsMixin, NameSlugModel):
    """Product offered by an organization."""

    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("ix_products_org", "organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_prod_org_name"),
    )


class Process(Base, TimestampsMixin, NameSlugModel):
    """Process within an organization's product scope."""

    __tablename__ = "processes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    product_id = Column(Integer, nullable=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("ix_processes_org", "organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_process_org_name"),
    )


class Policy(Base, TimestampsMixin, NameSlugModel):
    """Policy within an organization."""

    __tablename__ = "policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("ix_policies_org", "organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_policy_org_name"),
    )


class PolicyVersion(Base, TimestampsMixin):
    """A version of a policy."""

    __tablename__ = "policy_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_id = Column(Integer, nullable=False)
    version_number = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    effective_date = Column(TIMESTAMP(timezone=True), nullable=True)
    is_current = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        ForeignKeyConstraint(["policy_id"], ["policies.id"], ondelete="CASCADE"),
        Index("ix_policy_versions_policy", "policy_id"),
        Index("ix_policy_versions_current", "policy_id", "is_current"),
    )


class Control(Base, TimestampsMixin, NameSlugModel):
    """Control within an organization."""

    __tablename__ = "controls"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), unique=True, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        Index("ix_controls_org", "organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_control_org_name"),
    )


class ObligationControlMapping(Base):
    """Maps a control to a regulatory obligation."""

    __tablename__ = "obligation_control_mappings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    obligation_id = Column(Integer, nullable=False)
    control_id = Column(Integer, nullable=False)
    mapping_notes = Column(Text, nullable=True)
    weight = Column(Integer, nullable=True, default=1)

    __table_args__ = (
        ForeignKeyConstraint(["control_id"], ["controls.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["obligation_id"], ["regulatory_obligations.id"], ondelete="RESTRICT"),
        Index("ix_obligation_control_obligation", "obligation_id"),
        Index("ix_obligation_control_control", "control_id"),
        UniqueConstraint(
            "obligation_id",
            "control_id",
            name="uq_obligation_control_mapping_unique",
        ),
    )


class RegulatoryObligation(Base, TimestampsMixin, NameSlugModel):
    """A regulatory obligation derived from shared requirements."""

    __tablename__ = "regulatory_obligations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    requirement_id = Column(UUID(as_uuid=True), nullable=False)
    description = Column(Text, nullable=False)
    risk_level = Column(String(50), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["requirement_id"],
            ["regulatory_requirements.requirement_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_obligations_org", "organization_id"),
        Index("ix_obligations_active", "is_active"),
        UniqueConstraint("organization_id", "name", name="uq_obligation_org_name"),
    )


class ComplianceAssessment(Base, TimestampsMixin, NameSlugModel):
    """A compliance assessment against an obligation."""

    __tablename__ = "compliance_assessments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    obligation_id = Column(Integer, nullable=False)
    assessment_date = Column(TIMESTAMP(timezone=True), nullable=False)
    score = Column(Integer, nullable=True)
    reviewer_notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        ForeignKeyConstraint(["obligation_id"], ["regulatory_obligations.id"], ondelete="RESTRICT"),
        Index("ix_assessments_org", "organization_id"),
        Index("ix_assessments_obligation", "obligation_id"),
        UniqueConstraint("organization_id", "name", name="uq_assessment_org_name"),
    )


class ComplianceGap(Base, TimestampsMixin, NameSlugModel):
    """A gap in compliance identified for an obligation."""

    __tablename__ = "compliance_gaps"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    obligation_id = Column(Integer, nullable=False)
    description = Column(Text, nullable=False)
    remediation_deadline = Column(TIMESTAMP(timezone=True), nullable=True)
    is_resolved = Column(Boolean, nullable=False, default=False)

    __table_args__ = (
        ForeignKeyConstraint(["obligation_id"], ["regulatory_obligations.id"], ondelete="RESTRICT"),
        Index("ix_gaps_org", "organization_id"),
        Index("ix_gaps_obligation", "obligation_id"),
        UniqueConstraint("organization_id", "name", name="uq_gap_org_name"),
    )


class RemediationTask(Base, TimestampsMixin, NameSlugModel):
    """A task to remediate a compliance gap."""

    __tablename__ = "remediation_tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    gap_id = Column(Integer, nullable=False)
    assignee_id = Column(UUID(as_uuid=True), nullable=True)
    status = Column(String(80), nullable=False, default="pending")
    due_date = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(["gap_id"], ["compliance_gaps.id"], ondelete="RESTRICT"),
        Index("ix_tasks_org", "organization_id"),
        Index("ix_tasks_gap", "gap_id"),
        ForeignKeyConstraint(["assignee_id"], ["users.id"], ondelete="SET NULL"),
    )


class Evidence(Base, TimestampsMixin, NameSlugModel):
    """Evidence supporting a compliance assessment or remediation task."""

    __tablename__ = "evidence"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    obligation_id = Column(Integer, nullable=True)
    assessment_id = Column(Integer, nullable=True)
    control_id = Column(Integer, nullable=True)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    source_document_id = Column(
        UUID(as_uuid=True), nullable=True
    )  # FK to regulatory_documents.document_id
    file_path = Column(String(500), nullable=True)
    file_type = Column(String(50), nullable=True)
    uploaded_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "(obligation_id IS NOT NULL) OR (assessment_id IS NOT NULL)",
            name="chk_evidence_at_least_one_parent",
        ),
        Index("ix_evidence_org", "organization_id"),
        Index("ix_evidence_obligation", "obligation_id"),
        Index("ix_evidence_assessment", "assessment_id"),
        ForeignKeyConstraint(["obligation_id"], ["regulatory_obligations.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["assessment_id"], ["compliance_assessments.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["control_id"], ["controls.id"], ondelete="SET NULL"),
        ForeignKeyConstraint(
            ["source_document_id"],
            ["regulatory_documents.document_id"],
            ondelete="SET NULL",
        ),
    )


class ApprovalRequest(Base, TimestampsMixin, NameSlugModel):
    """A request for human approval of a rule change package."""

    __tablename__ = "approval_requests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    requester_id = Column(UUID(as_uuid=True), nullable=False)
    assignee_id = Column(UUID(as_uuid=True), nullable=False)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(80), nullable=False, default="pending")
    decision_date = Column(TIMESTAMP(timezone=True), nullable=True)
    decision_comments = Column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("requester_id != assignee_id", name="chk_approval_no_self_assignment"),
        Index("ix_approvals_org", "organization_id"),
        Index("ix_approvals_assignee", "assignee_id"),
        ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["assignee_id"], ["users.id"], ondelete="RESTRICT"),
    )


class ApprovalHistory(Base):
    """Audit trail of approval decisions."""

    __tablename__ = "approval_history"

    history_id = Column(Integer, primary_key=True, autoincrement=True)
    approval_request_id = Column(Integer, nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    requester_id = Column(UUID(as_uuid=True), nullable=False)
    assignee_id = Column(UUID(as_uuid=True), nullable=False)
    previous_status = Column(String(80), nullable=False)
    new_status = Column(String(80), nullable=False)
    changed_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    comments = Column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(["approval_request_id"], ["approval_requests.id"], ondelete="CASCADE"),
        Index("ix_approval_history_req", "approval_request_id"),
        Index("ix_approval_history_assignee", "assignee_id"),
    )


# Agent run tracking (LangGraph-style)


class AgentRun(Base):
    """Record of an agent execution."""

    __tablename__ = "agent_runs"

    run_id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=func.gen_random_uuid(),
    )
    organization_id = Column(
        UUID(as_uuid=True), nullable=True
    )  # NULL = shared/platform run
    user_id = Column(
        UUID(as_uuid=True), nullable=True
    )  # operator who triggered the run
    agent_name = Column(String(200), nullable=False)
    status = Column(String(80), nullable=False, default="queued")
    input_payload = Column(JSONB, nullable=True)
    output_payload = Column(JSONB, nullable=True)
    started_at = Column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_agent_runs_org", "organization_id"),
        Index("ix_agent_runs_status", "status"),
    )


class AgentStep(Base):
    """An individual step inside an agent run."""

    __tablename__ = "agent_steps"

    step_id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=True)
    step_name = Column(String(200), nullable=False)
    status = Column(String(80), nullable=False, default="pending")
    output_data = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(["run_id"], ["agent_runs.run_id"], ondelete="CASCADE"),
        Index("ix_agent_steps_run", "run_id"),
        Index("ix_agent_steps_org", "organization_id"),
    )


# Audit log — append-only for the runtime role


class AuditLog(Base, TimestampsMixin):
    """Append-only audit trail of significant business events."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    action = Column(String(200), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=True)  # NULL = system-wide
    user_id = Column(UUID(as_uuid=True), nullable=True)  # actor who triggered the action
    target_type = Column(String(100), nullable=True)  # e.g. "obligation", "rule", "token"
    target_id = Column(String(64), nullable=True)  # string form of the target row's PK
    status = Column(String(80), nullable=True)
    detail = Column(JSONB, nullable=True)
    ip_address = Column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_auditlogs_org", "organization_id"),
        Index("ix_auditlogs_action", "action"),
        Index("ix_auditlogs_target", "target_type", "target_id"),
    )


# ---------------------------------------------------------------------------
# Shared target_metadata for Alembic autogenerate
# ---------------------------------------------------------------------------

# Importing Base here makes all model tables available to Alembic.
# env.py sets ``target_metadata = Base.metadata`` so that
# ``alembic revision --autogenerate`` can detect additions/removals/column changes
# across every table defined in this module.
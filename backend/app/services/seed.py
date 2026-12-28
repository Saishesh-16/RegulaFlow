"""Demo data seeding for local development.

Idempotent: seeds only when no organization exists yet. Every regulatory
reference below is explicitly a demonstration extract, not an actual RBI
publication.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AgentRun,
    AgentStep,
    ApprovalHistory,
    ApprovalRequest,
    ComplianceAssessment,
    ComplianceGap,
    Control,
    Department,
    DocumentVersion,
    Evidence,
    ObligationControlMapping,
    Organization,
    OrganizationMembership,
    Permission,
    Policy,
    PolicyVersion,
    Process,
    Product,
    RegulatoryCircular,
    RegulatoryDocument,
    RegulatoryObligation,
    RegulatoryRequirement,
    RemediationTask,
    Role,
    RolePermission,
    User,
)
from app.services.common import iso, new_slug, record_audit, utcnow


def seed_demo_data(session: Session) -> bool:
    """Populate a fresh database with a realistic demo workspace.

    Returns ``True`` when data was seeded, ``False`` when an organization
    already exists (nothing is modified in that case).
    """
    if session.scalar(select(Organization).limit(1)) is not None:
        return False

    now = utcnow()

    def days_ago(days: int) -> Any:
        return now - timedelta(days=days)

    # ------------------------------------------------------------------
    # Organization, users, roles, memberships
    # ------------------------------------------------------------------
    org = Organization(name="Aurora Bank", slug="aurora-bank", is_active=True)
    session.add(org)
    session.flush()

    analyst = User(
        email="v.mehra@aurobank.example",
        full_name="Vikram Mehra",
        hashed_password="!demo-account-no-login",
        is_active=True,
        default_organization_id=org.id,
    )
    officer = User(
        email="a.rao@aurobank.example",
        full_name="Ananya Rao",
        hashed_password="!demo-account-no-login",
        is_active=True,
        default_organization_id=org.id,
    )
    reviewer = User(
        email="s.iyer@aurobank.example",
        full_name="Sneha Iyer",
        hashed_password="!demo-account-no-login",
        is_active=True,
        default_organization_id=org.id,
    )
    session.add_all([analyst, officer, reviewer])
    session.flush()

    role_analyst = Role(
        organization_id=org.id, name="Operations Analyst", slug=new_slug("operations-analyst")
    )
    role_officer = Role(
        organization_id=org.id, name="Compliance Officer", slug=new_slug("compliance-officer")
    )
    role_reviewer = Role(
        organization_id=org.id, name="Compliance Reviewer", slug=new_slug("compliance-reviewer")
    )
    session.add_all([role_analyst, role_officer, role_reviewer])
    session.flush()

    session.add_all(
        [
            OrganizationMembership(
                organization_id=org.id, user_id=analyst.id, role_id=role_analyst.id
            ),
            OrganizationMembership(
                organization_id=org.id, user_id=officer.id, role_id=role_officer.id
            ),
            OrganizationMembership(
                organization_id=org.id, user_id=reviewer.id, role_id=role_reviewer.id
            ),
        ]
    )

    # Permission catalogue (global) and role grants.
    permission_specs = [
        ("library.read", "View circulars, documents and requirements."),
        ("library.write", "Ingest circulars, documents and requirements."),
        ("obligations.write", "Derive and update organization obligations."),
        ("controls.write", "Maintain controls and obligation mappings."),
        ("assessments.write", "Record assessments, gaps and remediation tasks."),
        ("evidence.write", "Attach supporting evidence."),
        ("approvals.request", "Raise approval requests."),
        ("approvals.decide", "Decide approval requests assigned to the user."),
        ("automation.run", "Trigger automation agent runs."),
        ("audit.read", "Read the audit log."),
        ("settings.read", "View workspace settings."),
    ]
    permissions: dict[str, Permission] = {}
    for code, description in permission_specs:
        permission = Permission(code=code, description=description)
        session.add(permission)
        session.flush()
        permissions[code] = permission

    role_grants = {
        role_analyst: [
            "library.read",
            "library.write",
            "obligations.write",
            "controls.write",
            "assessments.write",
            "evidence.write",
            "approvals.request",
            "automation.run",
            "settings.read",
        ],
        role_officer: [
            "library.read",
            "library.write",
            "obligations.write",
            "controls.write",
            "assessments.write",
            "evidence.write",
            "approvals.request",
            "approvals.decide",
            "automation.run",
            "audit.read",
            "settings.read",
        ],
        role_reviewer: [
            "library.read",
            "obligations.write",
            "controls.write",
            "assessments.write",
            "evidence.write",
            "approvals.request",
            "approvals.decide",
            "automation.run",
            "audit.read",
            "settings.read",
        ],
    }
    for role, codes in role_grants.items():
        for code in codes:
            session.add(RolePermission(role_id=role.id, permission_id=permissions[code].id))

    # ------------------------------------------------------------------
    # Bank context: departments, products, processes, policies, controls
    # ------------------------------------------------------------------
    departments = {
        name: Department(organization_id=org.id, name=name, slug=new_slug(name))
        for name in ("Retail Banking", "Risk & Compliance", "Digital Banking", "Treasury")
    }
    session.add_all(departments.values())
    session.flush()

    products: dict[str, Product] = {}
    for name in ("Retail Deposits", "Home Loans", "Digital Payments", "SME Lending"):
        product = Product(organization_id=org.id, name=name, slug=new_slug(name))
        session.add(product)
        session.flush()
        products[name] = product

    session.add_all(
        [
            Process(
                organization_id=org.id,
                product_id=products["Retail Deposits"].id,
                name="KYC Onboarding",
                slug=new_slug("kyc-onboarding"),
            ),
            Process(
                organization_id=org.id,
                product_id=products["Home Loans"].id,
                name="Loan Disbursement",
                slug=new_slug("loan-disbursement"),
            ),
            Process(
                organization_id=org.id,
                product_id=products["Digital Payments"].id,
                name="UPI Settlement",
                slug=new_slug("upi-settlement"),
            ),
        ]
    )

    policies: dict[str, Policy] = {}
    policy_content = {
        "KYC Policy": (
            "Customers are risk-categorised at onboarding and reviewed on a periodic basis."
        ),
        "Outsourcing Policy": (
            "Material outsourcing arrangements require due diligence and exit plans."
        ),
        "Cyber Security Policy": (
            "Cyber incidents must be escalated to the CISO and reported to the regulator."
        ),
    }
    for name, content in policy_content.items():
        policy = Policy(organization_id=org.id, name=name, slug=new_slug(name))
        session.add(policy)
        session.flush()
        policies[name] = policy
        session.add(
            PolicyVersion(
                policy_id=policy.id,
                version_number=1,
                content=content,
                effective_date=days_ago(90),
                is_current=True,
            )
        )
    session.flush()

    controls: dict[str, Control] = {}
    for name in (
        "Customer Due Diligence Verification",
        "Periodic KYC Review",
        "Transaction Monitoring Alert Review",
        "Incident Response Drills",
        "Outsourcing Due Diligence",
    ):
        control = Control(organization_id=org.id, name=name, slug=new_slug(name))
        session.add(control)
        session.flush()
        controls[name] = control

    # ------------------------------------------------------------------
    # Shared regulatory library (demo extracts)
    # ------------------------------------------------------------------
    circular_kyc = RegulatoryCircular(
        title="Master Direction – Know Your Customer (KYC) Direction (Demo Extract)",
        reference_number="RBI/DEMO/2026-27/01",
        publication_date=days_ago(200),
        effective_date=days_ago(120),
        summary=(
            "Demonstration extract covering customer due diligence and periodic KYC "
            "updation requirements for regulated entities."
        ),
        url="https://www.rbi.org.in/",
        is_active=True,
    )
    circular_cyber = RegulatoryCircular(
        title="Cyber Security Framework for Payment Systems (Demo Extract)",
        reference_number="RBI/DEMO/2026-27/02",
        publication_date=days_ago(150),
        effective_date=days_ago(90),
        summary=(
            "Demonstration extract covering security operations, incident reporting "
            "and crisis management for payment system operators."
        ),
        url="https://www.rbi.org.in/",
        is_active=True,
    )
    circular_outsourcing = RegulatoryCircular(
        title="Managing Risks in Outsourcing of Financial Services (Demo Extract)",
        reference_number="RBI/DEMO/2026-27/03",
        publication_date=days_ago(120),
        effective_date=days_ago(60),
        summary=(
            "Demonstration extract covering due diligence and exit strategies for "
            "material outsourcing arrangements."
        ),
        url="https://www.rbi.org.in/",
        is_active=True,
    )
    session.add_all([circular_kyc, circular_cyber, circular_outsourcing])
    session.flush()

    def add_document(
        circular: RegulatoryCircular,
        title: str,
        reference_code: str,
        requirements: list[tuple[str, str, str]],
    ) -> tuple[RegulatoryDocument, dict[str, RegulatoryRequirement]]:
        document = RegulatoryDocument(
            circular_id=circular.circular_id,
            title=title,
            reference_code=reference_code,
            publication_date=circular.publication_date,
            effective_date=circular.effective_date,
            copyright_notice="Demonstration extract generated for the RegulaFlow demo workspace.",
            is_public_domain=True,
            is_active=True,
        )
        session.add(document)
        session.flush()
        session.add(
            DocumentVersion(document_id=document.document_id, version_number=1, is_current=True)
        )
        created: dict[str, RegulatoryRequirement] = {}
        for reference_code, section, clause_text in requirements:
            requirement = RegulatoryRequirement(
                document_id=document.document_id,
                reference_code=reference_code,
                section_reference=section,
                clause_text=clause_text,
                is_current=True,
            )
            session.add(requirement)
            session.flush()
            created[reference_code] = requirement
        return document, created

    doc_kyc, req_kyc = add_document(
        circular_kyc,
        "KYC Master Direction – Demo Extract",
        "RBI/DEMO/2026-27/01-EXT",
        [
            (
                "4.2",
                "Section 4.2 – Periodic KYC updation",
                "Regulated entities shall carry out periodic updation of KYC for existing "
                "customers based on risk categorisation. High-risk customers shall be reviewed "
                "at least annually and low-risk customers at least once every three years.",
            ),
            (
                "6.1",
                "Section 6.1 – Customer Due Diligence",
                "Regulated entities shall complete customer due diligence and verify the identity "
                "and address of the customer before activating an account or establishing a "
                "business relationship.",
            ),
        ],
    )
    doc_cyber, req_cyber = add_document(
        circular_cyber,
        "Cyber Security Framework – Demo Extract",
        "RBI/DEMO/2026-27/02-EXT",
        [
            (
                "III.4",
                "Chapter III.4 – Incident reporting",
                "Cyber security incidents shall be reported to the Reserve Bank within six hours "
                "of detection, along with a preliminary root cause analysis and remediation plan.",
            ),
            (
                "II.5",
                "Chapter II.5 – Security operations",
                "A Security Operations Centre shall monitor payment system infrastructure on a "
                "24x7 basis and escalate anomalous events to the incident management team.",
            ),
            (
                "IV.2",
                "Chapter IV.2 – Cyber crisis management plan",
                "Regulated entities shall maintain a board-approved cyber crisis management plan "
                "that is tested at least annually through tabletop exercises.",
            ),
        ],
    )
    doc_outsourcing, req_outsourcing = add_document(
        circular_outsourcing,
        "Outsourcing Guidelines – Demo Extract",
        "RBI/DEMO/2026-27/03-EXT",
        [
            (
                "IV.1",
                "Chapter IV.1 – Due diligence",
                "Regulated entities shall conduct appropriate due diligence of service providers "
                "before entering into outsourcing arrangements, including assessment of financial "
                "soundness, reputation and capability.",
            ),
            (
                "IV.3",
                "Chapter IV.3 – Exit strategy",
                "Regulated entities shall maintain a documented exit strategy for material "
                "outsourcing arrangements to ensure continuity of services if the service provider "
                "fails or the arrangement is terminated.",
            ),
        ],
    )

    # ------------------------------------------------------------------
    # Obligations, control mappings, assessments, gaps, tasks, evidence
    # ------------------------------------------------------------------
    def add_obligation(
        name: str, description: str, requirement: RegulatoryRequirement, risk_level: str
    ) -> RegulatoryObligation:
        obligation = RegulatoryObligation(
            organization_id=org.id,
            requirement_id=requirement.requirement_id,
            name=name,
            slug=new_slug(name),
            description=description,
            risk_level=risk_level,
            is_active=True,
        )
        session.add(obligation)
        session.flush()
        return obligation

    obl_kyc_refresh = add_obligation(
        "Perform annual KYC updation for high-risk customers",
        "Review and refresh KYC records for all high-risk customers at least once every year.",
        req_kyc["4.2"],
        "high",
    )
    obl_cdd = add_obligation(
        "Complete CDD verification before account activation",
        "Verify customer identity and address before any account or relationship is activated.",
        req_kyc["6.1"],
        "high",
    )
    obl_incident = add_obligation(
        "Report cyber security incidents to RBI within six hours",
        "Escalate detected cyber incidents and submit the initial report to the regulator "
        "within six hours of detection.",
        req_cyber["III.4"],
        "high",
    )
    obl_soc = add_obligation(
        "Monitor payment infrastructure 24x7 through the Security Operations Centre",
        "Operate continuous monitoring of payment systems and escalate anomalous events to "
        "the incident management team.",
        req_cyber["II.5"],
        "high",
    )
    obl_vendor = add_obligation(
        "Conduct due diligence of outsourcing service providers",
        "Assess financial soundness, reputation and capability of service providers before "
        "onboarding and periodically thereafter.",
        req_outsourcing["IV.1"],
        "medium",
    )
    obl_exit = add_obligation(
        "Maintain exit strategy for material outsourcing arrangements",
        "Document and periodically test exit strategies for every material outsourcing "
        "arrangement.",
        req_outsourcing["IV.3"],
        "medium",
    )

    session.add_all(
        [
            ObligationControlMapping(
                obligation_id=obl_kyc_refresh.id,
                control_id=controls["Periodic KYC Review"].id,
                weight=3,
                mapping_notes="Annual refresh cycle with risk-based sampling.",
            ),
            ObligationControlMapping(
                obligation_id=obl_cdd.id,
                control_id=controls["Customer Due Diligence Verification"].id,
                weight=3,
                mapping_notes="Mandatory onboarding checklist before activation.",
            ),
            ObligationControlMapping(
                obligation_id=obl_incident.id,
                control_id=controls["Incident Response Drills"].id,
                weight=2,
                mapping_notes="Escalation runbook validated through quarterly drills.",
            ),
            ObligationControlMapping(
                obligation_id=obl_soc.id,
                control_id=controls["Transaction Monitoring Alert Review"].id,
                weight=2,
                mapping_notes="24x7 SOC queue with defined escalation thresholds.",
            ),
            ObligationControlMapping(
                obligation_id=obl_vendor.id,
                control_id=controls["Outsourcing Due Diligence"].id,
                weight=3,
                mapping_notes="Standard due diligence template with risk scoring.",
            ),
        ]
    )
    session.flush()

    def add_assessment(
        obligation: RegulatoryObligation, label: str, score: int, notes: str, when: Any
    ) -> ComplianceAssessment:
        name = f"{obligation.name} – {label}"[:255]
        assessment = ComplianceAssessment(
            organization_id=org.id,
            obligation_id=obligation.id,
            name=name,
            slug=new_slug(name),
            assessment_date=when,
            score=score,
            reviewer_notes=notes,
            is_active=True,
        )
        session.add(assessment)
        session.flush()
        return assessment

    a_kyc = add_assessment(
        obl_kyc_refresh,
        "Q3 FY27 review",
        84,
        "Annual refresh completed for 92% of high-risk customers; the remaining cohort is "
        "tracked under a remediation task.",
        days_ago(20),
    )
    a_cdd = add_assessment(
        obl_cdd,
        "Q3 FY27 review",
        91,
        "CDD checklist is embedded in the onboarding workflow. Sample testing of 40 accounts "
        "found no exceptions.",
        days_ago(18),
    )
    a_incident = add_assessment(
        obl_incident,
        "Q3 FY27 review",
        62,
        "Six-hour reporting runbook exists, but the last tabletop drill exposed escalation "
        "delays for third-party incidents.",
        days_ago(10),
    )
    a_soc = add_assessment(
        obl_soc,
        "Q3 FY27 review",
        80,
        "SOC monitoring covers payment infrastructure. One alert backlog item remains under "
        "review.",
        days_ago(12),
    )
    a_vendor = add_assessment(
        obl_vendor,
        "Q3 FY27 review",
        76,
        "Vendor due diligence templates were updated. Three legacy vendors are pending "
        "reassessment.",
        days_ago(8),
    )
    a_exit = add_assessment(
        obl_exit,
        "Q3 FY27 review",
        55,
        "Exit plans are documented for 4 of 7 material outsourcing arrangements.",
        days_ago(5),
    )

    gap_exit = ComplianceGap(
        organization_id=org.id,
        obligation_id=obl_exit.id,
        name="Outsourcing exit strategies incomplete",
        slug=new_slug("Outsourcing exit strategies incomplete"),
        description="Exit strategies are not documented for three material outsourcing "
        "arrangements identified in the Q3 review.",
        remediation_deadline=days_ago(3),
        is_resolved=False,
    )
    gap_incident = ComplianceGap(
        organization_id=org.id,
        obligation_id=obl_incident.id,
        name="Cyber incident reporting timeline gaps",
        slug=new_slug("Cyber incident reporting timeline gaps"),
        description="The incident escalation runbook does not meet the six-hour reporting "
        "timeline for third-party incidents.",
        remediation_deadline=now + timedelta(days=10),
        is_resolved=False,
    )
    gap_vendor = ComplianceGap(
        organization_id=org.id,
        obligation_id=obl_vendor.id,
        name="Legacy vendor due diligence reassessment pending",
        slug=new_slug("Legacy vendor due diligence reassessment pending"),
        description="Three legacy outsourcing vendors have not been reassessed under the "
        "current due diligence template.",
        remediation_deadline=now + timedelta(days=21),
        is_resolved=False,
    )
    gap_kyc = ComplianceGap(
        organization_id=org.id,
        obligation_id=obl_kyc_refresh.id,
        name="High-risk KYC refresh backlog",
        slug=new_slug("High-risk KYC refresh backlog"),
        description="A backlog of high-risk customer KYC records required annual refresh.",
        remediation_deadline=days_ago(15),
        is_resolved=True,
    )
    session.add_all([gap_exit, gap_incident, gap_vendor, gap_kyc])
    session.flush()

    session.add_all(
        [
            RemediationTask(
                organization_id=org.id,
                gap_id=gap_exit.id,
                assignee_id=analyst.id,
                name="Draft exit plans for three material outsourcing vendors",
                slug=new_slug("Draft exit plans for three material outsourcing vendors"),
                status="in_progress",
                due_date=now + timedelta(days=5),
            ),
            RemediationTask(
                organization_id=org.id,
                gap_id=gap_incident.id,
                assignee_id=reviewer.id,
                name="Update incident escalation runbook for third-party events",
                slug=new_slug("Update incident escalation runbook"),
                status="pending",
                due_date=now + timedelta(days=7),
            ),
            RemediationTask(
                organization_id=org.id,
                gap_id=gap_vendor.id,
                assignee_id=officer.id,
                name="Complete reassessment of three legacy vendors",
                slug=new_slug("Complete reassessment of three legacy vendors"),
                status="pending",
                due_date=now + timedelta(days=14),
            ),
            RemediationTask(
                organization_id=org.id,
                gap_id=gap_kyc.id,
                assignee_id=analyst.id,
                name="Complete annual KYC refresh for remaining high-risk customers",
                slug=new_slug("Complete annual KYC refresh for remaining high-risk customers"),
                status="done",
                due_date=days_ago(5),
                completed_at=days_ago(6),
            ),
        ]
    )

    def add_evidence(
        title: str,
        description: str,
        *,
        obligation: RegulatoryObligation,
        assessment: ComplianceAssessment,
        control: Control | None = None,
        source_document: RegulatoryDocument | None = None,
        file_path: str | None = None,
        file_type: str | None = None,
        logged_at: Any = None,
    ) -> Evidence:
        evidence = Evidence(
            organization_id=org.id,
            obligation_id=obligation.id,
            assessment_id=assessment.id,
            control_id=control.id if control else None,
            source_document_id=source_document.document_id if source_document else None,
            name=title[:255],
            slug=new_slug(title),
            title=title,
            description=description,
            file_path=file_path,
            file_type=file_type,
        )
        session.add(evidence)
        session.flush()
        audit_entry = record_audit(
            session,
            organization_id=org.id,
            user_id=analyst.id,
            action="evidence.created",
            target_type="evidence",
            target_id=evidence.id,
            status="completed",
            detail={"title": evidence.title},
        )
        if logged_at is not None:
            audit_entry.created_at = logged_at
            audit_entry.updated_at = logged_at
        return evidence

    add_evidence(
        "KYC refresh completion report – Q3 FY27",
        "Coverage report showing annual refresh completion for the high-risk customer segment "
        "(demo reference; file is not stored).",
        obligation=obl_kyc_refresh,
        assessment=a_kyc,
        control=controls["Periodic KYC Review"],
        source_document=doc_kyc,
        file_path="/demo/evidence/kyc-refresh-report-q3.pdf",
        file_type="application/pdf",
        logged_at=days_ago(19),
    )
    add_evidence(
        "Account opening CDD sample testing results",
        "Sample testing of CDD evidence for 40 newly opened accounts (demo reference; file "
        "is not stored).",
        obligation=obl_cdd,
        assessment=a_cdd,
        control=controls["Customer Due Diligence Verification"],
        source_document=doc_kyc,
        file_path="/demo/evidence/cdd-sample-testing.pdf",
        file_type="application/pdf",
        logged_at=days_ago(17),
    )
    add_evidence(
        "Cyber incident tabletop drill notes",
        "Facilitator notes and observations from the most recent incident response tabletop "
        "exercise (demo reference; file is not stored).",
        obligation=obl_incident,
        assessment=a_incident,
        control=controls["Incident Response Drills"],
        source_document=doc_cyber,
        file_path="/demo/evidence/cyber-drill-notes.md",
        file_type="text/markdown",
        logged_at=days_ago(9),
    )
    add_evidence(
        "SOC alert backlog review",
        "Review of the single open alert backlog item and triage decisions (demo reference; "
        "file is not stored).",
        obligation=obl_soc,
        assessment=a_soc,
        control=controls["Transaction Monitoring Alert Review"],
        source_document=doc_cyber,
        file_path="/demo/evidence/soc-alert-backlog.md",
        file_type="text/markdown",
        logged_at=days_ago(11),
    )
    add_evidence(
        "Vendor due diligence sample testing workbook",
        "Sample testing of vendor due diligence files for eight service providers (demo "
        "reference; file is not stored).",
        obligation=obl_vendor,
        assessment=a_vendor,
        control=controls["Outsourcing Due Diligence"],
        source_document=doc_outsourcing,
        file_path="/demo/evidence/vendor-due-diligence-sample.xlsx",
        file_type="application/vnd.ms-excel",
        logged_at=days_ago(7),
    )
    add_evidence(
        "Outsourcing exit plan register",
        "Register of material outsourcing arrangements and exit plan status (demo reference; "
        "file is not stored).",
        obligation=obl_exit,
        assessment=a_exit,
        source_document=doc_outsourcing,
        file_path="/demo/evidence/exit-plan-register.pdf",
        file_type="application/pdf",
        logged_at=days_ago(4),
    )

    # ------------------------------------------------------------------
    # Approvals
    # ------------------------------------------------------------------
    approval_pending = ApprovalRequest(
        organization_id=org.id,
        requester_id=analyst.id,
        assignee_id=officer.id,
        name="Revise high-risk KYC refresh frequency in KYC Policy",
        slug=new_slug("Revise high-risk KYC refresh frequency in KYC Policy"),
        title="Revise high-risk KYC refresh frequency in KYC Policy",
        description="Update the KYC Policy to require annual refresh for high-risk customers "
        "and align the Periodic KYC Review control description.",
        status="pending",
        decision_date=None,
        decision_comments=None,
    )
    approval_approved = ApprovalRequest(
        organization_id=org.id,
        requester_id=reviewer.id,
        assignee_id=officer.id,
        name="Add six-hour cyber incident escalation checklist",
        slug=new_slug("Add six-hour cyber incident escalation checklist"),
        title="Add six-hour cyber incident escalation checklist",
        description="Add a checklist to the incident escalation runbook to evidence the "
        "six-hour regulatory reporting timeline.",
        status="approved",
        decision_date=days_ago(4),
        decision_comments="Approved. Ensure the checklist references the incident reporting "
        "matrix and is tested in the next drill.",
    )
    approval_rejected = ApprovalRequest(
        organization_id=org.id,
        requester_id=analyst.id,
        assignee_id=reviewer.id,
        name="Retire manual vendor due diligence tracker",
        slug=new_slug("Retire manual vendor due diligence tracker"),
        title="Retire manual vendor due diligence tracker",
        description="Retire the spreadsheet tracker now that due diligence templates have been "
        "updated.",
        status="rejected",
        decision_date=days_ago(9),
        decision_comments="Rejected. The tracker remains the system of record until the new "
        "workflow is independently tested and audited.",
    )
    session.add_all([approval_pending, approval_approved, approval_rejected])
    session.flush()

    session.add_all(
        [
            ApprovalHistory(
                approval_request_id=approval_pending.id,
                organization_id=org.id,
                requester_id=analyst.id,
                assignee_id=officer.id,
                previous_status="draft",
                new_status="pending",
                changed_at=days_ago(2),
                comments="Submitted for Compliance Officer review.",
            ),
            ApprovalHistory(
                approval_request_id=approval_approved.id,
                organization_id=org.id,
                requester_id=reviewer.id,
                assignee_id=officer.id,
                previous_status="draft",
                new_status="pending",
                changed_at=days_ago(7),
                comments="Submitted for approval.",
            ),
            ApprovalHistory(
                approval_request_id=approval_approved.id,
                organization_id=org.id,
                requester_id=reviewer.id,
                assignee_id=officer.id,
                previous_status="pending",
                new_status="approved",
                changed_at=days_ago(4),
                comments="Approved. Ensure the checklist references the incident reporting "
                "matrix and is tested in the next drill.",
            ),
            ApprovalHistory(
                approval_request_id=approval_rejected.id,
                organization_id=org.id,
                requester_id=analyst.id,
                assignee_id=reviewer.id,
                previous_status="draft",
                new_status="pending",
                changed_at=days_ago(11),
                comments="Submitted for review.",
            ),
            ApprovalHistory(
                approval_request_id=approval_rejected.id,
                organization_id=org.id,
                requester_id=analyst.id,
                assignee_id=reviewer.id,
                previous_status="pending",
                new_status="rejected",
                changed_at=days_ago(9),
                comments="Rejected. The tracker remains the system of record until the new "
                "workflow is independently tested and audited.",
            ),
        ]
    )

    # ------------------------------------------------------------------
    # Seeded automation run: obligation derivation
    # ------------------------------------------------------------------
    unreviewed_requirement = req_cyber["IV.2"]
    suggestion_name = (
        f"Comply with {unreviewed_requirement.section_reference} – {doc_cyber.title}"[:240]
    )
    agent_started = days_ago(1)
    agent_run = AgentRun(
        organization_id=org.id,
        user_id=analyst.id,
        agent_name="obligation_derivation",
        status="completed",
        input_payload={"scope": "all current requirements"},
        output_payload={
            "agent": "obligation_derivation",
            "total_current_requirements": 7,
            "covered_requirements": 6,
            "uncovered_requirements": 1,
            "suggestions": [
                {
                    "requirement_id": str(unreviewed_requirement.requirement_id),
                    "reference_code": unreviewed_requirement.reference_code,
                    "section_reference": unreviewed_requirement.section_reference,
                    "document_title": doc_cyber.title,
                    "circular_reference": circular_cyber.reference_number,
                    "suggested_name": suggestion_name,
                    "risk_level": "high",
                    "clause_excerpt": unreviewed_requirement.clause_text[:180],
                }
            ],
        },
        started_at=agent_started,
        completed_at=agent_started + timedelta(seconds=2),
    )
    session.add(agent_run)
    session.flush()
    step_outputs = [
        ("load_requirements", {"current_requirements": 7}, 0),
        ("match_existing_obligations", {"covered": 6, "uncovered": 1}, 1),
        ("draft_obligations", {"suggestions": 1}, 2),
    ]
    for step_name, output_data, offset in step_outputs:
        session.add(
            AgentStep(
                run_id=agent_run.run_id,
                organization_id=org.id,
                step_name=step_name,
                status="completed",
                output_data=output_data,
                started_at=agent_started + timedelta(seconds=offset),
                completed_at=agent_started + timedelta(seconds=offset) + timedelta(seconds=1),
            )
        )

    # ------------------------------------------------------------------
    # Audit trail
    # ------------------------------------------------------------------
    def add_audit(
        action: str,
        target_type: str,
        target_id: Any,
        user: User,
        when: Any,
        status: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        entry = record_audit(
            session,
            organization_id=org.id,
            user_id=user.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            status=status,
            detail=detail,
        )
        entry.created_at = when
        entry.updated_at = when

    add_audit(
        "circular.ingested",
        "circular",
        circular_kyc.circular_id,
        analyst,
        days_ago(30),
        "completed",
        {"reference_number": circular_kyc.reference_number},
    )
    add_audit(
        "circular.ingested",
        "circular",
        circular_cyber.circular_id,
        analyst,
        days_ago(29),
        "completed",
        {"reference_number": circular_cyber.reference_number},
    )
    add_audit(
        "circular.ingested",
        "circular",
        circular_outsourcing.circular_id,
        analyst,
        days_ago(28),
        "completed",
        {"reference_number": circular_outsourcing.reference_number},
    )
    add_audit(
        "obligation.created",
        "obligation",
        obl_kyc_refresh.id,
        officer,
        days_ago(25),
        "completed",
        {"name": obl_kyc_refresh.name},
    )
    add_audit(
        "mapping.created",
        "obligation",
        obl_kyc_refresh.id,
        officer,
        days_ago(24),
        "completed",
        {"control": "Periodic KYC Review"},
    )
    add_audit(
        "assessment.created",
        "assessment",
        a_kyc.id,
        reviewer,
        days_ago(20),
        "completed",
        {"score": a_kyc.score},
    )
    add_audit(
        "assessment.created",
        "assessment",
        a_exit.id,
        reviewer,
        days_ago(5),
        "completed",
        {"score": a_exit.score},
    )
    add_audit(
        "gap.created",
        "gap",
        gap_exit.id,
        reviewer,
        days_ago(5),
        "open",
        {"deadline": iso(gap_exit.remediation_deadline)},
    )
    add_audit(
        "approval.requested",
        "approval",
        approval_pending.id,
        analyst,
        days_ago(2),
        "pending",
        {"assignee": officer.full_name},
    )
    add_audit(
        "approval.approved",
        "approval",
        approval_approved.id,
        officer,
        days_ago(4),
        "approved",
        {"comments": approval_approved.decision_comments},
    )
    add_audit(
        "approval.rejected",
        "approval",
        approval_rejected.id,
        reviewer,
        days_ago(9),
        "rejected",
        {"comments": approval_rejected.decision_comments},
    )
    add_audit(
        "agent_run.completed",
        "agent_run",
        agent_run.run_id,
        analyst,
        days_ago(1),
        "completed",
        {"agent_name": agent_run.agent_name},
    )

    session.commit()
    return True

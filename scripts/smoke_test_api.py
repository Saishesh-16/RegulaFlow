"""End-to-end API smoke test for RegulaFlow.

Exercises every module: library, obligations, controls, assessments, gaps,
remediation tasks, evidence, approvals (including separation of duties),
automation agents and the audit log.

WARNING: this script creates records. Run it only against a disposable
database (see ``--base-url``), never against a workspace whose data matters.

Usage::

    python scripts/smoke_test_api.py --base-url http://127.0.0.1:8001/api/v1
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any


class Api:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.actor_id: str | None = None

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        expect: int | tuple[int, ...] = 200,
        actor_id: str | None = None,
    ) -> Any:
        headers = {"Content-Type": "application/json"}
        use_actor = actor_id if actor_id is not None else self.actor_id
        if use_actor:
            headers["X-Actor-Id"] = use_actor
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status = response.status
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = raw
        expected = (expect,) if isinstance(expect, int) else expect
        if status not in expected:
            raise AssertionError(
                f"{method} {path}: expected {expected}, got {status}: {payload}"
            )
        return payload


def run(base_url: str) -> None:
    api = Api(base_url)
    for _ in range(60):
        try:
            health = api.call("GET", "/health")
            if health.get("status") == "healthy":
                break
        except Exception:
            time.sleep(0.5)
    else:
        raise SystemExit("Backend did not become healthy in time.")
    print("[ok] health")

    meta = api.call("GET", "/meta")
    users = {user["full_name"]: user for user in meta["users"]}
    analyst = users["Vikram Mehra"]
    officer = users["Ananya Rao"]
    api.actor_id = analyst["id"]
    baseline = api.call("GET", "/dashboard")["counts"]
    print(f"[ok] meta + dashboard baseline: {json.dumps(baseline)}")

    # Library -----------------------------------------------------------------
    circular = api.call(
        "POST",
        "/library/circulars",
        {
            "title": "Smoke Test Circular (Demo)",
            "reference_number": "TEST/SMOKE/001",
            "summary": "Created by scripts/smoke_test_api.py",
        },
        expect=201,
    )
    circular_id = circular["circular_id"]

    document = api.call(
        "POST",
        "/library/documents",
        {"circular_id": circular_id, "title": "Smoke Test Document"},
        expect=201,
    )
    assert document["current_version"] == 1
    document_id = document["document_id"]

    requirement_a = api.call(
        "POST",
        "/library/requirements",
        {
            "document_id": document_id,
            "reference_code": "A.1",
            "section_reference": "Section A.1",
            "clause_text": "Smoke test requirement A.1 must be complied with by regulated entities.",
        },
        expect=201,
    )
    api.call(
        "POST",
        "/library/requirements",
        {
            "document_id": document_id,
            "reference_code": "A.1",
            "clause_text": "Duplicate requirement should be rejected.",
        },
        expect=409,
    )
    requirement_b = api.call(
        "POST",
        "/library/requirements",
        {
            "document_id": document_id,
            "reference_code": "B.2",
            "section_reference": "Section B.2",
            "clause_text": "Smoke test requirement B.2 amends requirement A.1.",
        },
        expect=201,
    )
    relationship = api.call(
        "POST",
        "/library/relationships",
        {
            "source_requirement_id": requirement_b["requirement_id"],
            "target_requirement_id": requirement_a["requirement_id"],
            "relationship_type": "amends",
        },
        expect=201,
    )
    assert relationship["relationship_type"] == "amends"
    api.call(
        "POST",
        "/library/relationships",
        {
            "source_requirement_id": requirement_a["requirement_id"],
            "target_requirement_id": requirement_a["requirement_id"],
            "relationship_type": "amends",
        },
        expect=400,
    )
    document_detail = api.call("GET", f"/library/documents/{document_id}")
    assert len(document_detail["requirements"]) == 2
    print("[ok] library: circular, document, requirements, relationship")

    # Obligations & controls --------------------------------------------------
    obligation = api.call(
        "POST",
        "/obligations",
        {
            "name": "Smoke test obligation",
            "description": "Derived from requirement A.1 during the API smoke test.",
            "requirement_id": requirement_a["requirement_id"],
            "risk_level": "high",
        },
        expect=201,
    )
    obligation_id = obligation["id"]
    api.call(
        "POST",
        "/obligations",
        {
            "name": "Smoke test obligation",
            "description": "Duplicate.",
            "requirement_id": requirement_a["requirement_id"],
        },
        expect=409,
    )
    updated = api.call(
        "PATCH", f"/obligations/{obligation_id}", {"risk_level": "medium"}
    )
    assert updated["risk_level"] == "medium"

    control = api.call(
        "POST", "/controls", {"name": "Smoke Test Control"}, expect=201
    )
    control_id = control["id"]
    api.call("POST", "/controls", {"name": "Smoke Test Control"}, expect=409)
    mapping = api.call(
        "POST",
        "/controls/mappings",
        {
            "obligation_id": obligation_id,
            "control_id": control_id,
            "mapping_notes": "Smoke test mapping",
            "weight": 2,
        },
        expect=201,
    )
    api.call(
        "POST",
        "/controls/mappings",
        {"obligation_id": obligation_id, "control_id": control_id},
        expect=409,
    )
    api.call("DELETE", f"/controls/mappings/{mapping['id']}")
    print("[ok] obligations + controls + mappings")

    # Assessments, gaps, tasks, evidence --------------------------------------
    assessment = api.call(
        "POST",
        "/assessments",
        {
            "obligation_id": obligation_id,
            "score": 88,
            "reviewer_notes": "Smoke test assessment.",
        },
        expect=201,
    )
    gap = api.call(
        "POST",
        "/gaps",
        {
            "obligation_id": obligation_id,
            "name": "Smoke test gap",
            "description": "Gap raised during smoke testing.",
            "remediation_deadline": "2027-01-15T00:00:00Z",
        },
        expect=201,
    )
    gap_id = gap["id"]
    assert api.call("PATCH", f"/gaps/{gap_id}", {"is_resolved": True})["is_resolved"]
    assert not api.call("PATCH", f"/gaps/{gap_id}", {"is_resolved": False})["is_resolved"]

    task = api.call(
        "POST",
        "/remediation-tasks",
        {
            "gap_id": gap_id,
            "name": "Smoke test remediation task",
            "assignee_id": analyst["id"],
            "due_date": "2027-01-10T00:00:00Z",
        },
        expect=201,
    )
    done = api.call(
        "PATCH", f"/remediation-tasks/{task['id']}", {"status": "done"}
    )
    assert done["status"] == "done" and done["completed_at"] is not None
    reopened = api.call(
        "PATCH", f"/remediation-tasks/{task['id']}", {"status": "in_progress"}
    )
    assert reopened["status"] == "in_progress" and reopened["completed_at"] is None

    evidence = api.call(
        "POST",
        "/evidence",
        {
            "title": "Smoke test evidence",
            "obligation_id": obligation_id,
            "assessment_id": assessment["id"],
            "control_id": control_id,
            "description": "Evidence attached during smoke testing.",
        },
        expect=201,
    )
    assert evidence["id"] and evidence["obligation_name"] == "Smoke test obligation"
    api.call(
        "POST",
        "/evidence",
        {"title": "Evidence without a parent"},
        expect=422,
    )
    api.call(
        "POST",
        "/evidence",
        {"title": "Evidence via assessment", "assessment_id": assessment["id"]},
        expect=201,
    )
    print("[ok] assessments, gaps, tasks, evidence")

    # Approvals ---------------------------------------------------------------
    approval = api.call(
        "POST",
        "/approvals",
        {
            "title": "Smoke test approval request",
            "description": "Please approve the smoke test change.",
            "assignee_id": officer["id"],
        },
        expect=201,
    )
    approval_id = approval["id"]
    api.call(
        "POST",
        "/approvals",
        {"title": "Self approval", "assignee_id": analyst["id"]},
        expect=400,
    )
    api.call(
        "POST",
        f"/approvals/{approval_id}/decision",
        {"decision": "approved", "comments": "Requester cannot approve."},
        expect=403,
    )
    decided = api.call(
        "POST",
        f"/approvals/{approval_id}/decision",
        {"decision": "approved", "comments": "Approved during smoke testing."},
        expect=200,
        actor_id=officer["id"],
    )
    assert decided["status"] == "approved" and decided["decision_date"] is not None
    api.call(
        "POST",
        f"/approvals/{approval_id}/decision",
        {"decision": "rejected"},
        expect=409,
        actor_id=officer["id"],
    )
    history = api.call("GET", f"/approvals/{approval_id}/history")
    assert [entry["new_status"] for entry in history] == ["pending", "approved"]
    print("[ok] approvals: separation of duties + history")

    # Automation --------------------------------------------------------------
    derivation = api.call(
        "POST",
        "/agents/runs",
        {"agent_name": "obligation_derivation"},
        expect=201,
    )
    assert derivation["status"] == "completed" and derivation["step_count"] == 3
    triage = api.call(
        "POST", "/agents/runs", {"agent_name": "gap_triage"}, expect=201
    )
    assert triage["output_payload"]["open_gaps"] >= 1
    impact = api.call(
        "POST",
        "/agents/runs",
        {
            "agent_name": "impact_analysis",
            "input_payload": {"document_id": document_id},
        },
        expect=201,
    )
    assert impact["output_payload"]["requirements_in_scope"] == 2
    api.call(
        "POST",
        "/agents/runs",
        {
            "agent_name": "impact_analysis",
            "input_payload": {"document_id": "00000000-0000-0000-0000-000000000000"},
        },
        expect=400,
    )
    detail = api.call("GET", f"/agents/runs/{impact['run_id']}")
    assert len(detail["steps"]) == 3
    print("[ok] automation agents + run history")

    # Audit + dashboard deltas -------------------------------------------------
    audit = api.call("GET", "/audit-logs?action=agent_run&limit=50")
    assert any(entry["action"] == "agent_run.completed" for entry in audit)
    audit_all = api.call("GET", "/audit-logs?limit=200")
    actions = {entry["action"] for entry in audit_all}
    for expected_action in (
        "circular.ingested",
        "document.created",
        "requirement.extracted",
        "relationship.created",
        "obligation.created",
        "obligation.updated",
        "control.created",
        "mapping.created",
        "mapping.deleted",
        "assessment.created",
        "gap.created",
        "gap.resolved",
        "task.created",
        "task.updated",
        "evidence.created",
        "approval.requested",
        "approval.approved",
        "agent_run.completed",
    ):
        assert expected_action in actions, f"missing audit action: {expected_action}"

    final = api.call("GET", "/dashboard")["counts"]
    for key in ("circulars", "documents", "requirements", "obligations", "controls"):
        assert final[key] > baseline[key], f"{key} did not increase"
    # The smoke mapping was created and then deleted again.
    assert final["mappings"] == baseline["mappings"]
    print("[ok] audit trail + dashboard deltas")
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001/api/v1")
    args = parser.parse_args()
    try:
        run(args.base_url)
    except AssertionError as exc:
        print(f"SMOKE TEST FAILED: {exc}")
        sys.exit(1)

"""End-to-end A2A (Agent2Agent) v1.0 smoke test for RegulaFlow.

Exercises Agent Card discovery (``/.well-known/agent-card.json`` and the legacy
alias), caching/ETag handling, JSON-RPC protocol version negotiation, the
``SendMessage`` / ``GetTask`` / ``ListTasks`` / ``CancelTask`` methods, the
three deterministic skills, idempotency, pagination, development actor/org
headers, JSON-RPC error mappings and unsupported capability errors.

WARNING: this script creates agent runs. Run it only against a disposable
database, never against a workspace whose data matters.

Usage::

    python scripts/smoke_test_a2a.py --base-url http://127.0.0.1:8001
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any
from uuid import uuid4

SKILL_IDS = ("obligation_derivation", "gap_triage", "impact_analysis")


class Http:
    """Minimal HTTP helper that returns status, lower-cased headers and JSON."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
        expect: int | tuple[int, ...] = 200,
    ) -> tuple[int, dict[str, str], Any]:
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        else:
            data = raw_body
        req = urllib.request.Request(
            f"{self.base_url}{path}", data=data, method=method, headers=hdrs
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                status = resp.status
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            resp_headers = {k.lower(): v for k, v in exc.headers.items()}
            raw = exc.read()
        expected = (expect,) if isinstance(expect, int) else expect
        if status not in expected:
            preview = raw.decode("utf-8", errors="replace")[:500]
            raise AssertionError(
                f"{method} {path}: expected {expected}, got {status}: {preview}"
            )
        payload: Any = None
        if raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                payload = raw.decode("utf-8", errors="replace")
        return status, resp_headers, payload

    def api(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        expect: int | tuple[int, ...] = 200,
        actor_id: str | None = None,
        org_id: str | None = None,
    ) -> Any:
        headers: dict[str, str] = {}
        if actor_id:
            headers["X-Actor-Id"] = actor_id
        if org_id:
            headers["X-Organization-Id"] = org_id
        _status, _headers, payload = self.request(
            method, f"/api/v1{path}", body=body, headers=headers, expect=expect
        )
        return payload


class Rpc:
    """JSON-RPC helper bound to one actor/organization context."""

    def __init__(
        self,
        http: Http,
        *,
        actor_id: str | None = None,
        org_id: str | None = None,
    ) -> None:
        self.http = http
        self.actor_id = actor_id
        self.org_id = org_id

    def headers(self, version: str | None = "1.0") -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.actor_id:
            headers["X-Actor-Id"] = self.actor_id
        if self.org_id:
            headers["X-Organization-Id"] = self.org_id
        if version is not None:
            headers["A2A-Version"] = version
        return headers

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: Any = 1,
        version: str | None = "1.0",
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        envelope: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            envelope["params"] = params
        hdrs = self.headers(version)
        if headers:
            hdrs.update(headers)
        _status, resp_headers, payload = self.http.request(
            "POST", "/a2a/v1", body=envelope, headers=hdrs, expect=200
        )
        assert resp_headers.get("a2a-version") == "1.0", (
            f"missing/wrong A2A-Version response header: {resp_headers}"
        )
        assert isinstance(payload, dict), f"expected JSON-RPC object, got {payload!r}"
        assert payload.get("jsonrpc") == "2.0", payload
        return payload

    def result(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: Any = 1,
        version: str | None = "1.0",
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload = self.call(
            method,
            params,
            request_id=request_id,
            version=version,
            headers=headers,
        )
        assert "error" not in payload, f"{method} failed: {payload}"
        result = payload.get("result")
        assert isinstance(result, dict), f"{method} result is not an object: {payload}"
        return result

    def error(
        self,
        method: str,
        params: dict[str, Any] | None,
        *,
        code: int,
        request_id: Any = 1,
        version: str | None = "1.0",
        headers: dict[str, str] | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        payload = self.call(
            method,
            params,
            request_id=request_id,
            version=version,
            headers=headers,
        )
        err = payload.get("error")
        assert isinstance(err, dict), f"expected error for {method}, got {payload}"
        assert err.get("code") == code, (
            f"{method}: expected error code {code}, got {err.get('code')}: {err}"
        )
        assert isinstance(err.get("message"), str) and err["message"], err
        assert payload.get("id") == request_id, payload
        data = err.get("data")
        if data is not None:
            assert isinstance(data, list) and data, f"error.data must be non-empty array: {err}"
            for item in data:
                assert isinstance(item, dict) and isinstance(item.get("@type"), str), (
                    f"error.data entries need @type: {data}"
                )
            if reason is not None:
                reasons = [item.get("reason") for item in data]
                assert reason in reasons, f"expected reason {reason}, got {reasons}"
        elif reason is not None:
            raise AssertionError(f"expected error.data with reason {reason}: {err}")
        return err


def error_reason(err: dict[str, Any]) -> str:
    for item in err.get("data") or []:
        if isinstance(item, dict) and item.get("@type", "").endswith("google.rpc.ErrorInfo"):
            return str(item.get("reason"))
    raise AssertionError(f"missing ErrorInfo in {err}")


def error_metadata(err: dict[str, Any]) -> dict[str, Any]:
    for item in err.get("data") or []:
        if isinstance(item, dict) and item.get("@type", "").endswith("google.rpc.ErrorInfo"):
            metadata = item.get("metadata")
            return metadata if isinstance(metadata, dict) else {}
    raise AssertionError(f"missing ErrorInfo in {err}")


def bad_request_fields(err: dict[str, Any]) -> list[str]:
    fields: list[str] = []
    for item in err.get("data") or []:
        if isinstance(item, dict) and item.get("@type", "").endswith("google.rpc.BadRequest"):
            for violation in item.get("fieldViolations") or []:
                if isinstance(violation, dict) and isinstance(violation.get("field"), str):
                    fields.append(violation["field"])
    return fields


def send_params(
    message_id: str,
    parts: list[dict[str, Any]],
    *,
    metadata: dict[str, Any] | None = None,
    context_id: str | None = None,
    task_id: str | None = None,
    configuration: dict[str, Any] | None = None,
    request_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": parts,
    }
    if metadata is not None:
        message["metadata"] = metadata
    if context_id is not None:
        message["contextId"] = context_id
    if task_id is not None:
        message["taskId"] = task_id
    params: dict[str, Any] = {"message": message}
    if configuration is not None:
        params["configuration"] = configuration
    if request_metadata is not None:
        params["metadata"] = request_metadata
    return params


def assert_task_shape(task: dict[str, Any], *, expect_history: bool = True) -> None:
    assert isinstance(task.get("id"), str) and task["id"], task
    assert isinstance(task.get("contextId"), str) and task["contextId"], task
    status = task.get("status")
    assert isinstance(status, dict), task
    assert status.get("state") in {
        "TASK_STATE_COMPLETED",
        "TASK_STATE_FAILED",
        "TASK_STATE_WORKING",
    }, status
    assert isinstance(status.get("timestamp"), str) and status["timestamp"].endswith("Z"), status
    status_message = status.get("message")
    assert isinstance(status_message, dict), status
    assert status_message.get("role") == "ROLE_AGENT", status_message
    assert status_message.get("messageId") and status_message.get("parts"), status_message
    assert status_message.get("taskId") == task["id"], status_message
    assert status_message.get("contextId") == task["contextId"], status_message
    metadata = task.get("metadata")
    assert isinstance(metadata, dict) and metadata.get("runId") == task["id"], metadata
    assert metadata.get("agentName") in SKILL_IDS, metadata
    if expect_history:
        history = task.get("history")
        assert isinstance(history, list) and len(history) >= 1, task
        assert history[0].get("role") == "ROLE_USER" and history[0].get("parts"), history
        assert history[-1].get("role") == "ROLE_AGENT", history
    artifacts = task.get("artifacts")
    if status["state"] == "TASK_STATE_COMPLETED":
        assert isinstance(artifacts, list) and len(artifacts) == 1, task
        artifact = artifacts[0]
        assert artifact.get("artifactId") and artifact.get("name"), artifact
        assert isinstance(artifact.get("parts"), list) and artifact["parts"], artifact
        for part in artifact["parts"]:
            assert isinstance(part, dict), part
            content = [key for key in ("text", "raw", "url", "data") if key in part]
            assert len(content) == 1, part


def artifact_data(task: dict[str, Any]) -> dict[str, Any]:
    for artifact in task.get("artifacts") or []:
        for part in artifact.get("parts") or []:
            if "data" in part:
                return part["data"]
    raise AssertionError(f"no data artifact part in {task}")


def run(base_url: str) -> None:
    http = Http(base_url)

    for _ in range(60):
        try:
            health = http.api("GET", "/health")
            if health.get("status") == "healthy":
                break
        except Exception:
            time.sleep(0.5)
    else:
        raise SystemExit("Backend did not become healthy in time.")

    # Workspace metadata and agent catalog ------------------------------------
    meta = http.api("GET", "/meta")
    assert meta["a2a"]["protocol_version"] == "1.0", meta["a2a"]
    assert meta["a2a"]["agent_card_path"] == "/.well-known/agent-card.json"
    assert meta["a2a"]["jsonrpc_endpoint"] == "/a2a/v1"
    assert tuple(meta["a2a"]["skills"]) == SKILL_IDS
    assert meta["a2a"]["capabilities"] == {
        "streaming": False,
        "push_notifications": False,
        "extended_agent_card": False,
    }, meta["a2a"]
    users = {user["full_name"]: user for user in meta["users"]}
    analyst = users["Vikram Mehra"]
    officer = users["Ananya Rao"]
    org_id = meta["organization"]["id"]

    catalog = http.api("GET", "/agents/catalog")
    assert [item["name"] for item in catalog] == list(SKILL_IDS)
    for item in catalog:
        assert item["description"] and "a2a" in item["protocols"]
    print("[ok] meta exposes A2A capabilities + /agents/catalog lists three skills")

    # Agent Card discovery ----------------------------------------------------
    status, card_headers, card = http.request("GET", "/.well-known/agent-card.json")
    assert status == 200 and isinstance(card, dict), card
    assert card_headers.get("content-type", "").startswith("application/json"), card_headers
    assert "max-age=300" in card_headers.get("cache-control", ""), card_headers
    assert card_headers.get("access-control-allow-origin") == "*", card_headers
    etag = card_headers.get("etag")
    assert isinstance(etag, str) and etag.startswith('"') and etag.endswith('"'), card_headers

    expected_url = f"{base_url.rstrip('/')}/a2a/v1"
    assert card["name"] and card["description"], card
    assert "X-Actor-Id" in card["description"] and "authentication" in card["description"].lower()
    interfaces = card["supportedInterfaces"]
    assert isinstance(interfaces, list) and len(interfaces) == 1, interfaces
    assert interfaces[0] == {
        "url": expected_url,
        "protocolBinding": "JSONRPC",
        "protocolVersion": "1.0",
    }, interfaces[0]
    assert card["provider"]["organization"] == "RegulaFlow", card["provider"]
    assert card["version"], card
    assert card["documentationUrl"].endswith("/docs"), card
    assert card["capabilities"] == {
        "streaming": False,
        "pushNotifications": False,
        "extendedAgentCard": False,
    }, card
    assert "text/plain" in card["defaultInputModes"]
    assert "application/json" in card["defaultInputModes"]
    assert "application/json" in card["defaultOutputModes"]
    assert "text/plain" in card["defaultOutputModes"]
    skills = card["skills"]
    assert [skill["id"] for skill in skills] == list(SKILL_IDS), skills
    for skill in skills:
        for field in ("id", "name", "description", "tags", "examples", "inputModes", "outputModes"):
            assert skill.get(field), f"skill missing {field}: {skill}"
        assert "application/json" in skill["outputModes"]
    impact_skill = next(skill for skill in skills if skill["id"] == "impact_analysis")
    assert "application/json" in impact_skill["inputModes"]
    assert "document_id" in impact_skill["description"]

    # Conditional GET returns 304 without a body.
    status, cond_headers, cond_body = http.request(
        "GET",
        "/.well-known/agent-card.json",
        headers={"If-None-Match": etag},
        expect=304,
    )
    assert status == 304 and cond_body is None and cond_headers.get("etag") == etag, (
        status,
        cond_headers,
        cond_body,
    )
    # Legacy compatibility alias returns the same card.
    _status, _headers, legacy_card = http.request("GET", "/.well-known/agent.json")
    assert legacy_card == card, "legacy agent.json alias should return the same card"
    print("[ok] agent card discovery, schema, ETag/304 caching and legacy alias")

    rpc = Rpc(http)

    # Protocol version negotiation -------------------------------------------
    payload = rpc.call("ListTasks", {}, version=None)
    assert payload["error"]["code"] == -32009, payload
    assert error_reason(payload["error"]) == "VERSION_NOT_SUPPORTED"
    assert error_metadata(payload["error"])["requestedVersion"] == "0.3"
    assert error_metadata(payload["error"])["supportedVersions"] == "1.0"

    payload = rpc.call("ListTasks", {}, version="0.5")
    assert payload["error"]["code"] == -32009, payload
    assert error_metadata(payload["error"])["requestedVersion"] == "0.5"

    payload = rpc.call("ListTasks", {}, version="")
    assert payload["error"]["code"] == -32009, payload
    assert error_metadata(payload["error"])["requestedVersion"] == "0.3"

    # Query-parameter version is accepted as an alternative to the header.
    _status, _headers, payload = http.request(
        "POST",
        "/a2a/v1?A2A-Version=1.0",
        body={"jsonrpc": "2.0", "id": "q1", "method": "ListTasks", "params": {}},
        headers={"Content-Type": "application/json"},
    )
    assert payload.get("id") == "q1" and "result" in payload, payload
    print("[ok] A2A-Version negotiation: 1.0 accepted, 0.3/0.5/empty rejected (-32009)")

    # JSON-RPC envelope errors -----------------------------------------------
    _status, _headers, payload = http.request(
        "POST",
        "/a2a/v1",
        raw_body=b"{not-json",
        headers={"Content-Type": "application/json", "A2A-Version": "1.0"},
    )
    assert payload["error"]["code"] == -32700 and payload["id"] is None, payload

    _status, _headers, payload = http.request(
        "POST",
        "/a2a/v1",
        body=[{"jsonrpc": "2.0", "id": 1, "method": "ListTasks"}],
        headers={"Content-Type": "application/json", "A2A-Version": "1.0"},
    )
    assert payload["error"]["code"] == -32600 and payload["id"] is None, payload

    payload = rpc.call("ListTasks", {})
    assert "result" in payload, payload
    # Send malformed envelopes directly through the HTTP helper.
    for envelope in (
        {"jsonrpc": "1.0", "id": 7, "method": "ListTasks"},
        {"jsonrpc": "2.0", "method": "ListTasks"},
        {"jsonrpc": "2.0", "id": True, "method": "ListTasks"},
        {"jsonrpc": "2.0", "id": 8, "method": ""},
    ):
        _status, _headers, payload = http.request(
            "POST",
            "/a2a/v1",
            body=envelope,
            headers={"Content-Type": "application/json", "A2A-Version": "1.0"},
        )
        assert payload["error"]["code"] == -32600, (envelope, payload)

    err = rpc.error("ListTasks", [], code=-32602, request_id=9)
    assert "params" in bad_request_fields(err), err

    huge_body = {"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {"x": "a" * 300_000}}
    _status, _headers, payload = http.request(
        "POST",
        "/a2a/v1",
        body=huge_body,
        headers={"Content-Type": "application/json", "A2A-Version": "1.0"},
    )
    assert payload["error"]["code"] == -32600, payload
    print("[ok] JSON-RPC envelope validation and body-size limit")

    # Unsupported methods / capabilities --------------------------------------
    err = rpc.error("NoSuchMethod", {}, code=-32601)
    assert "data" not in err or err["data"] is None or isinstance(err["data"], list)

    for method in ("SendStreamingMessage", "SubscribeToTask", "GetExtendedAgentCard"):
        err = rpc.error(method, {}, code=-32004, reason="UNSUPPORTED_OPERATION")
        assert error_metadata(err)["method"] == method, err

    for method in (
        "CreateTaskPushNotificationConfig",
        "GetTaskPushNotificationConfig",
        "ListTaskPushNotificationConfigs",
        "DeleteTaskPushNotificationConfig",
    ):
        rpc.error(method, {}, code=-32003, reason="PUSH_NOTIFICATION_NOT_SUPPORTED")

    params = send_params("msg-push-config", [{"text": "Triage open gaps"}])
    params["configuration"] = {"taskPushNotificationConfig": {"url": "https://example.test/hook"}}
    rpc.error("SendMessage", params, code=-32003, reason="PUSH_NOTIFICATION_NOT_SUPPORTED")
    print("[ok] unknown method (-32601) and unsupported capabilities (-32004 / -32003)")

    # SendMessage: gap_triage by natural-language text ------------------------
    gap_params = send_params(
        "msg-gap-1",
        [{"text": "Triage open compliance gaps by deadline and risk."}],
        configuration={"acceptedOutputModes": ["application/json", "text/plain"]},
    )
    gap_task = rpc.result("SendMessage", gap_params, request_id="gap-1")
    assert_task_shape(gap_task)
    assert gap_task["status"]["state"] == "TASK_STATE_COMPLETED", gap_task
    gap_data = artifact_data(gap_task)
    assert gap_data["agent"] == "gap_triage", gap_data
    assert gap_data["open_gaps"] >= 1, gap_data
    assert len(gap_task["history"]) == 2, gap_task["history"]
    assert gap_task["history"][0]["messageId"] == "msg-gap-1", gap_task["history"][0]
    assert gap_task["history"][0]["taskId"] == gap_task["id"]
    assert gap_task["history"][0]["contextId"] == gap_task["contextId"]
    assert len(gap_task["artifacts"][0]["parts"]) == 2
    part_keys = {tuple(sorted(part.keys())) for part in gap_task["artifacts"][0]["parts"]}
    assert ("data", "mediaType") in part_keys and ("mediaType", "text") in part_keys, part_keys
    print("[ok] SendMessage gap_triage by natural-language text")

    task_id = gap_task["id"]
    context_id = gap_task["contextId"]

    # Idempotency: same messageId resolves to the same task and no new run.
    runs_before = http.api("GET", "/agents/runs")
    repeat_task = rpc.result("SendMessage", gap_params, request_id="gap-2")
    assert repeat_task["id"] == task_id, (repeat_task["id"], task_id)
    runs_after = http.api("GET", "/agents/runs")
    assert len(runs_after) == len(runs_before), (len(runs_before), len(runs_after))
    print("[ok] SendMessage idempotency by messageId")

    # GetTask -----------------------------------------------------------------
    fetched = rpc.result("GetTask", {"id": task_id})
    assert fetched["id"] == task_id and fetched["status"]["state"] == "TASK_STATE_COMPLETED"
    assert artifact_data(fetched) == gap_data
    no_history = rpc.result("GetTask", {"id": task_id, "historyLength": 0})
    assert "history" not in no_history, no_history
    one_history = rpc.result("GetTask", {"id": task_id, "historyLength": 1})
    assert len(one_history["history"]) == 1, one_history["history"]
    assert one_history["history"][0]["role"] == "ROLE_AGENT"
    rpc.error("GetTask", {"id": str(uuid4())}, code=-32001, reason="TASK_NOT_FOUND")
    rpc.error("GetTask", {"id": "not-a-uuid"}, code=-32001, reason="TASK_NOT_FOUND")
    rpc.error("GetTask", {}, code=-32602)
    rpc.error("GetTask", {"id": task_id, "historyLength": -1}, code=-32602)
    print("[ok] GetTask + historyLength semantics + TaskNotFoundError")

    # Runs created through A2A are regular agent runs, with audit entries.
    run_detail = http.api("GET", f"/agents/runs/{task_id}")
    assert run_detail["agent_name"] == "gap_triage" and run_detail["status"] == "completed"
    assert run_detail["user_name"] == "Vikram Mehra", run_detail["user_name"]
    assert run_detail["input_payload"]["_a2a"]["messageId"] == "msg-gap-1"
    assert run_detail["input_payload"]["_a2a"]["protocolVersion"] == "1.0"
    assert run_detail["input_payload"]["_a2a"]["contextId"] == context_id
    assert len(run_detail["steps"]) == 2 and run_detail["step_count"] == 2
    audit = http.api("GET", "/audit-logs?action=agent_run&limit=200")
    assert any(
        entry["action"] == "agent_run.completed" and entry["target_id"] == task_id
        for entry in audit
    ), "A2A task should record an agent_run.completed audit entry"
    print("[ok] A2A tasks reuse agent_runs persistence, steps and audit trail")

    # SendMessage: obligation_derivation via metadata.skillId + contextId -----
    obligation_params = send_params(
        "msg-obligation-1",
        [{"text": "Please run the requested compliance skill."}],
        metadata={"skillId": "obligation_derivation"},
        context_id="ctx-smoke-1",
    )
    obligation_task = rpc.result("SendMessage", obligation_params, request_id="obl-1")
    assert_task_shape(obligation_task)
    assert obligation_task["status"]["state"] == "TASK_STATE_COMPLETED"
    assert obligation_task["contextId"] == "ctx-smoke-1"
    obligation_data = artifact_data(obligation_task)
    assert obligation_data["agent"] == "obligation_derivation", obligation_data
    for key in ("total_current_requirements", "covered_requirements", "uncovered_requirements"):
        assert isinstance(obligation_data[key], int), obligation_data
    assert isinstance(obligation_data["suggestions"], list), obligation_data
    assert obligation_task["history"][0]["contextId"] == "ctx-smoke-1"
    fetched_obligation = rpc.result("GetTask", {"id": obligation_task["id"]})
    assert fetched_obligation["contextId"] == "ctx-smoke-1"
    print("[ok] SendMessage obligation_derivation via metadata.skillId + explicit contextId")

    # SendMessage: impact_analysis via DataPart and params metadata -----------
    documents = http.api("GET", "/library/documents")
    assert documents, "demo workspace should contain at least one document"
    document_id = documents[0]["document_id"]
    impact_params = send_params(
        "msg-impact-1",
        [{"data": {"document_id": document_id}, "mediaType": "application/json"}],
        metadata={"skillId": "impact_analysis"},
    )
    impact_task = rpc.result("SendMessage", impact_params, request_id="impact-1")
    assert_task_shape(impact_task)
    assert impact_task["status"]["state"] == "TASK_STATE_COMPLETED"
    impact_data = artifact_data(impact_task)
    assert impact_data["agent"] == "impact_analysis", impact_data
    assert impact_data["scope"]["document_id"] == document_id, impact_data["scope"]
    assert impact_data["requirements_in_scope"] >= 1, impact_data
    impact_detail = http.api("GET", f"/agents/runs/{impact_task['id']}")
    assert impact_detail["input_payload"]["document_id"] == document_id
    assert impact_detail["input_payload"]["_a2a"]["skillId"] == "impact_analysis"

    # Skill selection via params.metadata and output modes filtering.
    text_only_params = send_params(
        "msg-text-only",
        [{"text": "Triage open gaps."}],
        configuration={"acceptedOutputModes": ["text/plain"]},
    )
    text_only_params["metadata"] = {"skillId": "gap_triage"}
    text_task = rpc.result("SendMessage", text_only_params, request_id="text-1")
    assert text_task["status"]["state"] == "TASK_STATE_COMPLETED"
    text_parts = text_task["artifacts"][0]["parts"]
    assert len(text_parts) == 1 and "text" in text_parts[0], text_parts
    assert "data" not in text_parts[0], text_parts
    print("[ok] SendMessage impact_analysis via DataPart + params metadata and text-only output")

    # SendMessage validation and content type errors --------------------------
    rpc.error(
        "SendMessage",
        send_params("msg-file", [{"url": "https://example.test/file.pdf", "mediaType": "application/pdf"}]),
        code=-32005,
        reason="CONTENT_TYPE_NOT_SUPPORTED",
    )
    rpc.error(
        "SendMessage",
        send_params("msg-bad-media", [{"data": {"a": 1}, "mediaType": "image/png"}]),
        code=-32005,
        reason="CONTENT_TYPE_NOT_SUPPORTED",
    )
    rpc.error(
        "SendMessage",
        send_params("msg-bad-text-media", [{"text": "<b>hi</b>", "mediaType": "text/html"}]),
        code=-32005,
        reason="CONTENT_TYPE_NOT_SUPPORTED",
    )
    bad_output = send_params("msg-bad-output", [{"text": "Triage open gaps"}])
    bad_output["configuration"] = {"acceptedOutputModes": ["image/png"]}
    rpc.error("SendMessage", bad_output, code=-32005, reason="CONTENT_TYPE_NOT_SUPPORTED")

    rpc.error("SendMessage", send_params("msg-empty", []), code=-32602)
    rpc.error(
        "SendMessage",
        send_params("msg-two-contents", [{"text": "hi", "data": {"x": 1}}]),
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params("msg-no-role", [{"text": "hi"}]) | {"message": {"messageId": "x", "parts": [{"text": "hi"}]}},
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params("msg-agent-role", [{"text": "hi"}], metadata={"skillId": "gap_triage"})
        | {"message": {"messageId": "msg-agent-role", "role": "ROLE_AGENT", "parts": [{"text": "hi"}]}},
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params("msg-unknown-skill", [{"text": "hi"}], metadata={"skillId": "make_coffee"}),
        code=-32602,
    )
    rpc.error("SendMessage", send_params("msg-no-skill", [{"text": "hello there"}]), code=-32602)
    rpc.error(
        "SendMessage",
        send_params("msg-tenant", [{"text": "Triage open gaps"}], request_metadata={"skillId": "gap_triage"})
        | {"tenant": "some-tenant"},
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params("msg-bad-config", [{"text": "Triage open gaps"}])
        | {"configuration": "not-an-object"},
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params("msg-bad-history", [{"text": "Triage open gaps"}])
        | {"configuration": {"historyLength": -3}},
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params(
            "msg-bad-document",
            [{"data": {"document_id": "00000000-0000-0000-0000-000000000000"}}],
            metadata={"skillId": "impact_analysis"},
        ),
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params(
            "msg-bad-document-uuid",
            [{"data": {"document_id": "not-a-uuid"}}],
            metadata={"skillId": "impact_analysis"},
        ),
        code=-32602,
    )
    # Failed runs leave an audit trail but return an InvalidParams error.
    rpc.error(
        "SendMessage",
        send_params(
            "msg-followup",
            [{"text": "Continue this task."}],
            metadata={"skillId": "gap_triage"},
            task_id=task_id,
        ),
        code=-32004,
        reason="UNSUPPORTED_OPERATION",
    )
    rpc.error(
        "SendMessage",
        send_params(
            "msg-followup-mismatch",
            [{"text": "Continue this task."}],
            metadata={"skillId": "gap_triage"},
            task_id=task_id,
            context_id="ctx-other",
        ),
        code=-32602,
    )
    rpc.error(
        "SendMessage",
        send_params(
            "msg-followup-missing",
            [{"text": "Continue this task."}],
            metadata={"skillId": "gap_triage"},
            task_id=str(uuid4()),
        ),
        code=-32001,
        reason="TASK_NOT_FOUND",
    )
    print("[ok] SendMessage validation, content-type (-32005) and follow-up task errors")

    # CancelTask --------------------------------------------------------------
    rpc.error("CancelTask", {"id": task_id}, code=-32002, reason="TASK_NOT_CANCELABLE")
    rpc.error("CancelTask", {"id": str(uuid4())}, code=-32001, reason="TASK_NOT_FOUND")
    rpc.error("CancelTask", {}, code=-32602)
    print("[ok] CancelTask rejects completed tasks (-32002) and unknown ids (-32001)")

    # ListTasks ---------------------------------------------------------------
    listing = rpc.result("ListTasks", {})
    assert isinstance(listing["tasks"], list) and listing["totalSize"] >= 4, listing
    assert listing["nextPageToken"] == "" or isinstance(listing["nextPageToken"], str)
    assert listing["pageSize"] == 50, listing
    ids = {task["id"] for task in listing["tasks"]}
    assert {task_id, obligation_task["id"], impact_task["id"], text_task["id"]} <= ids, ids
    for task in listing["tasks"]:
        assert "artifacts" not in task, "includeArtifacts defaults to false and must omit the field"
    assert listing["nextPageToken"] == "" or len(listing["tasks"]) == 50, listing

    with_artifacts = rpc.result("ListTasks", {"includeArtifacts": True, "pageSize": 100})
    assert with_artifacts["totalSize"] >= 4
    gap_in_list = next(task for task in with_artifacts["tasks"] if task["id"] == task_id)
    assert gap_in_list["artifacts"], gap_in_list
    assert artifact_data(gap_in_list) == gap_data

    by_context = rpc.result("ListTasks", {"contextId": context_id})
    assert by_context["totalSize"] == 1 and by_context["tasks"][0]["id"] == task_id, by_context
    by_explicit_context = rpc.result("ListTasks", {"contextId": "ctx-smoke-1"})
    assert by_explicit_context["totalSize"] == 1
    assert by_explicit_context["tasks"][0]["id"] == obligation_task["id"]

    completed = rpc.result("ListTasks", {"status": "TASK_STATE_COMPLETED", "pageSize": 100})
    assert all(task["status"]["state"] == "TASK_STATE_COMPLETED" for task in completed["tasks"])
    assert completed["totalSize"] >= 4
    failed = rpc.result("ListTasks", {"status": "TASK_STATE_FAILED", "pageSize": 100})
    assert all(task["status"]["state"] == "TASK_STATE_FAILED" for task in failed["tasks"])
    assert task_id not in {task["id"] for task in failed["tasks"]}

    future = rpc.result("ListTasks", {"statusTimestampAfter": "2999-01-01T00:00:00Z"})
    assert future["tasks"] == [] and future["totalSize"] == 0 and future["nextPageToken"] == ""
    past = rpc.result("ListTasks", {"statusTimestampAfter": "2000-01-01T00:00:00Z"})
    assert past["totalSize"] == listing["totalSize"], (past["totalSize"], listing["totalSize"])
    assert failed["totalSize"] >= 2, failed
    assert completed["totalSize"] + failed["totalSize"] == listing["totalSize"], (
        completed["totalSize"],
        failed["totalSize"],
        listing["totalSize"],
    )

    page1 = rpc.result("ListTasks", {"pageSize": 1, "historyLength": 0})
    assert len(page1["tasks"]) == 1 and page1["pageSize"] == 1, page1
    assert page1["nextPageToken"] and page1["totalSize"] == listing["totalSize"], page1
    page2 = rpc.result("ListTasks", {"pageSize": 1, "pageToken": page1["nextPageToken"]})
    assert len(page2["tasks"]) == 1 and page2["tasks"][0]["id"] != page1["tasks"][0]["id"], page2
    assert "history" not in page1["tasks"][0], page1
    ordered_ids = [task["id"] for task in listing["tasks"]]
    assert ordered_ids[:2] == [page1["tasks"][0]["id"], page2["tasks"][0]["id"]], ordered_ids[:2]
    page3 = rpc.result("ListTasks", {"pageSize": 1, "pageToken": page2["nextPageToken"]})
    assert page3["tasks"][0]["id"] == ordered_ids[2], page3
    assert page3["totalSize"] == listing["totalSize"], page3

    for bad_params in (
        {"pageSize": 0},
        {"pageSize": 101},
        {"pageSize": True},
        {"status": "BOGUS"},
        {"pageToken": "not-a-valid-token"},
        {"historyLength": -1},
        {"includeArtifacts": "yes"},
        {"statusTimestampAfter": "yesterday"},
        {"contextId": ""},
    ):
        rpc.error("ListTasks", bad_params, code=-32602)
    print("[ok] ListTasks filtering, context scoping, artifact omission, sorting and cursor pagination")

    # Development actor / organization headers --------------------------------
    officer_rpc = Rpc(http, actor_id=officer["id"], org_id=org_id)
    officer_task = officer_rpc.result(
        "SendMessage",
        send_params("msg-officer-1", [{"text": "Triage gaps."}], metadata={"skillId": "gap_triage"}),
        request_id="officer-1",
    )
    assert_task_shape(officer_task)
    officer_detail = http.api("GET", f"/agents/runs/{officer_task['id']}")
    assert officer_detail["user_id"] == officer["id"], officer_detail
    assert officer_detail["user_name"] == "Ananya Rao", officer_detail
    # The organization scoping header is accepted and tasks remain visible.
    assert rpc.result("GetTask", {"id": officer_task["id"]})["id"] == officer_task["id"]

    rpc.error(
        "ListTasks",
        {},
        code=-32602,
        headers={"X-Actor-Id": "not-a-uuid"},
    )
    rpc.error(
        "ListTasks",
        {},
        code=-32602,
        headers={"X-Actor-Id": str(uuid4())},
    )
    rpc.error(
        "ListTasks",
        {},
        code=-32602,
        headers={"X-Organization-Id": "not-a-uuid"},
    )
    rpc.error(
        "ListTasks",
        {},
        code=-32602,
        headers={"X-Organization-Id": str(uuid4())},
    )
    err = rpc.error("ListTasks", {}, code=-32602, headers={"X-Actor-Id": "bad"})
    assert "header.X-Actor-Id" in bad_request_fields(err), err
    err = rpc.error(
        "ListTasks", {}, code=-32602, headers={"X-Organization-Id": "bad"}
    )
    assert "header.X-Organization-Id" in bad_request_fields(err), err
    print("[ok] development X-Actor-Id / X-Organization-Id headers for A2A requests")

    print("A2A SMOKE TEST PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    args = parser.parse_args()
    try:
        run(args.base_url)
    except AssertionError as exc:
        print(f"A2A SMOKE TEST FAILED: {exc}")
        sys.exit(1)

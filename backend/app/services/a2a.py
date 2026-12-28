"""A2A (Agent2Agent) protocol support for RegulaFlow agents.

Implements the server side of the A2A v1.0 JSON-RPC binding:

* an Agent Card describing the agent, its interface and its skills;
* JSON-RPC methods ``SendMessage``, ``GetTask``, ``ListTasks`` and
  ``CancelTask``;
* spec-compliant errors for unsupported capabilities (streaming, push
  notifications, extended agent cards).

A2A tasks are stored as ``AgentRun`` rows so that the existing automation run
history, steps, outputs and audit trail remain the single source of truth.
A2A-specific metadata (context id, message id, the incoming message) is kept
under ``input_payload["_a2a"]``; the rule-based agents ignore that key.

The development workspace does not have production authentication yet. Like
the rest of the API, callers select the acting user and organization with the
``X-Actor-Id`` and ``X-Organization-Id`` headers (or fall back to the seeded
defaults). This is a development stand-in and not a security boundary.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import API_VERSION
from app.models import AgentRun, Organization, User
from app.services.agents import AGENT_DEFINITIONS, AGENT_NAMES, execute_agent_run
from app.services.common import DEFAULT_ACTOR_EMAIL, record_audit, utcnow

logger = logging.getLogger(__name__)

A2A_PROTOCOL_VERSION = "1.0"
A2A_SUPPORTED_VERSIONS = ("1.0",)
A2A_CARD_PATH = "/.well-known/agent-card.json"
A2A_LEGACY_CARD_PATH = "/.well-known/agent.json"
A2A_ENDPOINT_PATH = "/a2a/v1"
A2A_AGENT_NAME = "RegulaFlow Compliance Agent"

# JSON-RPC 2.0 standard error codes.
JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603

# A2A-specific error codes (spec section 5.4).
A2A_TASK_NOT_FOUND = -32001
A2A_TASK_NOT_CANCELABLE = -32002
A2A_PUSH_NOTIFICATION_NOT_SUPPORTED = -32003
A2A_UNSUPPORTED_OPERATION = -32004
A2A_CONTENT_TYPE_NOT_SUPPORTED = -32005
A2A_INVALID_AGENT_RESPONSE = -32006
A2A_EXTENDED_CARD_NOT_CONFIGURED = -32007
A2A_EXTENSION_SUPPORT_REQUIRED = -32008
A2A_VERSION_NOT_SUPPORTED = -32009

TASK_STATE_UNSPECIFIED = "TASK_STATE_UNSPECIFIED"
TASK_STATE_WORKING = "TASK_STATE_WORKING"
TASK_STATE_COMPLETED = "TASK_STATE_COMPLETED"
TASK_STATE_FAILED = "TASK_STATE_FAILED"
TASK_STATE_CANCELED = "TASK_STATE_CANCELED"
TASK_STATE_REJECTED = "TASK_STATE_REJECTED"

TASK_STATES = (
    "TASK_STATE_UNSPECIFIED",
    "TASK_STATE_SUBMITTED",
    "TASK_STATE_WORKING",
    "TASK_STATE_COMPLETED",
    "TASK_STATE_FAILED",
    "TASK_STATE_CANCELED",
    "TASK_STATE_INPUT_REQUIRED",
    "TASK_STATE_REJECTED",
    "TASK_STATE_AUTH_REQUIRED",
)
TERMINAL_STATES = frozenset(
    {
        TASK_STATE_COMPLETED,
        TASK_STATE_FAILED,
        TASK_STATE_CANCELED,
        TASK_STATE_REJECTED,
    }
)

_PUSH_NOTIFICATION_METHODS = frozenset(
    {
        "CreateTaskPushNotificationConfig",
        "GetTaskPushNotificationConfig",
        "ListTaskPushNotificationConfigs",
        "DeleteTaskPushNotificationConfig",
    }
)

_SUPPORTED_OUTPUT_MODES = ("application/json", "text/plain")
_MAX_MESSAGE_PARTS = 20
_MAX_MESSAGE_ID_LENGTH = 200
_MAX_TEXT_LENGTH = 20_000
_MAX_DATA_BYTES = 100_000
_PART_CONTENT_KEYS = ("text", "raw", "url", "data")
_SKILL_KEYS = ("skillId", "skill_id", "agent_name", "agentName", "skill")


class A2AError(Exception):
    """A JSON-RPC error that maps onto the A2A error model."""

    def __init__(self, code: int, message: str, data: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


# ---------------------------------------------------------------------------
# Agent Card
# ---------------------------------------------------------------------------


def build_agent_card(base_url: str) -> dict[str, Any]:
    """Build the public A2A v1.0 Agent Card for the given public base URL."""
    base = base_url.rstrip("/")
    skills: list[dict[str, Any]] = []
    for item in AGENT_DEFINITIONS:
        input_modes = (
            ["text/plain", "application/json"]
            if item.get("input_fields")
            else ["text/plain"]
        )
        skills.append(
            {
                "id": item["name"],
                "name": item["title"],
                "description": (
                    f"{item['description']} Invoke this skill by setting "
                    f"metadata.skillId to '{item['name']}' (on the message or request "
                    "params) or by sending matching natural-language text."
                ),
                "tags": list(item["tags"]),
                "examples": list(item["examples"]),
                "inputModes": input_modes,
                "outputModes": list(_SUPPORTED_OUTPUT_MODES),
            }
        )

    return {
        "name": A2A_AGENT_NAME,
        "description": (
            "RegulaFlow's compliance agent for banking regulatory intelligence. It "
            "derives obligations from current regulatory requirements, triages open "
            "compliance gaps, and performs document or circular impact analysis using "
            "deterministic, offline, rule-based skills (no external LLM). Development "
            "access mode: caller identity is selected with the X-Actor-Id and "
            "X-Organization-Id request headers; production authentication is not yet "
            "enforced."
        ),
        "supportedInterfaces": [
            {
                "url": f"{base}{A2A_ENDPOINT_PATH}",
                "protocolBinding": "JSONRPC",
                "protocolVersion": A2A_PROTOCOL_VERSION,
            }
        ],
        "provider": {"organization": "RegulaFlow", "url": f"{base}/docs"},
        "version": API_VERSION,
        "documentationUrl": f"{base}/docs",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "extendedAgentCard": False,
        },
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": list(_SUPPORTED_OUTPUT_MODES),
        "skills": skills,
    }


def a2a_capabilities() -> dict[str, Any]:
    """Return a small descriptor used by the workspace metadata endpoint."""
    return {
        "protocol_version": A2A_PROTOCOL_VERSION,
        "agent_card_path": A2A_CARD_PATH,
        "legacy_card_path": A2A_LEGACY_CARD_PATH,
        "jsonrpc_endpoint": A2A_ENDPOINT_PATH,
        "protocol_binding": "JSONRPC",
        "skills": list(AGENT_NAMES),
        "capabilities": {
            "streaming": False,
            "push_notifications": False,
            "extended_agent_card": False,
        },
        "authentication": (
            "Development access mode: trusted X-Actor-Id and X-Organization-Id "
            "headers, not production authentication."
        ),
    }


# ---------------------------------------------------------------------------
# JSON-RPC helpers and error shapes
# ---------------------------------------------------------------------------


def _error_info(reason: str, metadata: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": reason,
        "domain": "a2a-protocol.org",
        "metadata": metadata or {},
    }


def _bad_request(field: str, description: str) -> dict[str, Any]:
    return {
        "@type": "type.googleapis.com/google.rpc.BadRequest",
        "fieldViolations": [{"field": field, "description": description}],
    }


def jsonrpc_error(
    request_id: Any,
    code: int,
    message: str,
    data: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a JSON-RPC 2.0 error response object."""
    error: dict[str, Any] = {"code": code, "message": message}
    if data:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _invalid(field: str, description: str) -> A2AError:
    return A2AError(
        JSONRPC_INVALID_PARAMS,
        "Invalid parameters",
        [_bad_request(field, description)],
    )


def _task_not_found(raw_id: Any) -> A2AError:
    return A2AError(
        A2A_TASK_NOT_FOUND,
        "Task not found",
        [_error_info("TASK_NOT_FOUND", {"taskId": str(raw_id)})],
    )


def _push_not_supported() -> A2AError:
    return A2AError(
        A2A_PUSH_NOTIFICATION_NOT_SUPPORTED,
        "Push notifications are not supported by this agent.",
        [_error_info("PUSH_NOTIFICATION_NOT_SUPPORTED")],
    )


def _unsupported_operation(detail: str, metadata: dict[str, str] | None = None) -> A2AError:
    return A2AError(
        A2A_UNSUPPORTED_OPERATION,
        detail,
        [_error_info("UNSUPPORTED_OPERATION", metadata)],
    )


def _content_type_not_supported(
    detail: str, metadata: dict[str, str] | None = None
) -> A2AError:
    return A2AError(
        A2A_CONTENT_TYPE_NOT_SUPPORTED,
        detail,
        [_error_info("CONTENT_TYPE_NOT_SUPPORTED", metadata)],
    )


# ---------------------------------------------------------------------------
# Tenant / acting user resolution (development headers)
# ---------------------------------------------------------------------------


def _header_error(field: str, description: str) -> A2AError:
    return _invalid(field, description)


def _resolve_organization(session: Session, header: str | None) -> Organization:
    raw = header.strip() if isinstance(header, str) else ""
    if raw:
        try:
            org_id = UUID(raw)
        except ValueError as exc:
            raise _header_error(
                "header.X-Organization-Id", "Must be a valid organization UUID."
            ) from exc
        org = session.get(Organization, org_id)
        if org is None or not org.is_active:
            raise _header_error(
                "header.X-Organization-Id", "Organization not found or inactive."
            )
        return org
    org = session.scalar(
        select(Organization)
        .where(Organization.is_active.is_(True))
        .order_by(Organization.created_at, Organization.name)
        .limit(1)
    )
    if org is None:
        raise _header_error(
            "header.X-Organization-Id",
            "No active organization exists yet. The database has not been seeded.",
        )
    return org


def _resolve_actor(session: Session, header: str | None) -> User:
    raw = header.strip() if isinstance(header, str) else ""
    if raw:
        try:
            actor_id = UUID(raw)
        except ValueError as exc:
            raise _header_error(
                "header.X-Actor-Id", "Must be a valid acting user UUID."
            ) from exc
        user = session.get(User, actor_id)
        if user is None or not user.is_active:
            raise _header_error("header.X-Actor-Id", "Unknown or inactive acting user.")
        return user
    user = session.scalar(
        select(User).where(User.email == DEFAULT_ACTOR_EMAIL, User.is_active.is_(True))
    )
    if user is None:
        user = session.scalar(
            select(User)
            .where(User.is_active.is_(True))
            .order_by(User.created_at, User.email)
            .limit(1)
        )
    if user is None:
        raise _header_error(
            "header.X-Actor-Id", "No active users exist yet. The database has not been seeded."
        )
    return user


# ---------------------------------------------------------------------------
# Task serialisation (AgentRun -> A2A Task)
# ---------------------------------------------------------------------------


def _run_meta(run: AgentRun) -> dict[str, Any]:
    payload = run.input_payload if isinstance(run.input_payload, dict) else {}
    meta = payload.get("_a2a")
    return meta if isinstance(meta, dict) else {}


def _run_context_id(run: AgentRun) -> str:
    context_id = _run_meta(run).get("contextId")
    if isinstance(context_id, str) and context_id:
        return context_id
    return str(run.run_id)


def _run_timestamp(run: AgentRun) -> datetime:
    value = run.completed_at or run.started_at
    if value is None:
        return datetime(1970, 1, 1, tzinfo=UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso_z(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _uuid5(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"regulaflow:a2a:{name}"))


def task_state_for_run(run: AgentRun) -> str:
    """Map an AgentRun status onto a canonical A2A TaskState value."""
    status = (run.status or "").strip().lower()
    if status in {"completed", "complete", "succeeded", "success"}:
        return TASK_STATE_COMPLETED
    if status in {"failed", "failure", "error"}:
        return TASK_STATE_FAILED
    if status in {"canceled", "cancelled"}:
        return TASK_STATE_CANCELED
    if status in {"rejected"}:
        return TASK_STATE_REJECTED
    if status in {"queued", "pending", "submitted", "running", "in_progress", "working"}:
        return TASK_STATE_WORKING
    return TASK_STATE_UNSPECIFIED


def _summary_text(run: AgentRun, state: str) -> str:
    output = run.output_payload if isinstance(run.output_payload, dict) else {}
    agent_name = run.agent_name
    if state == TASK_STATE_COMPLETED:
        if agent_name == "obligation_derivation":
            total = output.get("total_current_requirements", 0)
            uncovered = output.get("uncovered_requirements", 0)
            covered = output.get("covered_requirements", 0)
            return (
                f"Obligation derivation completed: {uncovered} uncovered of {total} "
                f"current requirements ({covered} already covered)."
            )
        if agent_name == "gap_triage":
            return (
                "Gap triage completed: "
                f"{output.get('open_gaps', 0)} open gaps, "
                f"{output.get('overdue', 0)} overdue, "
                f"{output.get('due_soon', 0)} due within 14 days."
            )
        if agent_name == "impact_analysis":
            affected = output.get("affected_obligations")
            affected_count = len(affected) if isinstance(affected, list) else 0
            return (
                "Impact analysis completed: "
                f"{output.get('requirements_in_scope', 0)} requirements in scope, "
                f"{affected_count} affected obligations, "
                f"{output.get('unmapped_obligation_count', 0)} with no control mapping."
            )
        return f"{agent_name} completed."
    if state == TASK_STATE_FAILED:
        return f"Agent run failed: {output.get('error', 'unknown error')}"
    if state == TASK_STATE_CANCELED:
        return "The task was canceled."
    if state == TASK_STATE_REJECTED:
        return "The task was rejected."
    return f"{agent_name} is {state.replace('TASK_STATE_', '').lower() or 'in progress'}."


def _history_for_run(
    run: AgentRun, context_id: str, status_message: dict[str, Any]
) -> list[dict[str, Any]]:
    stored = _run_meta(run).get("message")
    if isinstance(stored, dict):
        user_message = dict(stored)
        user_message["contextId"] = context_id
        user_message["taskId"] = str(run.run_id)
        user_message.setdefault("messageId", _uuid5(f"{run.run_id}:user"))
        user_message.setdefault("role", "ROLE_USER")
        parts = user_message.get("parts")
        if not isinstance(parts, list) or not parts:
            user_message["parts"] = [{"text": f"Run {run.agent_name}"}]
    else:
        payload = run.input_payload if isinstance(run.input_payload, dict) else {}
        visible = {key: value for key, value in payload.items() if key != "_a2a"}
        text = f"Run {run.agent_name}"
        if visible:
            text += " with input " + json.dumps(
                visible, ensure_ascii=False, sort_keys=True, default=str
            )
        user_message = {
            "messageId": _uuid5(f"{run.run_id}:user"),
            "contextId": context_id,
            "taskId": str(run.run_id),
            "role": "ROLE_USER",
            "parts": [{"text": text}],
        }
    return [user_message, status_message]


def _artifact_parts(
    run: AgentRun, output_modes: set[str] | None
) -> list[dict[str, Any]]:
    output = run.output_payload if isinstance(run.output_payload, dict) else {}
    parts: list[dict[str, Any]] = []
    if output_modes is None or "application/json" in output_modes:
        parts.append({"data": output, "mediaType": "application/json"})
    if output_modes is None or "text/plain" in output_modes:
        parts.append(
            {
                "text": _summary_text(run, TASK_STATE_COMPLETED),
                "mediaType": "text/plain",
            }
        )
    return parts


def task_to_dict(
    run: AgentRun,
    *,
    history_length: int | None = None,
    include_artifacts: bool = True,
    output_modes: set[str] | None = None,
) -> dict[str, Any]:
    """Serialise an AgentRun as an A2A Task object."""
    state = task_state_for_run(run)
    context_id = _run_context_id(run)
    status_message = {
        "messageId": _uuid5(f"{run.run_id}:status"),
        "contextId": context_id,
        "taskId": str(run.run_id),
        "role": "ROLE_AGENT",
        "parts": [
            {
                "text": _summary_text(run, state),
                "mediaType": "text/plain",
            }
        ],
    }
    task: dict[str, Any] = {
        "id": str(run.run_id),
        "contextId": context_id,
        "status": {
            "state": state,
            "message": status_message,
            "timestamp": _iso_z(_run_timestamp(run)),
        },
        "metadata": {"agentName": run.agent_name, "runId": str(run.run_id)},
    }

    if history_length != 0:
        history = _history_for_run(run, context_id, status_message)
        if history_length is not None and history_length > 0:
            history = history[-history_length:]
        task["history"] = history

    if include_artifacts:
        if state == TASK_STATE_COMPLETED:
            parts = _artifact_parts(run, output_modes)
            task["artifacts"] = [
                {
                    "artifactId": _uuid5(f"{run.run_id}:artifact"),
                    "name": f"{run.agent_name}-result",
                    "description": f"Structured result of the {run.agent_name} skill.",
                    "parts": parts,
                }
            ]
        else:
            task["artifacts"] = []
    return task


# ---------------------------------------------------------------------------
# Request parameter parsing
# ---------------------------------------------------------------------------


def _validate_tenant(params: dict[str, Any]) -> None:
    if "tenant" not in params or params["tenant"] is None:
        return
    tenant = params["tenant"]
    if not isinstance(tenant, str):
        raise _invalid("tenant", "Must be a string.")
    if tenant:
        raise _invalid(
            "tenant",
            "This agent interface does not declare a tenant; omit the tenant field.",
        )


def _parse_history_length(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _invalid(field, "Must be a non-negative integer.")
    return value


def _parse_output_modes(value: Any) -> set[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise _invalid(
            "configuration.acceptedOutputModes",
            "Must be an array of media type strings.",
        )
    if not value:
        return None
    normalized = {item.split(";")[0].strip().lower() for item in value}
    supported = normalized & set(_SUPPORTED_OUTPUT_MODES)
    if not supported:
        raise _content_type_not_supported(
            "None of the accepted output modes are supported by this agent.",
            {
                "acceptedOutputModes": ", ".join(sorted(normalized)),
                "supportedOutputModes": ", ".join(_SUPPORTED_OUTPUT_MODES),
            },
        )
    return supported


def _parse_message(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _invalid("message", "Must be an object.")

    message_id = raw.get("messageId")
    if not isinstance(message_id, str) or not message_id.strip():
        raise _invalid("message.messageId", "Must be a non-empty string.")
    if len(message_id) > _MAX_MESSAGE_ID_LENGTH:
        raise _invalid(
            "message.messageId",
            f"Must be at most {_MAX_MESSAGE_ID_LENGTH} characters.",
        )

    role = raw.get("role")
    if role != "ROLE_USER":
        raise _invalid("message.role", "Must be 'ROLE_USER' for client messages.")

    message: dict[str, Any] = {"messageId": message_id, "role": "ROLE_USER"}
    for key in ("contextId", "taskId"):
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise _invalid(f"message.{key}", "Must be a non-empty string.")
        if len(value) > _MAX_MESSAGE_ID_LENGTH:
            raise _invalid(
                f"message.{key}",
                f"Must be at most {_MAX_MESSAGE_ID_LENGTH} characters.",
            )
        message[key] = value

    metadata = raw.get("metadata")
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise _invalid("message.metadata", "Must be an object.")

    parts = raw.get("parts")
    if not isinstance(parts, list) or not parts:
        raise _invalid("message.parts", "At least one part is required.")
    if len(parts) > _MAX_MESSAGE_PARTS:
        raise _invalid(
            "message.parts", f"At most {_MAX_MESSAGE_PARTS} parts are supported."
        )

    normalized_parts: list[dict[str, Any]] = []
    text_chunks: list[str] = []
    data_payload: dict[str, Any] = {}
    has_data = False

    for index, part in enumerate(parts):
        field = f"message.parts[{index}]"
        if not isinstance(part, dict):
            raise _invalid(field, "Must be an object.")
        content_keys = [key for key in _PART_CONTENT_KEYS if key in part]
        if len(content_keys) != 1:
            raise _invalid(
                field,
                "A Part must contain exactly one of text, raw, url or data.",
            )
        content_key = content_keys[0]

        media_type = part.get("mediaType")
        base_media: str | None = None
        if media_type is not None:
            if not isinstance(media_type, str) or not media_type.strip():
                raise _invalid(f"{field}.mediaType", "Must be a non-empty string.")
            base_media = media_type.split(";")[0].strip().lower()

        if content_key in {"raw", "url"}:
            raise _content_type_not_supported(
                "File parts (raw or url) are not supported by this agent.",
                {
                    "partIndex": str(index),
                    "mediaType": base_media or "application/octet-stream",
                    "supportedMediaTypes": ", ".join(_SUPPORTED_OUTPUT_MODES),
                },
            )

        if content_key == "text":
            text = part.get("text")
            if not isinstance(text, str):
                raise _invalid(f"{field}.text", "Must be a string.")
            if len(text) > _MAX_TEXT_LENGTH:
                raise _invalid(
                    f"{field}.text",
                    f"Must be at most {_MAX_TEXT_LENGTH} characters.",
                )
            if base_media is not None and base_media != "text/plain":
                raise _content_type_not_supported(
                    f"Text parts with media type '{base_media}' are not supported.",
                    {
                        "partIndex": str(index),
                        "mediaType": base_media,
                        "supportedMediaTypes": "text/plain, application/json",
                    },
                )
            clean_part: dict[str, Any] = {"text": text}
            if media_type is not None:
                clean_part["mediaType"] = media_type
            normalized_parts.append(clean_part)
            text_chunks.append(text)
            continue

        # content_key == "data"
        if base_media is not None and base_media != "application/json":
            raise _content_type_not_supported(
                f"Data parts with media type '{base_media}' are not supported.",
                {
                    "partIndex": str(index),
                    "mediaType": base_media,
                    "supportedMediaTypes": "application/json",
                },
            )
        data = part.get("data")
        if not isinstance(data, dict):
            raise _invalid(
                f"{field}.data",
                "Data parts must contain a JSON object for this agent.",
            )
        try:
            encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        except (TypeError, ValueError) as exc:
            raise _invalid(f"{field}.data", "Must be JSON-serialisable.") from exc
        if len(encoded) > _MAX_DATA_BYTES:
            raise _invalid(
                f"{field}.data",
                f"Serialised data must be at most {_MAX_DATA_BYTES} bytes.",
            )
        data_payload.update(data)
        has_data = True
        normalized_parts.append(
            {"data": data, "mediaType": media_type or "application/json"}
        )

    message["parts"] = normalized_parts
    return {
        "message": message,
        "metadata": metadata,
        "text": "\n".join(text_chunks),
        "data": data_payload,
        "has_data": has_data,
    }


def _select_skill(
    message_meta: dict[str, Any], params_meta: dict[str, Any], text: str
) -> str:
    explicit: str | None = None
    for container, source in (
        (message_meta, "message.metadata"),
        (params_meta, "metadata"),
    ):
        for key in _SKILL_KEYS:
            value = container.get(key)
            if value is None:
                continue
            if not isinstance(value, str):
                raise _invalid(f"{source}.{key}", "Must be a string.")
            if value.strip():
                explicit = value.strip()
                break
        if explicit:
            break

    if explicit:
        if explicit not in AGENT_NAMES:
            raise _invalid(
                "message.metadata.skillId",
                f"Unknown skill '{explicit}'. Supported skills: {', '.join(AGENT_NAMES)}.",
            )
        return explicit

    lowered = text.lower()
    if any(word in lowered for word in ("gap", "triage", "prioritis", "prioritiz")):
        return "gap_triage"
    if any(word in lowered for word in ("impact", "affected", "trace", "downstream")):
        return "impact_analysis"
    if any(word in lowered for word in ("obligation", "derive", "derivation", "requirement")):
        return "obligation_derivation"

    raise _invalid(
        "message.metadata.skillId",
        "Could not determine which skill to run. Set message.metadata.skillId (or "
        f"params.metadata.skillId) to one of: {', '.join(AGENT_NAMES)}.",
    )


def _merge_input_payload(
    data_payload: dict[str, Any],
    message_meta: dict[str, Any],
    params_meta: dict[str, Any],
) -> dict[str, Any]:
    input_payload = dict(data_payload)
    for container, source in (
        (message_meta, "message.metadata"),
        (params_meta, "metadata"),
    ):
        for key in ("inputPayload", "input_payload"):
            candidate = container.get(key)
            if candidate is None:
                continue
            if not isinstance(candidate, dict):
                raise _invalid(f"{source}.{key}", "Must be a JSON object.")
            input_payload.update(candidate)
    # Convenience: allow impact analysis scope ids directly in metadata.
    for container in (message_meta, params_meta):
        for key in ("document_id", "circular_id"):
            value = container.get(key)
            if key not in input_payload and isinstance(value, str) and value.strip():
                input_payload[key] = value.strip()
    return input_payload


def _load_run(session: Session, organization: Organization, raw_id: Any) -> AgentRun:
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise _invalid("id", "Must be a non-empty task id string.")
    try:
        run_id = UUID(raw_id)
    except ValueError as exc:
        raise _task_not_found(raw_id) from exc
    run = session.scalar(
        select(AgentRun).where(
            AgentRun.run_id == run_id,
            AgentRun.organization_id == organization.id,
        )
    )
    if run is None:
        raise _task_not_found(raw_id)
    return run


# ---------------------------------------------------------------------------
# A2A operations
# ---------------------------------------------------------------------------


def _send_message(
    session: Session,
    organization: Organization,
    actor: User,
    params: dict[str, Any],
) -> dict[str, Any]:
    _validate_tenant(params)

    configuration = params.get("configuration")
    if configuration is None:
        configuration = {}
    if not isinstance(configuration, dict):
        raise _invalid("configuration", "Must be an object.")
    if configuration.get("taskPushNotificationConfig") is not None:
        raise _push_not_supported()
    history_length = _parse_history_length(
        configuration.get("historyLength"), "configuration.historyLength"
    )
    return_immediately = configuration.get("returnImmediately")
    if return_immediately is not None and not isinstance(return_immediately, bool):
        raise _invalid("configuration.returnImmediately", "Must be a boolean.")
    output_modes = _parse_output_modes(configuration.get("acceptedOutputModes"))

    params_meta = params.get("metadata")
    if params_meta is None:
        params_meta = {}
    if not isinstance(params_meta, dict):
        raise _invalid("metadata", "Must be an object.")

    parsed = _parse_message(params.get("message"))
    message = parsed["message"]
    message_meta = parsed["metadata"]

    # Idempotency: the same messageId always resolves to the same task.
    existing = session.scalar(
        select(AgentRun)
        .where(
            AgentRun.organization_id == organization.id,
            AgentRun.user_id == actor.id,
            AgentRun.input_payload["_a2a"]["messageId"].astext == message["messageId"],
        )
        .order_by(AgentRun.started_at.desc())
        .limit(1)
    )
    if existing is not None:
        return task_to_dict(
            existing,
            history_length=history_length,
            output_modes=output_modes,
        )

    raw_task_id = message.get("taskId")
    raw_context_id = message.get("contextId")
    if raw_task_id:
        referenced = _load_run(session, organization, raw_task_id)
        referenced_context = _run_context_id(referenced)
        if raw_context_id and raw_context_id != referenced_context:
            raise _invalid(
                "message.contextId",
                "contextId does not match the context of the referenced task.",
            )
        referenced_state = task_state_for_run(referenced)
        if referenced_state in TERMINAL_STATES:
            raise _unsupported_operation(
                "Task is in a terminal state and cannot accept further messages.",
                {"taskId": raw_task_id, "state": referenced_state},
            )
        raise _unsupported_operation(
            "Continuing an existing task is not supported by this synchronous agent; "
            "start a new task with the same contextId instead.",
            {"taskId": raw_task_id, "state": referenced_state},
        )

    context_id = raw_context_id or str(uuid.uuid4())
    message["contextId"] = context_id
    skill = _select_skill(message_meta, params_meta, parsed["text"])
    input_payload = _merge_input_payload(parsed["data"], message_meta, params_meta)

    stored_message = dict(message)
    stored_message.pop("taskId", None)
    a2a_metadata = {
        "transport": "a2a",
        "protocolVersion": A2A_PROTOCOL_VERSION,
        "contextId": context_id,
        "messageId": message["messageId"],
        "skillId": skill,
        "message": stored_message,
    }
    agent_input = dict(input_payload)
    agent_input["_a2a"] = a2a_metadata

    try:
        run = execute_agent_run(
            session,
            organization=organization,
            actor=actor,
            agent_name=skill,
            input_payload=agent_input,
        )
    except ValueError as exc:
        raise _invalid("message", str(exc)) from exc

    return task_to_dict(
        run,
        history_length=history_length,
        output_modes=output_modes,
    )


def _get_task(
    session: Session,
    organization: Organization,
    params: dict[str, Any],
) -> dict[str, Any]:
    _validate_tenant(params)
    raw_id = params.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise _invalid("id", "Must be a non-empty task id string.")
    history_length = _parse_history_length(params.get("historyLength"), "historyLength")
    run = _load_run(session, organization, raw_id)
    return task_to_dict(run, history_length=history_length, include_artifacts=True)


def _parse_iso_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _invalid(field, "Must be an ISO 8601 timestamp string.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid(field, "Must be an ISO 8601 timestamp string.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _encode_page_token(timestamp: datetime, task_id: str) -> str:
    raw = json.dumps(
        {"ts": timestamp.astimezone(UTC).isoformat(), "id": task_id},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_page_token(token: Any) -> tuple[datetime, str] | None:
    if token is None:
        return None
    if not isinstance(token, str):
        raise _invalid("pageToken", "Must be a string.")
    if token == "":
        return None
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        obj = json.loads(decoded.decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("token payload is not an object")
        ts_raw = obj.get("ts")
        task_id = obj.get("id")
        if not isinstance(ts_raw, str) or not isinstance(task_id, str) or not task_id:
            raise ValueError("token is missing fields")
        parsed = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("token timestamp is not timezone-aware")
        return parsed.astimezone(UTC), task_id
    except (ValueError, TypeError, binascii.Error) as exc:
        raise _invalid("pageToken", "Invalid page token.") from exc


def _list_tasks(
    session: Session,
    organization: Organization,
    params: dict[str, Any],
) -> dict[str, Any]:
    _validate_tenant(params)

    context_id = params.get("contextId")
    if context_id is not None and (
        not isinstance(context_id, str) or not context_id.strip()
    ):
        raise _invalid("contextId", "Must be a non-empty string.")

    status_filter = params.get("status")
    if status_filter is not None and status_filter not in TASK_STATES:
        raise _invalid(
            "status",
            f"Must be one of: {', '.join(TASK_STATES)}.",
        )

    page_size = params.get("pageSize", 50)
    if isinstance(page_size, bool) or not isinstance(page_size, int):
        raise _invalid("pageSize", "Must be an integer between 1 and 100.")
    if page_size < 1 or page_size > 100:
        raise _invalid("pageSize", "Must be an integer between 1 and 100.")

    cursor = _decode_page_token(params.get("pageToken"))

    history_length = _parse_history_length(params.get("historyLength"), "historyLength")

    include_artifacts = params.get("includeArtifacts", False)
    if not isinstance(include_artifacts, bool):
        raise _invalid("includeArtifacts", "Must be a boolean.")

    ts_after_raw = params.get("statusTimestampAfter")
    ts_after = (
        _parse_iso_datetime(ts_after_raw, "statusTimestampAfter")
        if ts_after_raw is not None
        else None
    )

    runs = session.scalars(
        select(AgentRun).where(AgentRun.organization_id == organization.id)
    ).all()
    entries: list[tuple[datetime, str, AgentRun]] = []
    for run in runs:
        if context_id is not None and _run_context_id(run) != context_id:
            continue
        state = task_state_for_run(run)
        if status_filter is not None and state != status_filter:
            continue
        timestamp = _run_timestamp(run)
        if ts_after is not None and timestamp < ts_after:
            continue
        entries.append((timestamp, str(run.run_id), run))

    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    total_size = len(entries)
    if cursor is not None:
        cursor_ts, cursor_id = cursor
        entries = [
            item for item in entries if (item[0], item[1]) < (cursor_ts, cursor_id)
        ]

    page = entries[:page_size]
    next_page_token = (
        _encode_page_token(page[-1][0], page[-1][1]) if len(entries) > page_size else ""
    )
    tasks = [
        task_to_dict(
            item[2],
            history_length=history_length,
            include_artifacts=include_artifacts,
        )
        for item in page
    ]
    return {
        "tasks": tasks,
        "nextPageToken": next_page_token,
        "pageSize": page_size,
        "totalSize": total_size,
    }


def _cancel_task(
    session: Session,
    organization: Organization,
    actor: User,
    params: dict[str, Any],
) -> dict[str, Any]:
    _validate_tenant(params)
    raw_id = params.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise _invalid("id", "Must be a non-empty task id string.")
    metadata = params.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        raise _invalid("metadata", "Must be an object.")

    run = _load_run(session, organization, raw_id)
    state = task_state_for_run(run)
    if state in TERMINAL_STATES:
        raise A2AError(
            A2A_TASK_NOT_CANCELABLE,
            "Task cannot be canceled because it is already in a terminal state.",
            [
                _error_info(
                    "TASK_NOT_CANCELABLE",
                    {"taskId": str(run.run_id), "state": state},
                )
            ],
        )

    run.status = "canceled"
    run.completed_at = utcnow()
    record_audit(
        session,
        organization_id=organization.id,
        user_id=actor.id,
        action="agent_run.canceled",
        target_type="agent_run",
        target_id=run.run_id,
        status="canceled",
        detail={"agent_name": run.agent_name, "via": "a2a"},
    )
    session.commit()
    session.refresh(run)
    return task_to_dict(run, include_artifacts=True)


def _dispatch(
    session: Session,
    *,
    organization: Organization,
    actor: User,
    method: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    if method == "SendMessage":
        return _send_message(session, organization, actor, params)
    if method == "GetTask":
        return _get_task(session, organization, params)
    if method == "ListTasks":
        return _list_tasks(session, organization, params)
    if method == "CancelTask":
        return _cancel_task(session, organization, actor, params)
    if method in {"SendStreamingMessage", "SubscribeToTask"}:
        raise _unsupported_operation(
            "Streaming is not supported by this agent.",
            {"method": method},
        )
    if method in _PUSH_NOTIFICATION_METHODS:
        raise _push_not_supported()
    if method == "GetExtendedAgentCard":
        raise _unsupported_operation(
            "An extended agent card is not configured for this agent.",
            {"method": method},
        )
    raise A2AError(JSONRPC_METHOD_NOT_FOUND, "Method not found")


def _valid_rpc_id(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, (str, int, float))


def process_jsonrpc_request(
    session: Session,
    *,
    raw_body: bytes,
    actor_header: str | None,
    org_header: str | None,
    version: str,
) -> dict[str, Any]:
    """Process a raw A2A JSON-RPC HTTP request body and return the response object."""
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return jsonrpc_error(
            None,
            JSONRPC_PARSE_ERROR,
            "Invalid JSON payload",
            [_bad_request("$", "Request body must be valid UTF-8 JSON.")],
        )

    if not isinstance(payload, dict):
        return jsonrpc_error(
            None,
            JSONRPC_INVALID_REQUEST,
            "Invalid Request",
            [
                _bad_request(
                    "$",
                    "The request must be a JSON object (batch requests are not supported).",
                )
            ],
        )

    raw_id = payload.get("id")
    response_id = raw_id if _valid_rpc_id(raw_id) else None

    if version not in A2A_SUPPORTED_VERSIONS:
        return jsonrpc_error(
            response_id,
            A2A_VERSION_NOT_SUPPORTED,
            "Protocol version not supported",
            [
                _error_info(
                    "VERSION_NOT_SUPPORTED",
                    {
                        "requestedVersion": version,
                        "supportedVersions": ", ".join(A2A_SUPPORTED_VERSIONS),
                    },
                )
            ],
        )

    if payload.get("jsonrpc") != "2.0":
        return jsonrpc_error(
            response_id,
            JSONRPC_INVALID_REQUEST,
            "Invalid Request",
            [_bad_request("$.jsonrpc", "Must be '2.0'.")],
        )

    method = payload.get("method")
    if not isinstance(method, str) or not method.strip():
        return jsonrpc_error(
            response_id,
            JSONRPC_INVALID_REQUEST,
            "Invalid Request",
            [_bad_request("$.method", "Must be a non-empty string.")],
        )

    if "id" not in payload or not _valid_rpc_id(raw_id):
        return jsonrpc_error(
            response_id,
            JSONRPC_INVALID_REQUEST,
            "Invalid Request",
            [_bad_request("$.id", "A string or number request id is required.")],
        )

    params = payload.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return jsonrpc_error(
            response_id,
            JSONRPC_INVALID_PARAMS,
            "Invalid parameters",
            [_bad_request("params", "Must be an object.")],
        )

    try:
        organization = _resolve_organization(session, org_header)
        actor = _resolve_actor(session, actor_header)
        result = _dispatch(
            session,
            organization=organization,
            actor=actor,
            method=method,
            params=params,
        )
    except A2AError as exc:
        return jsonrpc_error(response_id, exc.code, exc.message, exc.data)
    except Exception:
        logger.exception("Unhandled error while processing A2A JSON-RPC request")
        session.rollback()
        return jsonrpc_error(response_id, JSONRPC_INTERNAL_ERROR, "Internal error")

    return {"jsonrpc": "2.0", "id": response_id, "result": result}

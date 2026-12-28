"""Public A2A well-known Agent Card and JSON-RPC v1.0 endpoint.

These routes live at the server root (not under ``/api/v1``) because the A2A
specification fixes ``/.well-known/agent-card.json`` for discovery.
"""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import DbSession
from app.core.config import get_settings
from app.services.a2a import (
    A2A_CARD_PATH,
    A2A_ENDPOINT_PATH,
    A2A_LEGACY_CARD_PATH,
    A2A_PROTOCOL_VERSION,
    JSONRPC_INVALID_REQUEST,
    build_agent_card,
    jsonrpc_error,
    process_jsonrpc_request,
)

router = APIRouter(tags=["a2a"])

_MAX_REQUEST_BYTES = 256 * 1024
_CARD_CACHE_CONTROL = "public, max-age=300"


def _agent_card_response(request: Request) -> Response:
    configured_base = get_settings().a2a_public_base_url.strip().rstrip("/")
    base_url = configured_base or str(request.base_url).rstrip("/")
    card = build_agent_card(base_url)
    body = json.dumps(card, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {
        "Cache-Control": _CARD_CACHE_CONTROL,
        "ETag": etag,
        "Access-Control-Allow-Origin": "*",
    }
    if_none_match = request.headers.get("if-none-match")
    if if_none_match:
        tags = [tag.strip() for tag in if_none_match.split(",")]
        if "*" in tags or etag in tags or f"W/{etag}" in tags:
            return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


@router.get(A2A_CARD_PATH, summary="A2A Agent Card (protocol v1.0 discovery)")
@router.get(A2A_LEGACY_CARD_PATH, include_in_schema=False)
def read_agent_card(request: Request) -> Response:
    """Return the public A2A v1.0 Agent Card with ETag/caching support."""
    return _agent_card_response(request)


@router.post(
    A2A_ENDPOINT_PATH,
    summary="A2A JSON-RPC 1.0 endpoint",
    responses={
        200: {"description": "JSON-RPC 2.0 response envelope (result or error)."},
    },
)
async def a2a_jsonrpc(request: Request, session: DbSession) -> JSONResponse:
    """Handle A2A v1.0 JSON-RPC methods (SendMessage, GetTask, ListTasks, CancelTask).

    Requires the ``A2A-Version: 1.0`` header (or ``?A2A-Version=1.0`` query
    parameter). Act as a specific user/organization with the development
    headers ``X-Actor-Id`` and ``X-Organization-Id``.
    """
    raw_body = await request.body()
    if len(raw_body) > _MAX_REQUEST_BYTES:
        error = jsonrpc_error(
            None,
            JSONRPC_INVALID_REQUEST,
            "Invalid Request",
            [
                {
                    "@type": "type.googleapis.com/google.rpc.BadRequest",
                    "fieldViolations": [
                        {
                            "field": "$",
                            "description": "Request body must not exceed 256 KiB.",
                        }
                    ],
                }
            ],
        )
        return JSONResponse(
            error,
            status_code=200,
            headers={"A2A-Version": A2A_PROTOCOL_VERSION},
        )

    version_raw = request.headers.get("a2a-version")
    if version_raw is None:
        version_raw = request.query_params.get("A2A-Version")
    # Per the A2A specification, a missing or empty A2A-Version is interpreted
    # as protocol version 0.3; only 1.0 is supported by this server.
    version = (version_raw or "").strip() or "0.3"

    payload = await run_in_threadpool(
        process_jsonrpc_request,
        session,
        raw_body=raw_body,
        actor_header=request.headers.get("x-actor-id"),
        org_header=request.headers.get("x-organization-id"),
        version=version,
    )
    return JSONResponse(
        payload,
        status_code=200,
        headers={"A2A-Version": A2A_PROTOCOL_VERSION},
    )

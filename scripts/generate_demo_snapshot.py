#!/usr/bin/env python3
"""Capture a static demo snapshot of the seeded RegulaFlow workspace.

GitHub Pages can only serve static files, so the Pages deployment of the
frontend runs in read-only demo mode. This script records the responses of
every read endpoint the UI calls while the real backend is running against
the seeded demo database, and writes them to
``frontend/regulaflow-ui/public/demo/snapshot.json``.

Usage (with the backend running on http://127.0.0.1:8000):

    python scripts/generate_demo_snapshot.py
    python scripts/generate_demo_snapshot.py --base-url http://127.0.0.1:8001/api/v1
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE_URL = "http://127.0.0.1:8000/api/v1"
DEFAULT_OUTPUT = ROOT / "frontend" / "regulaflow-ui" / "public" / "demo" / "snapshot.json"

# (snapshot key, request path). The key is the API path the frontend requests
# without its query string, e.g. ``/audit-logs?limit=500`` -> ``/audit-logs``.
SIMPLE_PATHS: list[tuple[str, str]] = [
    ("/health", "/health"),
    ("/meta", "/meta"),
    ("/dashboard", "/dashboard"),
    ("/library/circulars", "/library/circulars"),
    ("/library/documents", "/library/documents"),
    ("/library/requirements", "/library/requirements"),
    ("/library/relationships", "/library/relationships"),
    ("/obligations", "/obligations"),
    ("/controls", "/controls"),
    ("/controls/mappings", "/controls/mappings"),
    ("/assessments", "/assessments"),
    ("/gaps", "/gaps"),
    ("/remediation-tasks", "/remediation-tasks"),
    ("/evidence", "/evidence"),
    ("/approvals", "/approvals"),
    ("/agents/catalog", "/agents/catalog"),
    ("/agents/runs", "/agents/runs"),
    ("/audit-logs", "/audit-logs?limit=500"),
]


def fetch_json(base_url: str, path: str, headers: dict[str, str]) -> object:
    request = urllib.request.Request(f"{base_url}{path}", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise SystemExit(f"GET {path} failed with HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"GET {path} failed: {exc.reason}") from exc
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"GET {path} did not return JSON: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Backend API base URL")
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_OUTPUT, help="Snapshot file to write"
    )
    parser.add_argument("--actor-id", default="", help="Optional X-Actor-Id header value")
    parser.add_argument(
        "--organization-id", default="", help="Optional X-Organization-Id header value"
    )
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    headers = {"Accept": "application/json"}
    if args.actor_id:
        headers["X-Actor-Id"] = args.actor_id
    if args.organization_id:
        headers["X-Organization-Id"] = args.organization_id

    responses: dict[str, object] = {}
    for key, path in SIMPLE_PATHS:
        responses[key] = fetch_json(base_url, path, headers)
        value = responses[key]
        count = len(value) if isinstance(value, list) else "-"
        print(f"  {key} -> {count}")

    # Detail endpoints the UI loads lazily (approval history and agent runs).
    approvals = responses["/approvals"]
    if isinstance(approvals, list):
        for approval in approvals:
            approval_id = approval["id"]
            key = f"/approvals/{approval_id}/history"
            responses[key] = fetch_json(base_url, key, headers)

    runs = responses["/agents/runs"]
    if isinstance(runs, list):
        for run in runs:
            run_id = run["run_id"]
            key = f"/agents/runs/{run_id}"
            responses[key] = fetch_json(base_url, key, headers)

    generated_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    snapshot = {
        "generated_at": generated_at,
        "note": (
            "Read-only demo snapshot of the seeded RegulaFlow workspace, captured from the live "
            "REST API by scripts/generate_demo_snapshot.py. Contains synthetic demo data only."
        ),
        "responses": responses,
    }

    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(responses)} responses to {output} ({output.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

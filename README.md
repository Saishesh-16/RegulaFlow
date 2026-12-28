# RegulaFlow

RegulaFlow is a multi-tenant regulatory intelligence and banking compliance
platform. It turns regulatory publications into traceable requirements and
compliance obligations, then supports controls, assessments, gaps, remediation,
evidence and human-approved decisions.

The local full-stack application is functional: a FastAPI + PostgreSQL backend
under `/api/v1` is wired to a React + TypeScript + Tailwind frontend. The
current build is a local-development implementation and does **not** yet have
production authentication or database row-level security — see
[Security and current limitations](#security-and-current-limitations).

## Implemented features

- **Dashboard** with live obligation, control, assessment, gap, evidence and
  approval counts, compliance score and recent activity.
- **Regulatory Library**: circulars, versioned documents, extracted
  requirements and relationships between requirements.
- **Obligations**: create/edit obligations, link to requirements, and see
  control/assessment/gap coverage.
- **Controls & Mappings**: create controls, map them to obligations with weights
  and notes, reject duplicates, and remove mappings.
- **Assessments & Gaps**: record scores, raise/resolve/reopen gaps, and manage
  remediation tasks through their statuses.
- **Evidence**: record evidence links to obligations, assessments, controls and
  source documents.
- **Approvals**: request approval from another user with enforced separation of
  duties (requester cannot decide; only the assignee can decide) and a full
  decision history.
- **Automation**: deterministic, offline agents with persisted runs, steps and
  outputs: `obligation_derivation`, `gap_triage` and `impact_analysis`.
- **A2A (Agent2Agent) v1.0**: public Agent Card at
  `/.well-known/agent-card.json` and a JSON-RPC 1.0 endpoint at `/a2a/v1`
  exposing the same three skills to other agents — see [A2A protocol](#a2a-protocol).
- **Audit Log**: searchable/filterable audit trail with CSV export.
- **Settings**: workspace/users/database metadata, pending capability
  disclosure, and a developer acting-user switcher.

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.11.9 |
| Backend framework | FastAPI |
| Data validation | Pydantic v2 |
| ORM / migrations | SQLAlchemy 2.x, Alembic |
| Database driver | Psycopg 3 (`psycopg[binary]`) |
| Database | PostgreSQL (local instance; 31 tables) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4 |
| Lint | Ruff (backend), Oxlint (frontend) |

The local application does not require Redis, Celery, Ollama, pgvector or any
external AI service.

## Repository structure

```text
RegulaFlow-Project/
├── backend/           # FastAPI app, SQLAlchemy models, Alembic migrations
├── frontend/          # React + TypeScript + Vite SPA (regulaflow-ui)
├── infrastructure/    # Docker and local infrastructure definitions
├── docs/              # Architecture and design documentation
├── scripts/           # API and UI smoke-test helpers
└── README.md
```

## Quick start

Prerequisites: PostgreSQL running locally and Python 3.11.x plus Node.js
available. The examples below assume the development database
`regulaflow` owned by `regulaflow_app`.

### 1. Backend

Create `backend/.env` (git-ignored) with at least:

```dotenv
DATABASE_URL=postgresql+psycopg://regulaflow_app:changeme@127.0.0.1:5432/regulaflow
```

Then, from `backend/`:

```powershell
# One-time environment setup (if .venv does not exist yet)
python -m venv .venv
.venv\Scripts\python.exe -m pip install fastapi==0.168.5 pydantic==2.14.4 pydantic-settings==2.16.4 uvicorn==0.58.0 sqlalchemy==2.1.10 alembic==1.20.1 "psycopg[binary]==3.3.11" pytest==9.2.0 httpx==0.29.0 ruff==0.17.8

# Apply migrations
.venv\Scripts\python.exe -m alembic upgrade head

# Start the API
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On startup in development, the backend runs `Base.metadata.create_all()` and
seeds the demo workspace if the database has no organization yet. This is a
development convenience; migrations remain the source of truth for schema
changes. To seed explicitly, run:

```powershell
.venv\Scripts\python.exe -m app.seed
```

Verify the API:

```powershell
curl http://127.0.0.1:8000/api/v1/health
# Interactive docs: http://127.0.0.1:8000/docs
```

### 2. Frontend

From `frontend/regulaflow-ui/`:

```powershell
npm install
npm run dev
```

Open <http://127.0.0.1:5173>. Vite proxies `/api`, `/.well-known` and `/a2a`
to `http://127.0.0.1:8000`.

Useful checks:

```powershell
npm run build
npm run lint
```

## Live demo on GitHub Pages (read-only)

A read-only demo of the frontend is published with GitHub Pages:

**<https://mohammadsameer19.github.io/RegulaFlow/>**

GitHub Pages can only serve static files, so it cannot run the FastAPI backend,
PostgreSQL or the A2A JSON-RPC endpoint. The Pages build (`VITE_DEMO_MODE=true`)
instead reads `frontend/regulaflow-ui/public/demo/snapshot.json`, a snapshot of
every read endpoint captured from the real backend running against the seeded
workspace. Browsing, filtering, the acting-user switcher and lazy detail views
(run details, approval history) work from the snapshot. Creating, editing or
deleting records, running agents and A2A calls are rejected with a clear
read-only message, and the UI shows a “GitHub Pages demo” banner.

The deployment is defined in `.github/workflows/deploy-pages.yml`; it builds the
frontend and deploys it to Pages on every push to `main` that touches the
frontend (or when run manually from the Actions tab). Repository Pages must be
set to **Source: GitHub Actions**.

To refresh the snapshot after changing the seeded workspace or schema, start
the backend locally and run, from the repository root:

```powershell
backend\.venv\Scripts\python.exe scripts\generate_demo_snapshot.py
git add frontend/regulaflow-ui/public/demo/snapshot.json
git commit -m "Refresh GitHub Pages demo snapshot"
git push
```

To preview the Pages build locally:

```powershell
cd frontend\regulaflow-ui
$env:VITE_BASE_PATH='/RegulaFlow/'; $env:VITE_DEMO_MODE='true'
npm run build
npm run preview -- --host 127.0.0.1 --port 4173
# open http://127.0.0.1:4173/RegulaFlow/
```

For the full application (writes, automation runs, live A2A endpoint), run the
backend and frontend locally as described above or deploy the stack to a
container-friendly host.

## Demo workspace and acting users

The seeded organization is **Aurora Bank**, with three users:

| User | Role |
|---|---|
| Vikram Mehra (`v.mehra@aurobank.example`) | Operations Analyst |
| Ananya Rao | Compliance Officer |
| Sneha Iyer | Compliance Reviewer |

Use the **Acting user** selector in the header (or Settings) to switch users.
This is a development stand-in for login: the frontend sends the selected user
and organization IDs as `X-Actor-Id` and `X-Organization-Id` headers.

Seeded regulatory documents are labelled **(Demo Extract)** and use synthetic
references such as `RBI/DEMO/2026-27/01`. They are sample data, not real RBI
publications. Evidence records store file references/metadata only; binary
files are not uploaded or stored.

## Security and current limitations

Implemented:

- Organization-scoped queries on organization-owned data.
- Separation of duties and assignee-only decisions on approvals, with API
  errors for self-assignment, unauthorized decisions and non-pending requests.
- Audit log entries written for mutations and agent runs.

**Not yet implemented — do not treat this build as production-ready:**

- Login, password hashing/verification, JWT access tokens, refresh-token
  rotation and `HttpOnly` cookies. The acting-user headers are trusted in
  development and are not a security boundary.
- PostgreSQL row-level security policies and composite tenant foreign keys.
- A2A authentication: the Agent Card is public and unsigned, and A2A calls use
  the same trusted development headers (`X-Actor-Id` / `X-Organization-Id`)
  rather than OAuth/OIDC or signed agent-card credentials.
- A2A streaming, push notifications and extended agent cards. These
  capabilities are declared `false` in the Agent Card and calls return
  spec-compliant JSON-RPC errors (`UnsupportedOperationError` /
  `PushNotificationNotSupportedError`).
- Real file upload/storage for evidence binaries.
- Document parsing/OCR, chunking, embeddings, vector search, and LLM/RAG
  features. The current agents are deterministic rule-based Python code and
  call no external models.

## Backend API overview

All routes are under `/api/v1`:

- `GET /health`, `GET /meta`, `GET /dashboard`
- `/library/circulars`, `/library/documents`, `/library/requirements`,
  `/library/relationships`
- `/obligations`, `/controls`, `/controls/mappings`
- `/assessments`, `/gaps`, `/remediation-tasks`, `/evidence`
- `/approvals`, `/approvals/{id}/history`, `/approvals/{id}/decision`
- `/agents/catalog`, `/agents/runs`, `/agents/runs/{run_id}`
- `/audit-logs`

## A2A protocol

RegulaFlow implements the server side of the
[A2A (Agent2Agent) v1.0 specification](https://a2a-protocol.org/latest/specification/)
using the JSON-RPC 2.0 binding:

| Item | Location / value |
|---|---|
| Agent Card (discovery) | `GET /.well-known/agent-card.json` (also `/.well-known/agent.json` alias) |
| JSON-RPC endpoint | `POST /a2a/v1` |
| Protocol version | `1.0`; send `A2A-Version: 1.0` (missing/empty is read as `0.3` and rejected with `-32009`) |
| Methods | `SendMessage`, `GetTask`, `ListTasks`, `CancelTask` |
| Skills | `obligation_derivation`, `gap_triage`, `impact_analysis` |
| Capabilities | `streaming: false`, `pushNotifications: false`, `extendedAgentCard: false` |

The Agent Card follows the v1.0 schema (`supportedInterfaces` with
`protocolBinding: "JSONRPC"`, `protocolVersion: "1.0"`, PascalCase capability
flags, skills with `tags`, `examples`, `inputModes` and `outputModes`) and is
served with `Cache-Control: public, max-age=300`, an `ETag` and `If-None-Match`
→ `304` support. Set `A2A_PUBLIC_BASE_URL` (for example
`https://regulaflow.example`) in `backend/.env` to override the origin
embedded in the card; otherwise the request origin is used.

A2A tasks are stored as regular `AgentRun` rows, so they appear in the
Automation run history and audit log. Each `SendMessage` returns a completed
`Task` with the structured JSON result and a text summary. Selecting a skill
works in three ways:

1. `message.metadata.skillId` (or `params.metadata.skillId`) set to a skill id.
2. Natural-language text matching a skill (for example "Triage open gaps").
3. A JSON `DataPart` with `application/json` for skill inputs such as
   `document_id` / `circular_id` (impact analysis).

`messageId` is idempotent per caller: resending the same message returns the
existing task instead of running the skill again. Errors use the A2A JSON-RPC
codes (`-32001` TaskNotFound, `-32002` TaskNotCancelable, `-32003`
PushNotificationNotSupported, `-32004` UnsupportedOperation, `-32005`
ContentTypeNotSupported, `-32009` VersionNotSupported, plus standard JSON-RPC
`-32700`/`-32600`/`-32601`/`-32602`).

Example:

```powershell
curl.exe -s http://127.0.0.1:8000/.well-known/agent-card.json

curl.exe -s -X POST http://127.0.0.1:8000/a2a/v1 `
  -H "Content-Type: application/json" `
  -H "A2A-Version: 1.0" `
  -d '{\"jsonrpc\":\"2.0\",\"id\":\"1\",\"method\":\"SendMessage\",\"params\":{\"message\":{\"messageId\":\"msg-1\",\"role\":\"ROLE_USER\",\"parts\":[{\"text\":\"Triage open compliance gaps by deadline and risk.\"}]}}}'

curl.exe -s -X POST http://127.0.0.1:8000/a2a/v1 `
  -H "Content-Type: application/json" -H "A2A-Version: 1.0" `
  -d '{\"jsonrpc\":\"2.0\",\"id\":\"2\",\"method\":\"ListTasks\",\"params\":{}}'
```

**Development access mode:** A2A requests select the acting user and
organization with the same `X-Actor-Id` and `X-Organization-Id` headers as the
REST API (defaulting to the seeded analyst and Aurora Bank). This is not a
security boundary and no OAuth/OIDC or signed Agent Card is implemented yet.

## Verification scripts

Three smoke tests exercise the real stack against a disposable database:

- `scripts/smoke_test_api.py` — end-to-end REST API and separation-of-duties
  checks.
- `scripts/smoke_test_a2a.py` — Agent Card discovery/caching, `A2A-Version`
  negotiation, `SendMessage` for all three skills, idempotency, `GetTask`,
  `ListTasks` filtering/pagination, `CancelTask`, validation errors and
  development actor/org headers. Run it with
  `python scripts/smoke_test_a2a.py --base-url http://127.0.0.1:8001`.
- `scripts/ui_smoke_test.mjs` — headless-Chrome browser test covering all ten
  modules (currently 29 checks). It creates and modifies records, so run it
  against a disposable database, not the main demo database.

The legacy pytest suite under `backend/tests/` predates the current API/models
and is not yet updated; use `ruff check app` plus the smoke scripts for now.

## Planned work

- Production authentication, refresh tokens, role-based authorization and
  PostgreSQL RLS/composite tenant constraints.
- Real evidence uploads and document ingestion/extraction pipelines.
- Regulatory Q&A and other LLM-backed features with explicit
  AI-unavailable states.
- Deployment hardening and updated automated test suites.

import type {
  AgentRun,
  Approval,
  ApprovalHistoryEntry,
  Assessment,
  AuditEntry,
  Circular,
  Control,
  DashboardSummary,
  Evidence,
  Gap,
  Health,
  LibraryDocument,
  Mapping,
  Meta,
  Obligation,
  RemediationTask,
  Requirement,
  RequirementRelationship,
} from './types'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

/** True when the frontend is built as the static GitHub Pages demo. */
export const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'

interface DemoSnapshot {
  generated_at?: string
  responses: Record<string, unknown>
}

let demoSnapshot: Promise<DemoSnapshot> | null = null

function loadDemoSnapshot(): Promise<DemoSnapshot> {
  if (!demoSnapshot) {
    demoSnapshot = fetch(`${import.meta.env.BASE_URL}demo/snapshot.json`, {
      headers: { Accept: 'application/json' },
    })
      .then(async (response) => {
        if (!response.ok) {
          throw new ApiError(
            response.status,
            `Cannot load the demo snapshot (HTTP ${response.status}).`,
          )
        }
        return (await response.json()) as DemoSnapshot
      })
      .catch((reason: unknown) => {
        demoSnapshot = null
        if (reason instanceof ApiError) throw reason
        throw new ApiError(0, 'Cannot reach the demo snapshot. Check your connection and retry.')
      })
  }
  return demoSnapshot
}

async function demoRequest<T>(method: string, path: string): Promise<T> {
  if (method !== 'GET') {
    throw new ApiError(
      403,
      'This is a read-only GitHub Pages demo. Run the RegulaFlow backend locally to create or change records.',
    )
  }
  const snapshot = await loadDemoSnapshot()
  const key = path.split('?')[0]
  if (!(key in snapshot.responses)) {
    throw new ApiError(404, `The demo snapshot has no data for ${key}.`)
  }
  return structuredClone(snapshot.responses[key]) as T
}

let actorId: string | null = null
let organizationId: string | null = null

export function setApiActor(id: string | null): void {
  actorId = id
}

export function setApiOrganization(id: string | null): void {
  organizationId = id
}

function describeDetail(payload: unknown): string | null {
  if (typeof payload !== 'object' || payload === null || !('detail' in payload)) {
    return null
  }
  const detail = (payload as { detail: unknown }).detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'object' && item !== null && 'msg' in item) {
          const record = item as { msg?: unknown; loc?: unknown }
          const location = Array.isArray(record.loc) ? record.loc.join('.') : ''
          return location ? `${location}: ${String(record.msg)}` : String(record.msg)
        }
        return JSON.stringify(item)
      })
      .join('; ')
  }
  return null
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (isDemoMode) return demoRequest<T>(method, path)

  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (actorId) headers['X-Actor-Id'] = actorId
  if (organizationId) headers['X-Organization-Id'] = organizationId

  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the RegulaFlow API. Is the backend running on port 8000?')
  }

  const text = await response.text()
  let payload: unknown = null
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      payload = text
    }
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      describeDetail(payload) ?? `Request failed with status ${response.status}.`,
    )
  }
  return payload as T
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  delete: <T>(path: string) => request<T>('DELETE', path),
}

// ---------------------------------------------------------------------------
// Typed endpoint helpers
// ---------------------------------------------------------------------------

export const endpoints = {
  health: () => api.get<Health>('/health'),
  meta: () => api.get<Meta>('/meta'),
  dashboard: () => api.get<DashboardSummary>('/dashboard'),

  circulars: () => api.get<Circular[]>('/library/circulars'),
  createCircular: (body: {
    title: string
    reference_number: string
    publication_date?: string | null
    effective_date?: string | null
    summary?: string | null
    url?: string | null
  }) => api.post<Circular>('/library/circulars', body),
  documents: () => api.get<LibraryDocument[]>('/library/documents'),
  createDocument: (body: {
    circular_id: string
    title: string
    reference_code?: string | null
    publication_date?: string | null
    effective_date?: string | null
    is_public_domain?: boolean
  }) => api.post<LibraryDocument>('/library/documents', body),
  requirements: () => api.get<Requirement[]>('/library/requirements'),
  createRequirement: (body: {
    document_id: string
    reference_code: string
    clause_text: string
    section_reference?: string | null
  }) => api.post<Requirement>('/library/requirements', body),
  relationships: () => api.get<RequirementRelationship[]>('/library/relationships'),
  createRelationship: (body: {
    source_requirement_id: string
    target_requirement_id: string
    relationship_type: string
  }) => api.post<RequirementRelationship>('/library/relationships', body),

  obligations: () => api.get<Obligation[]>('/obligations'),
  createObligation: (body: {
    name: string
    description: string
    requirement_id: string
    risk_level: string
  }) => api.post<Obligation>('/obligations', body),
  updateObligation: (
    id: number,
    body: { description?: string; risk_level?: string; is_active?: boolean },
  ) => api.patch<Obligation>(`/obligations/${id}`, body),
  controls: () => api.get<Control[]>('/controls'),
  createControl: (body: { name: string }) => api.post<Control>('/controls', body),
  mappings: () => api.get<Mapping[]>('/controls/mappings'),
  createMapping: (body: {
    obligation_id: number
    control_id: number
    mapping_notes?: string | null
    weight?: number | null
  }) => api.post<Mapping>('/controls/mappings', body),
  deleteMapping: (id: number) => api.delete<{ deleted: boolean; id: number }>(`/controls/mappings/${id}`),

  assessments: () => api.get<Assessment[]>('/assessments'),
  createAssessment: (body: {
    obligation_id: number
    score: number
    reviewer_notes?: string | null
    assessment_date?: string | null
  }) => api.post<Assessment>('/assessments', body),
  gaps: () => api.get<Gap[]>('/gaps'),
  createGap: (body: {
    obligation_id: number
    description: string
    name?: string | null
    remediation_deadline?: string | null
  }) => api.post<Gap>('/gaps', body),
  updateGap: (id: number, body: { is_resolved: boolean }) =>
    api.patch<Gap>(`/gaps/${id}`, body),
  tasks: () => api.get<RemediationTask[]>('/remediation-tasks'),
  createTask: (body: {
    gap_id: number
    name: string
    assignee_id?: string | null
    status?: string
    due_date?: string | null
  }) => api.post<RemediationTask>('/remediation-tasks', body),
  updateTask: (
    id: number,
    body: { name?: string; status?: string; assignee_id?: string; due_date?: string },
  ) => api.patch<RemediationTask>(`/remediation-tasks/${id}`, body),
  evidence: () => api.get<Evidence[]>('/evidence'),
  createEvidence: (body: {
    title: string
    description?: string | null
    obligation_id?: number | null
    assessment_id?: number | null
    control_id?: number | null
    source_document_id?: string | null
    file_path?: string | null
    file_type?: string | null
  }) => api.post<Evidence>('/evidence', body),

  approvals: () => api.get<Approval[]>('/approvals'),
  createApproval: (body: { title: string; description?: string | null; assignee_id: string }) =>
    api.post<Approval>('/approvals', body),
  decideApproval: (id: number, body: { decision: 'approved' | 'rejected'; comments?: string | null }) =>
    api.post<Approval>(`/approvals/${id}/decision`, body),
  approvalHistory: (id: number) => api.get<ApprovalHistoryEntry[]>(`/approvals/${id}/history`),

  agentRuns: () => api.get<AgentRun[]>('/agents/runs'),
  agentRun: (runId: string) => api.get<AgentRun>(`/agents/runs/${runId}`),
  createAgentRun: (body: { agent_name: string; input_payload?: Record<string, unknown> }) =>
    api.post<AgentRun>('/agents/runs', body),

  auditLogs: (limit = 500) => api.get<AuditEntry[]>(`/audit-logs?limit=${limit}`),
}

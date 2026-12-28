export type ViewId =
  | 'dashboard'
  | 'library'
  | 'obligations'
  | 'controls'
  | 'assessments'
  | 'evidence'
  | 'approvals'
  | 'automation'
  | 'audit'
  | 'settings'

export type JsonObject = Record<string, any>

export type Notify = (kind: 'success' | 'error', message: string) => void

export type Navigate = (view: ViewId) => void

export interface Health {
  status: string
  service: string
  version: string
}

export interface UserSummary {
  id: string
  full_name: string
  email: string
  role: string | null
}

export interface OrganizationSummary {
  id: string
  name: string
  slug: string
}

export interface NamedItem {
  id: number
  name: string
}

export interface ProcessItem {
  id: number
  name: string
  product: string | null
}

export interface A2ACapabilities {
  protocol_version: string
  agent_card_path: string
  legacy_card_path: string
  jsonrpc_endpoint: string
  protocol_binding: string
  skills: string[]
  capabilities: {
    streaming: boolean
    push_notifications: boolean
    extended_agent_card: boolean
  }
  authentication: string
}

export interface Meta {
  organization: OrganizationSummary
  organizations: OrganizationSummary[]
  current_user: UserSummary
  users: UserSummary[]
  context: {
    departments: NamedItem[]
    products: NamedItem[]
    policies: NamedItem[]
    processes: ProcessItem[]
  }
  database: {
    server_version: string
    table_count: number
  }
  a2a: A2ACapabilities
}

export interface ActivityEntry {
  id: number
  action: string
  target_type: string | null
  target_id: string | null
  status: string | null
  detail: JsonObject | null
  actor_name: string | null
  created_at: string
}

export interface DashboardSummary {
  counts: {
    circulars: number
    documents: number
    requirements: number
    obligations: number
    controls: number
    mappings: number
    assessments: number
    open_gaps: number
    evidence: number
    pending_approvals: number
    agent_runs: number
    audit_events: number
  }
  compliance_score: number | null
  obligations_by_risk: { risk_level: string; count: number }[]
  recent_activity: ActivityEntry[]
}

// --- Regulatory library ----------------------------------------------------

export interface Circular {
  circular_id: string
  title: string
  reference_number: string
  publication_date: string | null
  effective_date: string | null
  summary: string | null
  url: string | null
  is_active: boolean
  document_count: number
  requirement_count: number
}

export interface LibraryDocument {
  document_id: string
  circular_id: string
  circular_title: string | null
  circular_reference: string | null
  title: string
  reference_code: string | null
  publication_date: string | null
  effective_date: string | null
  is_public_domain: boolean
  is_active: boolean
  requirement_count: number
  current_version: number | null
  created_at: string
}

export interface Requirement {
  requirement_id: string
  document_id: string
  document_title: string | null
  circular_reference: string | null
  reference_code: string
  section_reference: string | null
  clause_text: string
  is_current: boolean
  obligation_count: number
  created_at: string
}

export interface RequirementRelationship {
  relationship_id: string
  source_requirement_id: string
  source_reference: string
  target_requirement_id: string
  target_reference: string
  relationship_type: string
  created_at: string
}

// --- Obligations and controls ---------------------------------------------

export interface Obligation {
  id: number
  name: string
  description: string
  risk_level: string
  is_active: boolean
  requirement_id: string
  requirement_reference: string | null
  requirement_section: string | null
  requirement_clause: string | null
  document_id: string | null
  document_title: string | null
  control_count: number
  assessment_count: number
  open_gap_count: number
  created_at: string
}

export interface Control {
  id: number
  name: string
  created_at: string
  mapping_count: number
  mapped_obligations: string[]
}

export interface Mapping {
  id: number
  obligation_id: number
  obligation_name: string
  risk_level: string | null
  control_id: number
  control_name: string
  mapping_notes: string | null
  weight: number | null
}

// --- Compliance ------------------------------------------------------------

export interface Assessment {
  id: number
  name: string
  obligation_id: number
  obligation_name: string
  risk_level: string | null
  assessment_date: string
  score: number | null
  reviewer_notes: string | null
  is_active: boolean
  created_at: string
}

export interface Gap {
  id: number
  name: string
  description: string
  obligation_id: number
  obligation_name: string
  risk_level: string | null
  remediation_deadline: string | null
  is_resolved: boolean
  task_count: number
  created_at: string
}

export interface RemediationTask {
  id: number
  name: string
  gap_id: number
  gap_name: string
  gap_description: string
  obligation_name: string
  assignee_id: string | null
  assignee_name: string | null
  status: string
  due_date: string | null
  completed_at: string | null
  created_at: string
}

export interface Evidence {
  id: number
  title: string
  description: string | null
  obligation_id: number | null
  obligation_name: string | null
  assessment_id: number | null
  assessment_score: number | null
  control_id: number | null
  control_name: string | null
  source_document_id: string | null
  source_document_title: string | null
  file_path: string | null
  file_type: string | null
  uploaded_at: string
  created_at: string
}

// --- Approvals -------------------------------------------------------------

export interface Approval {
  id: number
  title: string
  description: string | null
  status: string
  requester_id: string
  requester_name: string
  requester_email: string
  assignee_id: string
  assignee_name: string
  assignee_email: string
  decision_date: string | null
  decision_comments: string | null
  created_at: string
}

export interface ApprovalHistoryEntry {
  history_id: number
  previous_status: string
  new_status: string
  comments: string | null
  changed_at: string
  actor_id: string
  actor_name: string | null
}

// --- Automation ------------------------------------------------------------

export interface AgentStep {
  step_id: number
  step_name: string
  status: string
  output_data: JsonObject | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
}

export interface AgentRun {
  run_id: string
  agent_name: string
  status: string
  user_id: string | null
  user_name: string | null
  input_payload: JsonObject | null
  output_payload: JsonObject | null
  started_at: string
  completed_at: string | null
  step_count: number
  steps?: AgentStep[]
}

// --- Audit -----------------------------------------------------------------

export interface AuditEntry {
  id: number
  action: string
  target_type: string | null
  target_id: string | null
  status: string | null
  detail: JsonObject | null
  actor_id: string | null
  actor_name: string | null
  created_at: string
}

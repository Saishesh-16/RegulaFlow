import { useState } from 'react'
import type { ReactNode } from 'react'
import { endpoints } from '../api'
import { errorMessage, useResource } from '../hooks'
import type { AgentRun, JsonObject, LibraryDocument, Notify } from '../types'
import {
  Badge,
  Button,
  Callout,
  Card,
  controlClass,
  EmptyState,
  ErrorState,
  Field,
  ICONS,
  Icon,
  JsonBlock,
  LoadingState,
  PageHeader,
  type Tone,
} from '../ui'
import { cx, formatDetail, formatDateTime, formatLabel, humanizeAction, statusTone } from '../utils'

interface AgentDef {
  name: string
  title: string
  icon: string
  tone: Tone
  description: string
  needsDocument: boolean
}

const AGENTS: AgentDef[] = [
  {
    name: 'obligation_derivation',
    title: 'Obligation derivation',
    icon: ICONS.clipboard,
    tone: 'indigo',
    description:
      'Scans current regulatory requirements and identifies those with no active obligation, proposing a name and risk level for each.',
    needsDocument: false,
  },
  {
    name: 'gap_triage',
    title: 'Gap triage',
    icon: ICONS.flag,
    tone: 'amber',
    description:
      'Reviews unresolved compliance gaps and prioritises them as critical, high or medium using remediation deadlines and obligation risk.',
    needsDocument: false,
  },
  {
    name: 'impact_analysis',
    title: 'Impact analysis',
    icon: ICONS.branch,
    tone: 'sky',
    description:
      'Traces a regulatory document through to affected obligations, control coverage and requirements that still lack an obligation.',
    needsDocument: true,
  },
]

const AGENT_BY_NAME = Object.fromEntries(AGENTS.map((agent) => [agent.name, agent])) as Record<
  string,
  AgentDef | undefined
>

const ICON_BG: Record<Tone, string> = {
  emerald: 'bg-emerald-50 text-emerald-600',
  amber: 'bg-amber-50 text-amber-600',
  rose: 'bg-rose-50 text-rose-600',
  indigo: 'bg-indigo-50 text-indigo-600',
  slate: 'bg-slate-100 text-slate-600',
  violet: 'bg-violet-50 text-violet-600',
  sky: 'bg-sky-50 text-sky-600',
}

function PriorityBadge({ priority }: { priority: string }) {
  const tone: Tone =
    priority === 'critical' ? 'rose' : priority === 'high' ? 'amber' : 'slate'
  return <Badge tone={tone}>{formatLabel(priority)}</Badge>
}

function Stat({ label, value, tone = 'slate' }: { label: string; value: ReactNode; tone?: Tone }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-inset ring-slate-200">
      <p className="text-[11px] font-medium text-slate-500">{label}</p>
      <p
        className={cx(
          'mt-0.5 text-xl font-semibold tabular-nums',
          tone === 'rose'
            ? 'text-rose-600'
            : tone === 'amber'
              ? 'text-amber-600'
              : tone === 'emerald'
                ? 'text-emerald-600'
                : 'text-slate-900',
        )}
      >
        {value}
      </p>
    </div>
  )
}

function RunOutcome({ run }: { run: AgentRun }) {
  const output: JsonObject | null = run.output_payload
  if (!output) return null
  if (run.status === 'failed' || typeof output.error === 'string') {
    return (
      <Callout tone="rose" icon={ICONS.alert}>
        {typeof output.error === 'string' ? output.error : 'The agent run failed.'}
      </Callout>
    )
  }

  if (run.agent_name === 'obligation_derivation') {
    const suggestions: JsonObject[] = Array.isArray(output.suggestions) ? output.suggestions : []
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-2">
          <Stat label="Current requirements" value={output.total_current_requirements ?? 0} />
          <Stat label="Already covered" value={output.covered_requirements ?? 0} tone="emerald" />
          <Stat
            label="Uncovered"
            value={output.uncovered_requirements ?? 0}
            tone={Number(output.uncovered_requirements ?? 0) > 0 ? 'amber' : 'emerald'}
          />
        </div>
        {suggestions.length === 0 ? (
          <p className="text-xs text-slate-500">
            Every current requirement already has an active obligation. Nothing to derive.
          </p>
        ) : (
          <div>
            <p className="text-xs font-semibold text-slate-600">Suggested obligations</p>
            <ul className="mt-2 space-y-2">
              {suggestions.map((item, index) => (
                <li
                  key={`${item.requirement_id ?? index}`}
                  className="rounded-lg border border-slate-200 px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11px] font-medium text-indigo-700">
                      {item.reference_code}
                    </span>
                    <PriorityBadge priority={String(item.risk_level ?? 'medium')} />
                    <span className="text-xs text-slate-400">{item.circular_reference}</span>
                  </div>
                  <p className="mt-1 text-sm font-medium text-slate-800">{item.suggested_name}</p>
                  <p className="mt-1 text-xs leading-5 text-slate-500">{item.clause_excerpt}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    )
  }

  if (run.agent_name === 'gap_triage') {
    const items: JsonObject[] = Array.isArray(output.items) ? output.items : []
    return (
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-2">
          <Stat label="Open gaps" value={output.open_gaps ?? 0} />
          <Stat label="Overdue" value={output.overdue ?? 0} tone={Number(output.overdue ?? 0) > 0 ? 'rose' : 'emerald'} />
          <Stat label="Due within 14 days" value={output.due_soon ?? 0} tone={Number(output.due_soon ?? 0) > 0 ? 'amber' : 'slate'} />
        </div>
        {items.length === 0 ? (
          <p className="text-xs text-slate-500">No unresolved gaps to triage.</p>
        ) : (
          <ul className="space-y-2">
            {items.map((item) => (
              <li
                key={String(item.gap_id)}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-800">{item.name}</p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {item.obligation_name} · deadline{' '}
                    {item.remediation_deadline ? formatDateTime(String(item.remediation_deadline)) : 'not set'}
                    {item.days_to_deadline !== null && item.days_to_deadline !== undefined
                      ? ` (${item.days_to_deadline} days)`
                      : ''}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <PriorityBadge priority={String(item.priority ?? 'medium')} />
                  <Badge tone="slate">{formatLabel(String(item.risk_level ?? 'unknown'))} risk</Badge>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    )
  }

  if (run.agent_name === 'impact_analysis') {
    const scope: JsonObject = output.scope ?? {}
    const affected: JsonObject[] = Array.isArray(output.affected_obligations)
      ? output.affected_obligations
      : []
    const uncovered: JsonObject[] = Array.isArray(output.requirements_without_obligation)
      ? output.requirements_without_obligation
      : []
    return (
      <div className="space-y-3">
        <p className="text-xs text-slate-500">
          Scope:{' '}
          <span className="font-medium text-slate-700">
            {scope.document_title
              ? `${scope.document_title}${scope.circular_reference ? ` (${scope.circular_reference})` : ''}`
              : 'All current requirements'}
          </span>
        </p>
        <div className="grid grid-cols-3 gap-2">
          <Stat label="Requirements in scope" value={output.requirements_in_scope ?? 0} />
          <Stat label="Affected obligations" value={affected.length} />
          <Stat
            label="Unmapped obligations"
            value={output.unmapped_obligation_count ?? 0}
            tone={Number(output.unmapped_obligation_count ?? 0) > 0 ? 'amber' : 'emerald'}
          />
        </div>
        {affected.length === 0 ? (
          <p className="text-xs text-slate-500">
            No active obligations are linked to requirements in this scope.
          </p>
        ) : (
          <ul className="space-y-2">
            {affected.map((item) => (
              <li
                key={String(item.obligation_id)}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-800">{item.obligation_name}</p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Requirement {item.requirement_reference} · {item.control_count} control
                    {item.control_count === 1 ? '' : 's'}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <PriorityBadge priority={String(item.risk_level ?? 'medium')} />
                  <Badge tone={item.covered ? 'emerald' : 'amber'}>
                    {item.covered ? 'Covered' : 'No control'}
                  </Badge>
                </div>
              </li>
            ))}
          </ul>
        )}
        {uncovered.length > 0 && (
          <div>
            <p className="text-xs font-semibold text-amber-700">
              Requirements with no obligation yet
            </p>
            <ul className="mt-1.5 space-y-1">
              {uncovered.map((item) => (
                <li key={String(item.requirement_id)} className="text-xs text-slate-600">
                  <span className="font-mono text-indigo-700">{item.reference_code}</span> ·{' '}
                  {item.document_title}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    )
  }

  return <JsonBlock data={output} />
}

function RunDetail({ runId }: { runId: string }) {
  const detail = useResource<AgentRun>(`run-${runId}`, () => endpoints.agentRun(runId))

  if (detail.loading && !detail.data) {
    return <p className="text-xs text-slate-400">Loading run details…</p>
  }
  if (detail.error && !detail.data) {
    return <p className="text-xs text-rose-600">{detail.error}</p>
  }
  const run = detail.data
  if (!run) return null
  const input = run.input_payload
  const hasInput = input !== null && Object.keys(input).length > 0

  return (
    <div className="space-y-4 border-t border-slate-100 pt-4">
      {run.agent_name === 'impact_analysis' && (
        <Callout tone="sky" icon={ICONS.info}>
          Input: document {String(input?.document_id ?? 'not specified')}
          {input?.circular_id ? ` · circular ${String(input.circular_id)}` : ''}
        </Callout>
      )}

      <RunOutcome run={run} />

      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Steps
        </p>
        <ol className="space-y-2">
          {(run.steps ?? []).map((step, index) => (
            <li key={step.step_id} className="flex items-start gap-3 rounded-lg bg-slate-50 px-3 py-2">
              <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-[10px] font-semibold text-indigo-700">
                {index + 1}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-xs font-semibold text-slate-800">
                    {humanizeAction(step.step_name)}
                  </p>
                  <Badge tone={statusTone(step.status)}>{step.status}</Badge>
                </div>
                {step.output_data && (
                  <p className="mt-1 break-words text-[11px] leading-5 text-slate-500">
                    {formatDetail(step.output_data)}
                  </p>
                )}
                {step.error_message && (
                  <p className="mt-1 text-[11px] text-rose-600">{step.error_message}</p>
                )}
              </div>
              <span className="shrink-0 text-[10px] text-slate-400">
                {formatDateTime(step.completed_at ?? step.started_at)}
              </span>
            </li>
          ))}
        </ol>
      </div>

      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Raw output payload
        </p>
        <JsonBlock data={run.output_payload ?? {}} />
      </div>
      {hasInput && (
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Input payload
          </p>
          <JsonBlock data={input} />
        </div>
      )}
    </div>
  )
}

interface AutomationData {
  runs: AgentRun[]
  documents: LibraryDocument[]
}

export function AutomationView({ notify }: { notify: Notify }) {
  const [runningAgent, setRunningAgent] = useState<string | null>(null)
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null)
  const [impactDocumentId, setImpactDocumentId] = useState('')

  const resource = useResource<AutomationData>('automation', async () => {
    const [runs, documents] = await Promise.all([endpoints.agentRuns(), endpoints.documents()])
    return { runs, documents }
  })

  const data = resource.data
  const selectedDocumentId = impactDocumentId || data?.documents[0]?.document_id || ''

  const runAgent = async (agent: AgentDef, inputPayload: JsonObject) => {
    setRunningAgent(agent.name)
    try {
      const run = await endpoints.createAgentRun({
        agent_name: agent.name,
        input_payload: inputPayload,
      })
      notify(
        'success',
        `${agent.title} completed in ${run.step_count} step${run.step_count === 1 ? '' : 's'}.`,
      )
      setExpandedRunId(run.run_id)
      resource.reload()
    } catch (reason) {
      notify('error', errorMessage(reason))
    } finally {
      setRunningAgent(null)
    }
  }

  const handleRun = (agent: AgentDef) => {
    if (agent.name === 'impact_analysis') {
      if (!selectedDocumentId) {
        notify('error', 'Add a regulatory document before running impact analysis.')
        return
      }
      void runAgent(agent, { document_id: selectedDocumentId })
      return
    }
    void runAgent(agent, {})
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Automation"
        description="Deterministic, offline agents that scan the workspace and surface what needs attention. Every run records its inputs, outputs and individual steps — no external AI service is called. The same skills are available to other agents over A2A v1.0 (Agent Card at /.well-known/agent-card.json)."
      />

      {resource.error && !data && <ErrorState message={resource.error} onRetry={resource.reload} />}
      {!data && !resource.error && <LoadingState label="Loading automation runs…" />}

      {data && (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            {AGENTS.map((agent) => {
              const running = runningAgent === agent.name
              const anyRunning = runningAgent !== null
              const documentMissing = agent.needsDocument && data.documents.length === 0
              return (
                <Card key={agent.name} className="flex flex-col p-5">
                  <div className="flex items-start gap-3">
                    <span
                      className={cx(
                        'flex h-10 w-10 shrink-0 items-center justify-center rounded-lg',
                        ICON_BG[agent.tone],
                      )}
                    >
                      <Icon d={agent.icon} className="h-5 w-5" />
                    </span>
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900">{agent.title}</h3>
                      <p className="font-mono text-[11px] text-slate-400">{agent.name}</p>
                    </div>
                  </div>
                  <p className="mt-3 flex-1 text-xs leading-5 text-slate-600">{agent.description}</p>

                  {agent.needsDocument && (
                    <div className="mt-4">
                      <Field label="Document to analyse">
                        <select
                          className={controlClass}
                          value={selectedDocumentId}
                          onChange={(event) => setImpactDocumentId(event.target.value)}
                          disabled={data.documents.length === 0}
                        >
                          {data.documents.length === 0 ? (
                            <option value="">No documents available</option>
                          ) : (
                            data.documents.map((document) => (
                              <option key={document.document_id} value={document.document_id}>
                                {document.title}
                              </option>
                            ))
                          )}
                        </select>
                      </Field>
                    </div>
                  )}

                  <div className="mt-4 flex items-center justify-between gap-2">
                    <Badge tone="slate">Rule-based · offline</Badge>
                    <Button
                      size="sm"
                      onClick={() => handleRun(agent)}
                      disabled={anyRunning || documentMissing}
                    >
                      {running ? (
                        <>
                          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                          Running…
                        </>
                      ) : (
                        <>
                          <Icon d={ICONS.play} className="h-3.5 w-3.5" />
                          Run agent
                        </>
                      )}
                    </Button>
                  </div>
                  {documentMissing && (
                    <p className="mt-2 text-[11px] text-amber-700">
                      Add a document in Regulatory Library to enable this agent.
                    </p>
                  )}
                </Card>
              )
            })}
          </div>

          <div>
            <div className="flex items-end justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">Run history</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  {data.runs.length} run{data.runs.length === 1 ? '' : 's'} recorded. Select a run
                  to inspect its steps and output payload.
                </p>
              </div>
              <Button variant="ghost" size="sm" onClick={resource.reload}>
                <Icon d={ICONS.refresh} className="h-3.5 w-3.5" />
                Refresh
              </Button>
            </div>

            {data.runs.length === 0 ? (
              <div className="mt-3">
                <EmptyState
                  icon={ICONS.bolt}
                  title="No agent runs yet"
                  message="Run an agent above to scan obligations, triage gaps or analyse regulatory impact."
                />
              </div>
            ) : (
              <div className="mt-3 space-y-3">
                {data.runs.map((run) => {
                  const agent = AGENT_BY_NAME[run.agent_name]
                  const expanded = expandedRunId === run.run_id
                  return (
                    <Card key={run.run_id} className="overflow-hidden">
                      <button
                        type="button"
                        onClick={() => setExpandedRunId(expanded ? null : run.run_id)}
                        aria-expanded={expanded}
                        className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-4 text-left transition hover:bg-slate-50/70"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span
                            className={cx(
                              'flex h-9 w-9 shrink-0 items-center justify-center rounded-lg',
                              ICON_BG[agent?.tone ?? 'slate'],
                            )}
                          >
                            <Icon d={agent?.icon ?? ICONS.bolt} className="h-4 w-4" />
                          </span>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <p className="text-sm font-semibold text-slate-900">
                                {agent?.title ?? humanizeAction(run.agent_name)}
                              </p>
                              <Badge tone={statusTone(run.status)}>{formatLabel(run.status)}</Badge>
                            </div>
                            <p className="mt-0.5 text-xs text-slate-500">
                              {run.user_name ?? 'System'} · started {formatDateTime(run.started_at)}
                              {run.completed_at ? ` · finished ${formatDateTime(run.completed_at)}` : ''}
                              {' · '}
                              {run.step_count} step{run.step_count === 1 ? '' : 's'}
                            </p>
                          </div>
                        </div>
                        <Icon
                          d={expanded ? ICONS.chevronDown : ICONS.chevronRight}
                          className="h-4 w-4 shrink-0 text-slate-400"
                        />
                      </button>
                      {expanded && (
                        <div className="px-5 pb-5">
                          <RunDetail key={run.run_id} runId={run.run_id} />
                        </div>
                      )}
                    </Card>
                  )
                })}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}

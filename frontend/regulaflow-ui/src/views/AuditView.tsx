import { useState } from 'react'
import { endpoints } from '../api'
import { useResource } from '../hooks'
import type { AuditEntry, Notify } from '../types'
import {
  Badge,
  Button,
  controlClass,
  EmptyState,
  ErrorState,
  FilterChips,
  ICONS,
  Icon,
  LoadingState,
  PageHeader,
  SummaryCard,
  Table,
  Td,
  Th,
} from '../ui'
import { cx, formatDateTime, formatDetail, formatLabel, humanizeAction, shortId } from '../utils'

type TargetFilter = string

function actionTone(action: string): 'indigo' | 'violet' | 'amber' | 'sky' | 'emerald' | 'rose' | 'slate' {
  if (action.startsWith('approval.')) return action.endsWith('rejected') ? 'rose' : 'indigo'
  if (action.startsWith('agent_run.')) return action.endsWith('failed') ? 'rose' : 'violet'
  if (action.startsWith('gap.')) return 'amber'
  if (action.startsWith('task.')) return 'sky'
  if (action.startsWith('evidence.')) return 'emerald'
  return 'slate'
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value)
  return `"${text.replace(/"/g, '""')}"`
}

export function AuditView({ notify }: { notify: Notify }) {
  const [search, setSearch] = useState('')
  const [targetFilter, setTargetFilter] = useState<TargetFilter>('all')

  const resource = useResource<AuditEntry[]>('audit', () => endpoints.auditLogs(500))
  const entries = resource.data ?? []

  const targetTypes = Array.from(
    new Set(entries.map((entry) => entry.target_type).filter((value): value is string => Boolean(value))),
  ).sort()
  const targetCounts = new Map<string, number>()
  for (const entry of entries) {
    if (entry.target_type) {
      targetCounts.set(entry.target_type, (targetCounts.get(entry.target_type) ?? 0) + 1)
    }
  }

  const query = search.trim().toLowerCase()
  const filtered = entries.filter((entry) => {
    if (targetFilter !== 'all' && entry.target_type !== targetFilter) return false
    if (!query) return true
    const haystack = [
      entry.action,
      entry.actor_name ?? '',
      entry.target_type ?? '',
      entry.target_id ?? '',
      entry.status ?? '',
      formatDetail(entry.detail),
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(query)
  })

  const latest = entries[0] ?? null
  const actors = new Set(entries.map((entry) => entry.actor_name ?? 'System')).size

  const exportCsv = () => {
    const header = ['Timestamp', 'Actor', 'Action', 'Target type', 'Target ID', 'Status', 'Detail']
    const rows = filtered.map((entry) => [
      entry.created_at,
      entry.actor_name ?? 'System',
      entry.action,
      entry.target_type ?? '',
      entry.target_id ?? '',
      entry.status ?? '',
      formatDetail(entry.detail),
    ])
    const csv = [header, ...rows].map((row) => row.map(csvCell).join(',')).join('\r\n')
    const blob = new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `regulaflow-audit-${new Date().toISOString().slice(0, 10)}.csv`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
    notify('success', `Exported ${filtered.length} audit event${filtered.length === 1 ? '' : 's'} to CSV.`)
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Audit Log"
        description="Append-only record of every significant action: who did what, to which record, when, and with what result. Entries are written by the API and can be exported for inspections."
        actions={
          <>
            <Button variant="secondary" onClick={resource.reload}>
              <Icon d={ICONS.refresh} className="h-4 w-4" />
              Refresh
            </Button>
            <Button onClick={exportCsv} disabled={filtered.length === 0}>
              <Icon d={ICONS.download} className="h-4 w-4" />
              Export CSV
            </Button>
          </>
        }
      />

      {resource.error && !resource.data && (
        <ErrorState message={resource.error} onRetry={resource.reload} />
      )}
      {!resource.data && !resource.error && <LoadingState label="Loading audit log…" />}

      {resource.data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard label="Events loaded" value={entries.length} hint="Most recent 500 events" />
            <SummaryCard
              label="Latest event"
              value={latest ? formatDateTime(latest.created_at) : '—'}
              hint={latest ? latest.action : undefined}
            />
            <SummaryCard label="Actors involved" value={actors} />
            <SummaryCard
              label="Event types"
              value={targetTypes.length}
              hint="Distinct target types"
            />
          </div>

          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <FilterChips<TargetFilter>
              value={targetFilter}
              onChange={setTargetFilter}
              options={[
                { value: 'all', label: 'All targets', count: entries.length },
                ...targetTypes.map((type) => ({
                  value: type,
                  label: formatLabel(type),
                  count: targetCounts.get(type) ?? 0,
                })),
              ]}
            />
            <div className="relative w-full lg:w-72">
              <Icon
                d={ICONS.search}
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              />
              <input
                className={cx(controlClass, 'pl-9')}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search action, actor, detail…"
                aria-label="Search audit log"
              />
            </div>
          </div>

          {entries.length === 0 ? (
            <EmptyState
              icon={ICONS.clock}
              title="No audit events yet"
              message="Actions performed in the workspace — creating obligations, deciding approvals, running agents — will appear here automatically."
            />
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={ICONS.search}
              title="No events match these filters"
              message="Try a different search term or reset the target filter."
              action={
                <Button
                  variant="secondary"
                  onClick={() => {
                    setSearch('')
                    setTargetFilter('all')
                  }}
                >
                  Clear filters
                </Button>
              }
            />
          ) : (
            <Table
              head={
                <>
                  <Th>When</Th>
                  <Th>Actor</Th>
                  <Th>Action</Th>
                  <Th>Target</Th>
                  <Th>Status</Th>
                  <Th>Detail</Th>
                </>
              }
            >
              {filtered.map((entry) => (
                <tr key={entry.id} className="hover:bg-slate-50/70">
                  <Td className="whitespace-nowrap text-xs text-slate-500">
                    {formatDateTime(entry.created_at)}
                  </Td>
                  <Td className="whitespace-nowrap text-slate-700">
                    {entry.actor_name ?? 'System'}
                  </Td>
                  <Td>
                    <Badge tone={actionTone(entry.action)}>{entry.action}</Badge>
                  </Td>
                  <Td className="whitespace-nowrap">
                    <p className="text-xs font-medium text-slate-700">
                      {entry.target_type ? formatLabel(entry.target_type) : '—'}
                    </p>
                    {entry.target_id && (
                      <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                        {shortId(entry.target_id, 14)}
                      </p>
                    )}
                  </Td>
                  <Td>
                    {entry.status ? (
                      <Badge tone="slate">{humanizeAction(entry.status)}</Badge>
                    ) : (
                      '—'
                    )}
                  </Td>
                  <Td className="max-w-md text-xs leading-5 text-slate-500">
                    {formatDetail(entry.detail)}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </>
      )}
    </div>
  )
}

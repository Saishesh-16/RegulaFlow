import type { ReactNode } from 'react'
import { endpoints, isDemoMode } from '../api'
import { useResource } from '../hooks'
import type { Health, Meta } from '../types'
import {
  Badge,
  Button,
  Callout,
  Card,
  ICONS,
  Icon,
  PageHeader,
  Table,
  Td,
  Th,
} from '../ui'

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-left font-medium text-slate-900 sm:text-right">{value}</dd>
    </div>
  )
}

export function SettingsView({
  meta,
  actorId,
  onSwitchActor,
  onReloadMeta,
}: {
  meta: Meta
  actorId: string
  onSwitchActor: (id: string) => void
  onReloadMeta: () => void
}) {
  const health = useResource<Health>('settings-health', endpoints.health)
  const actor = meta.users.find((user) => user.id === actorId) ?? meta.current_user
  const listNames = (items: { name: string }[]) =>
    items.length === 0 ? '—' : items.map((item) => item.name).join(', ')

  return (
    <div className="space-y-5">
      <PageHeader
        title="Settings"
        description={`Workspace, acting user, database and configuration details for this ${
          isDemoMode
            ? 'GitHub Pages demo (read-only snapshot of the local environment)'
            : 'local RegulaFlow environment'
        }.`}
        actions={
          <Button
            variant="secondary"
            onClick={() => {
              onReloadMeta()
              health.reload()
            }}
          >
            <Icon d={ICONS.refresh} className="h-4 w-4" />
            Refresh
          </Button>
        }
      />

      {isDemoMode && (
        <Callout tone="sky" icon={ICONS.info}>
          <span className="font-semibold">Read-only GitHub Pages demo.</span> This static site
          renders a snapshot of the seeded workspace captured from the real API. Creating or
          editing records, running agents and the A2A endpoint require the FastAPI backend and
          PostgreSQL; the README explains how to run the full stack locally. The acting-user
          switcher is still shown so the role-based UI can be previewed, but it does not change
          the snapshot.
        </Callout>
      )}

      <Callout tone="amber" icon={ICONS.lock}>
        <span className="font-semibold">Development access mode.</span> Authentication is not
        configured yet. Every request acts as the user chosen in the header (sent as{' '}
        <span className="font-mono">X-Actor-Id</span>) and is scoped to the seeded organisation
        (sent as <span className="font-mono">X-Organization-Id</span>). A2A requests use the same
        development headers, and the public Agent Card is unsigned. PostgreSQL row-level security
        is planned but not enabled — do not expose this workspace to untrusted networks.
      </Callout>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-slate-900">Workspace</h2>
          <dl className="mt-2 divide-y divide-slate-100 text-sm">
            <Row label="Organization" value={meta.organization.name} />
            <Row label="Slug" value={meta.organization.slug} />
            <Row
              label="Organization ID"
              value={<span className="font-mono text-xs">{meta.organization.id}</span>}
            />
            <Row
              label="Acting user"
              value={`${actor.full_name}${actor.role ? ` · ${actor.role}` : ''}`}
            />
            <Row label="Email" value={<span className="text-xs">{actor.email}</span>} />
            <Row
              label={isDemoMode ? 'Demo data source' : 'API base URL'}
              value={
                <span className="font-mono text-xs">
                  {isDemoMode ? 'demo/snapshot.json' : '/api/v1'}
                </span>
              }
            />
            <Row
              label="Backend service"
              value={
                isDemoMode
                  ? 'Static snapshot (GitHub Pages)'
                  : health.data
                    ? `${health.data.service} v${health.data.version}`
                    : health.error
                      ? 'Offline'
                      : 'Checking…'
              }
            />
          </dl>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-slate-900">Database & access</h2>
          <dl className="mt-2 divide-y divide-slate-100 text-sm">
            <Row label="Database engine" value={meta.database.server_version} />
            <Row label="Application tables" value={`${meta.database.table_count} tables`} />
            <Row label="Schema migrations" value="Alembic (applied at head)" />
            <Row label="Tenant scoping" value="Application-level organization filter" />
            <Row label="Row-level security" value={<Badge tone="amber">Not enabled yet</Badge>} />
            <Row label="Authentication" value={<Badge tone="amber">Dev actor switcher only</Badge>} />
            <Row
              label="Automation"
              value="Deterministic, offline Python agents (no LLM)"
            />
            <Row
              label="A2A protocol"
              value={`v${meta.a2a.protocol_version} · ${meta.a2a.protocol_binding}`}
            />
            <Row
              label="A2A endpoint"
              value={
                isDemoMode ? (
                  <span className="text-xs text-slate-500">Requires the live backend</span>
                ) : (
                  <span className="font-mono text-xs">{meta.a2a.jsonrpc_endpoint}</span>
                )
              }
            />
            <Row
              label="Agent Card"
              value={
                isDemoMode ? (
                  <span className="text-xs text-slate-500">Requires the live backend</span>
                ) : (
                  <a
                    href={meta.a2a.agent_card_path}
                    target="_blank"
                    rel="noreferrer"
                    className="font-mono text-xs text-indigo-600 hover:underline"
                  >
                    {meta.a2a.agent_card_path}
                  </a>
                )
              }
            />
          </dl>
        </Card>
      </div>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-5">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Users & roles</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Switch the acting user here or from the header. Approvals are decided only by the
              assigned approver, so switching users demonstrates separation of duties.
            </p>
          </div>
        </div>
        <div className="mt-4">
          <Table
            head={
              <>
                <Th>Name</Th>
                <Th>Email</Th>
                <Th>Role</Th>
                <Th className="text-right">Acting as</Th>
              </>
            }
          >
            {meta.users.map((user) => {
              const isCurrent = user.id === actorId
              return (
                <tr key={user.id} className={isCurrent ? 'bg-indigo-50/40' : 'hover:bg-slate-50/70'}>
                  <Td className="font-medium text-slate-900">{user.full_name}</Td>
                  <Td className="text-slate-600">{user.email}</Td>
                  <Td className="text-slate-600">{user.role ?? '—'}</Td>
                  <Td className="text-right">
                    {isCurrent ? (
                      <Badge tone="indigo">Current user</Badge>
                    ) : (
                      <Button variant="secondary" size="sm" onClick={() => onSwitchActor(user.id)}>
                        Switch
                      </Button>
                    )}
                  </Td>
                </tr>
              )
            })}
          </Table>
        </div>
      </Card>

      <Card className="p-5">
        <h2 className="text-sm font-semibold text-slate-900">Bank context</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Seeded organisational context available in this workspace.
        </p>
        <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[
            { label: 'Departments', value: listNames(meta.context.departments), icon: ICONS.building },
            { label: 'Products', value: listNames(meta.context.products), icon: ICONS.folder },
            { label: 'Policies', value: listNames(meta.context.policies), icon: ICONS.file },
            {
              label: 'Processes',
              value:
                meta.context.processes.length === 0
                  ? '—'
                  : meta.context.processes
                      .map((process) =>
                        process.product ? `${process.name} (${process.product})` : process.name,
                      )
                      .join(', '),
              icon: ICONS.branch,
            },
          ].map((item) => (
            <div key={item.label} className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
              <div className="flex items-center gap-2 text-slate-500">
                <Icon d={item.icon} className="h-4 w-4" />
                <p className="text-xs font-semibold uppercase tracking-wider">{item.label}</p>
              </div>
              <p className="mt-2 text-sm leading-6 text-slate-700">{item.value}</p>
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-5">
        <h2 className="text-sm font-semibold text-slate-900">About this demo workspace</h2>
        <ul className="mt-3 space-y-2 text-sm text-slate-600">
          {[
            'Seeded with fictional RBI extracts marked “(Demo Extract)” (references RBI/DEMO/2026-27/01–03). They are illustrative only, not real regulatory text.',
            'Evidence records are metadata and reference paths; binary files are not stored in this workspace.',
            'Approval requests enforce separation of duties: the requester cannot be the approver, and only the assignee can decide.',
            'Automation agents are deterministic rule-based Python; runs, steps, outputs and audit entries are persisted in PostgreSQL.',
            'A2A v1.0 exposes the same three skills to other agents: Agent Card at /.well-known/agent-card.json and JSON-RPC at /a2a/v1 (SendMessage, GetTask, ListTasks, CancelTask). Streaming, push notifications and extended cards are not implemented.',
          ].map((note) => (
            <li key={note} className="flex items-start gap-2">
              <Icon d={ICONS.check} className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
              <span>{note}</span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}

import { endpoints } from '../api'
import { useResource } from '../hooks'
import type { DashboardSummary, Meta, UserSummary, ViewId } from '../types'
import {
  Bar,
  Button,
  Card,
  ErrorState,
  ICONS,
  Icon,
  LoadingState,
  ScoreBar,
  StatCard,
} from '../ui'
import {
  cx,
  formatDateTime,
  formatDetail,
  humanizeAction,
  statusTone,
  truncate,
} from '../utils'

interface ModuleCard {
  id: Exclude<ViewId, 'dashboard' | 'settings'>
  title: string
  tagline: string
  icon: string
}

const MODULE_CARDS: ModuleCard[] = [
  {
    id: 'library',
    title: 'Regulatory Library',
    tagline: 'Circulars, documents, requirements and relationships',
    icon: ICONS.book,
  },
  {
    id: 'obligations',
    title: 'Obligations',
    tagline: 'Bank-specific duties derived from requirements',
    icon: ICONS.clipboard,
  },
  {
    id: 'controls',
    title: 'Controls & Mappings',
    tagline: 'Internal controls mapped to obligations',
    icon: ICONS.shield,
  },
  {
    id: 'assessments',
    title: 'Assessments & Gaps',
    tagline: 'Measure compliance, raise gaps and drive remediation',
    icon: ICONS.chart,
  },
  {
    id: 'evidence',
    title: 'Evidence',
    tagline: 'Audit-ready artefacts for assessments and obligations',
    icon: ICONS.folder,
  },
  {
    id: 'approvals',
    title: 'Approvals',
    tagline: 'Human-in-the-loop review with separation of duties',
    icon: ICONS.checkCircle,
  },
  {
    id: 'automation',
    title: 'Automation',
    tagline: 'Offline agent runs with steps and outputs',
    icon: ICONS.bolt,
  },
  {
    id: 'audit',
    title: 'Audit Log',
    tagline: 'Append-only trail of every business event',
    icon: ICONS.clock,
  },
]

const RISK_LEVELS: { level: string; tone: 'rose' | 'amber' | 'emerald' }[] = [
  { level: 'high', tone: 'rose' },
  { level: 'medium', tone: 'amber' },
  { level: 'low', tone: 'emerald' },
]

function moduleStats(id: ModuleCard['id'], data: DashboardSummary): string {
  const { counts } = data
  switch (id) {
    case 'library':
      return `${counts.circulars} circulars · ${counts.documents} documents · ${counts.requirements} requirements`
    case 'obligations':
      return `${counts.obligations} active obligations`
    case 'controls':
      return `${counts.controls} controls · ${counts.mappings} mappings`
    case 'assessments':
      return `${counts.assessments} assessments · ${counts.open_gaps} open gaps`
    case 'evidence':
      return `${counts.evidence} evidence items`
    case 'approvals':
      return `${counts.pending_approvals} pending approvals`
    case 'automation':
      return `${counts.agent_runs} agent runs`
    case 'audit':
      return `${counts.audit_events} audit events`
  }
}

export function DashboardView({
  meta,
  actor,
  navigate,
}: {
  meta: Meta
  actor: UserSummary
  navigate: (view: ViewId) => void
}) {
  const dashboard = useResource<DashboardSummary>('dashboard', endpoints.dashboard)
  const data = dashboard.data
  const user = actor

  return (
    <div className="space-y-6">
      <section className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-indigo-600 via-indigo-600 to-violet-600 p-6 text-white shadow-sm sm:p-7">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-2xl">
            <p className="text-xs font-medium uppercase tracking-wider text-indigo-200">
              {meta.organization.name} · Local workspace
            </p>
            <h2 className="mt-1.5 text-xl font-semibold sm:text-2xl">
              Welcome back, {user.full_name.split(' ')[0]}
            </h2>
            <p className="mt-2 text-sm leading-6 text-indigo-100">
              Turn RBI circulars into traceable obligations, mapped controls, evidence-backed
              assessments and approved changes — with every step recorded in the audit trail.
            </p>
            <div className="mt-4 flex flex-wrap gap-2 text-xs">
              <span className="rounded-full bg-white/15 px-3 py-1 ring-1 ring-inset ring-white/25">
                {meta.database.table_count} PostgreSQL tables
              </span>
              <span className="rounded-full bg-white/15 px-3 py-1 ring-1 ring-inset ring-white/25">
                Offline-first automation
              </span>
              <span className="rounded-full bg-white/15 px-3 py-1 ring-1 ring-inset ring-white/25">
                Segregation of duties
              </span>
            </div>
          </div>
          {data && (
            <div className="w-full max-w-xs shrink-0 rounded-xl bg-white/10 p-4 ring-1 ring-inset ring-white/20 backdrop-blur">
              <p className="text-xs font-medium text-indigo-100">Average assessment score</p>
              <p className="mt-1 text-3xl font-semibold tabular-nums">
                {data.compliance_score === null ? '—' : `${data.compliance_score}%`}
              </p>
              <div className="mt-3">
                <div className="h-2 w-full overflow-hidden rounded-full bg-white/20">
                  <div
                    className="h-full rounded-full bg-white"
                    style={{ width: `${Math.min(100, data.compliance_score ?? 0)}%` }}
                  />
                </div>
              </div>
              <p className="mt-2 text-[11px] text-indigo-100">
                Across {data.counts.assessments} active assessment
                {data.counts.assessments === 1 ? '' : 's'}
              </p>
            </div>
          )}
        </div>
      </section>

      {dashboard.error && !data && (
        <ErrorState message={dashboard.error} onRetry={dashboard.reload} />
      )}
      {!data && !dashboard.error && <LoadingState label="Loading dashboard…" />}

      {data && (
        <>
          <section>
            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard
                label="Regulatory circulars"
                value={data.counts.circulars}
                hint={`${data.counts.documents} documents · ${data.counts.requirements} requirements`}
                icon={ICONS.book}
                tone="indigo"
              />
              <StatCard
                label="Active obligations"
                value={data.counts.obligations}
                hint={`${data.counts.controls} controls · ${data.counts.mappings} mappings`}
                icon={ICONS.clipboard}
                tone="violet"
              />
              <StatCard
                label="Assessments recorded"
                value={data.counts.assessments}
                hint={`${data.counts.evidence} evidence items`}
                icon={ICONS.chart}
                tone="sky"
              />
              <StatCard
                label="Open gaps"
                value={data.counts.open_gaps}
                hint={`${data.counts.pending_approvals} pending approval${data.counts.pending_approvals === 1 ? '' : 's'}`}
                icon={ICONS.alert}
                tone={data.counts.open_gaps > 0 ? 'rose' : 'emerald'}
              />
            </div>
          </section>

          <section className="grid gap-4 lg:grid-cols-5">
            <div className="space-y-4 lg:col-span-2">
              <Card className="p-5">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-slate-900">Obligations by risk</h3>
                  <Button variant="ghost" size="sm" onClick={() => navigate('obligations')}>
                    View all
                    <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
                  </Button>
                </div>
                {(() => {
                  const total = RISK_LEVELS.reduce(
                    (sum, item) =>
                      sum +
                      (data.obligations_by_risk.find((entry) => entry.risk_level === item.level)
                        ?.count ?? 0),
                    0,
                  )
                  return (
                    <div className="mt-4 space-y-4">
                      {RISK_LEVELS.map((item) => {
                        const count =
                          data.obligations_by_risk.find((entry) => entry.risk_level === item.level)
                            ?.count ?? 0
                        const percent = total === 0 ? 0 : (count / total) * 100
                        return (
                          <div key={item.level}>
                            <div className="mb-1.5 flex items-center justify-between text-xs">
                              <span className="font-medium text-slate-700">
                                {item.level.charAt(0).toUpperCase() + item.level.slice(1)} risk
                              </span>
                              <span className="tabular-nums text-slate-500">
                                {count} · {Math.round(percent)}%
                              </span>
                            </div>
                            <Bar value={percent} tone={item.tone} />
                          </div>
                        )
                      })}
                      {total === 0 && (
                        <p className="text-xs text-slate-400">
                          No active obligations yet. Add one from the Obligations module.
                        </p>
                      )}
                    </div>
                  )
                })()}
              </Card>

              <Card className="p-5">
                <h3 className="text-sm font-semibold text-slate-900">Compliance posture</h3>
                <dl className="mt-4 space-y-3 text-sm">
                  <div className="flex items-center justify-between gap-3">
                    <dt className="text-slate-500">Average score</dt>
                    <dd>
                      <ScoreBar score={data.compliance_score} />
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <dt className="text-slate-500">Open gaps</dt>
                    <dd className="font-semibold tabular-nums text-slate-900">
                      {data.counts.open_gaps}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <dt className="text-slate-500">Pending approvals</dt>
                    <dd>
                      <Button variant="ghost" size="sm" onClick={() => navigate('approvals')}>
                        {data.counts.pending_approvals} waiting
                        <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
                      </Button>
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <dt className="text-slate-500">Agent runs</dt>
                    <dd>
                      <Button variant="ghost" size="sm" onClick={() => navigate('automation')}>
                        {data.counts.agent_runs} recorded
                        <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
                      </Button>
                    </dd>
                  </div>
                </dl>
              </Card>
            </div>

            <Card className="flex flex-col lg:col-span-3">
              <div className="flex items-center justify-between px-5 pt-5">
                <h3 className="text-sm font-semibold text-slate-900">Recent activity</h3>
                <Button variant="ghost" size="sm" onClick={() => navigate('audit')}>
                  Open audit log
                  <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5" />
                </Button>
              </div>
              {data.recent_activity.length === 0 ? (
                <p className="px-5 py-8 text-center text-xs text-slate-400">
                  No activity has been recorded yet.
                </p>
              ) : (
                <ul className="mt-3 divide-y divide-slate-100">
                  {data.recent_activity.map((entry) => (
                    <li key={entry.id} className="flex items-start gap-3 px-5 py-3">
                      <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
                        <Icon d={ICONS.bolt} className="h-3.5 w-3.5" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <p className="text-sm font-medium text-slate-800">
                            {humanizeAction(entry.action)}
                          </p>
                          {entry.status && (
                            <span
                              className={cx(
                                'rounded-full px-1.5 py-0.5 text-[10px] font-medium',
                                statusTone(entry.status) === 'emerald'
                                  ? 'bg-emerald-50 text-emerald-700'
                                  : statusTone(entry.status) === 'rose'
                                    ? 'bg-rose-50 text-rose-700'
                                    : 'bg-amber-50 text-amber-700',
                              )}
                            >
                              {entry.status}
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 truncate text-xs text-slate-500">
                          {entry.actor_name ?? 'System'}
                          {entry.detail ? ` · ${truncate(formatDetail(entry.detail), 90)}` : ''}
                        </p>
                      </div>
                      <span className="shrink-0 whitespace-nowrap text-[11px] text-slate-400">
                        {formatDateTime(entry.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </section>

          <section>
            <div className="flex items-end justify-between">
              <div>
                <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
                  Platform modules
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  Every module is live and reads from the same workspace database.
                </p>
              </div>
            </div>
            <div className="mt-3 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {MODULE_CARDS.map((moduleDef) => (
                <button
                  key={moduleDef.id}
                  type="button"
                  onClick={() => navigate(moduleDef.id)}
                  className="group flex flex-col items-start rounded-xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:border-indigo-300 hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
                >
                  <div className="flex w-full items-start justify-between">
                    <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 transition group-hover:bg-indigo-100">
                      <Icon d={moduleDef.icon} className="h-5 w-5" />
                    </span>
                    <Icon
                      d={ICONS.arrowRight}
                      className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-indigo-500"
                    />
                  </div>
                  <span className="mt-4 text-sm font-semibold text-slate-900">
                    {moduleDef.title}
                  </span>
                  <span className="mt-1 text-xs leading-5 text-slate-500">
                    {moduleDef.tagline}
                  </span>
                  <span className="mt-4 inline-flex items-center gap-1.5 rounded-full bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-inset ring-slate-200">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                    {moduleStats(moduleDef.id, data)}
                  </span>
                </button>
              ))}
            </div>
          </section>

          <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-4 text-xs text-slate-500 shadow-sm">
            <span>
              Demo workspace: regulatory extracts are labelled “(Demo Extract)” and evidence files
              are reference paths only — binary files are not stored.
            </span>
            <Button variant="secondary" size="sm" onClick={() => navigate('settings')}>
              Workspace settings
            </Button>
          </section>
        </>
      )}
    </div>
  )
}

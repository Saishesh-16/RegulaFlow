import { useCallback, useEffect, useMemo, useState } from 'react'
import { endpoints, isDemoMode, setApiActor, setApiOrganization } from './api'
import { errorMessage } from './hooks'
import type { Health, Meta, Notify, UserSummary, ViewId } from './types'
import { Button, ICONS, Icon } from './ui'
import { cx } from './utils'
import { ApprovalsView } from './views/ApprovalsView'
import { AssessmentsView } from './views/AssessmentsView'
import { AuditView } from './views/AuditView'
import { AutomationView } from './views/AutomationView'
import { ControlsView } from './views/ControlsView'
import { DashboardView } from './views/DashboardView'
import { EvidenceView } from './views/EvidenceView'
import { LibraryView } from './views/LibraryView'
import { ObligationsView } from './views/ObligationsView'
import { SettingsView } from './views/SettingsView'

const ACTOR_STORAGE_KEY = 'regulaflow.actorId'

const VIEW_IDS: ViewId[] = [
  'dashboard',
  'library',
  'obligations',
  'controls',
  'assessments',
  'evidence',
  'approvals',
  'automation',
  'audit',
  'settings',
]

interface NavItem {
  id: ViewId
  label: string
  icon: string
}

interface NavGroup {
  label: string
  items: NavItem[]
}

const NAV_GROUPS: NavGroup[] = [
  {
    label: 'Overview',
    items: [{ id: 'dashboard', label: 'Dashboard', icon: ICONS.dashboard }],
  },
  {
    label: 'Regulation',
    items: [
      { id: 'library', label: 'Regulatory Library', icon: ICONS.book },
      { id: 'obligations', label: 'Obligations', icon: ICONS.clipboard },
      { id: 'controls', label: 'Controls & Mappings', icon: ICONS.shield },
    ],
  },
  {
    label: 'Compliance',
    items: [
      { id: 'assessments', label: 'Assessments & Gaps', icon: ICONS.chart },
      { id: 'evidence', label: 'Evidence', icon: ICONS.folder },
      { id: 'approvals', label: 'Approvals', icon: ICONS.checkCircle },
    ],
  },
  {
    label: 'Operations',
    items: [
      { id: 'automation', label: 'Automation', icon: ICONS.bolt },
      { id: 'audit', label: 'Audit Log', icon: ICONS.clock },
    ],
  },
]

const ALL_NAV_ITEMS: NavItem[] = [
  ...NAV_GROUPS.flatMap((group) => group.items),
  { id: 'settings', label: 'Settings', icon: ICONS.sliders },
]

const VIEW_META: Record<ViewId, { title: string; tagline: string }> = {
  dashboard: { title: 'Dashboard', tagline: 'Workspace overview and recent activity' },
  library: { title: 'Regulatory Library', tagline: 'Circulars, documents, requirements and relationships' },
  obligations: { title: 'Obligations', tagline: 'Bank-specific duties derived from requirements' },
  controls: { title: 'Controls & Mappings', tagline: 'Internal controls mapped to obligations' },
  assessments: { title: 'Assessments & Gaps', tagline: 'Measure compliance, raise gaps and remediate' },
  evidence: { title: 'Evidence', tagline: 'Audit-ready artefacts and file references' },
  approvals: { title: 'Approvals', tagline: 'Human-in-the-loop review with separation of duties' },
  automation: { title: 'Automation', tagline: 'Offline agent runs, steps and outputs' },
  audit: { title: 'Audit Log', tagline: 'Append-only trail of business events' },
  settings: { title: 'Settings', tagline: 'Workspace, access and database details' },
}

type HealthState =
  | { state: 'loading' }
  | { state: 'ok'; data: Health }
  | { state: 'down' }

interface Toast {
  id: number
  kind: 'success' | 'error'
  message: string
}

function viewFromHash(): ViewId {
  const candidate = window.location.hash.replace(/^#\/?/, '') as ViewId
  return VIEW_IDS.includes(candidate) ? candidate : 'dashboard'
}

function HealthPill({ health }: { health: HealthState }) {
  if (isDemoMode) {
    return (
      <span className="inline-flex items-center gap-2 rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200">
        <span className="h-2 w-2 rounded-full bg-amber-500" />
        Read-only demo snapshot
      </span>
    )
  }
  if (health.state === 'loading') {
    return (
      <span className="inline-flex items-center gap-2 rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-500">
        <span className="h-2 w-2 animate-pulse rounded-full bg-slate-400" />
        Checking API…
      </span>
    )
  }
  if (health.state === 'ok') {
    return (
      <span className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">
        <span className="h-2 w-2 rounded-full bg-emerald-500" />
        API connected · v{health.data.version}
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-2 rounded-full bg-rose-50 px-3 py-1 text-xs font-medium text-rose-700 ring-1 ring-inset ring-rose-200">
      <span className="h-2 w-2 rounded-full bg-rose-500" />
      API offline
    </span>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500 text-white">
        <Icon d={ICONS.shield} className="h-5 w-5" />
      </span>
      <div>
        <p className="text-sm font-semibold tracking-wide text-white">RegulaFlow</p>
        <p className="text-[11px] text-slate-400">Regulatory compliance</p>
      </div>
    </div>
  )
}

function App() {
  const [view, setView] = useState<ViewId>(viewFromHash)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [metaError, setMetaError] = useState<string | null>(null)
  const [metaLoading, setMetaLoading] = useState(true)
  const [actorId, setActorId] = useState<string | null>(null)
  const [health, setHealth] = useState<HealthState>({ state: 'loading' })
  const [toast, setToast] = useState<Toast | null>(null)

  const loadMeta = useCallback(async () => {
    setMetaLoading(true)
    setMetaError(null)
    try {
      const result = await endpoints.meta()
      let stored: string | null = null
      try {
        stored = window.localStorage.getItem(ACTOR_STORAGE_KEY)
      } catch {
        stored = null
      }
      const storedIsValid = stored !== null && result.users.some((user) => user.id === stored)
      const nextActorId = storedIsValid && stored ? stored : result.current_user.id
      setApiOrganization(result.organization.id)
      setApiActor(nextActorId)
      setActorId(nextActorId)
      setMeta(result)
    } catch (reason) {
      setMetaError(errorMessage(reason))
    } finally {
      setMetaLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadMeta()
  }, [loadMeta])

  // Live API health indicator.
  useEffect(() => {
    let cancelled = false
    const load = () => {
      endpoints
        .health()
        .then((data) => {
          if (!cancelled) setHealth({ state: 'ok', data })
        })
        .catch(() => {
          if (!cancelled) setHealth({ state: 'down' })
        })
    }
    load()
    const timer = window.setInterval(load, 30000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [])

  // Keep the view in sync with the URL hash so refresh and back/forward work.
  useEffect(() => {
    const applyHash = () => setView(viewFromHash())
    window.addEventListener('hashchange', applyHash)
    window.addEventListener('popstate', applyHash)
    return () => {
      window.removeEventListener('hashchange', applyHash)
      window.removeEventListener('popstate', applyHash)
    }
  }, [])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(null), 4500)
    return () => window.clearTimeout(timer)
  }, [toast])

  const navigate = useCallback((next: ViewId) => {
    setView(next)
    const target = `#/${next}`
    if (window.location.hash !== target) {
      window.history.pushState(null, '', target)
    }
    window.scrollTo({ top: 0 })
  }, [])

  const notify = useCallback<Notify>((kind, message) => {
    setToast({ id: Date.now(), kind, message })
  }, [])

  const actor: UserSummary | null = useMemo(() => {
    if (!meta || !actorId) return null
    return meta.users.find((user) => user.id === actorId) ?? meta.current_user
  }, [meta, actorId])

  const switchActor = useCallback(
    (id: string) => {
      setApiActor(id)
      setActorId(id)
      try {
        window.localStorage.setItem(ACTOR_STORAGE_KEY, id)
      } catch {
        // Private browsing or storage disabled — the switch still works for this session.
      }
      const user = meta?.users.find((item) => item.id === id)
      if (user) {
        notify(
          'success',
          `Now acting as ${user.full_name}${user.role ? ` (${user.role})` : ''}.`,
        )
      }
    },
    [meta, notify],
  )

  if (!meta || !actor) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-900 p-6">
        <div className="w-full max-w-md rounded-2xl bg-white p-7 shadow-2xl">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Icon d={ICONS.shield} className="h-5 w-5" />
            </span>
            <div>
              <p className="text-base font-semibold text-slate-900">RegulaFlow</p>
              <p className="text-xs text-slate-500">Regulatory compliance workspace</p>
            </div>
          </div>
          {metaError ? (
            <div className="mt-6">
              <p className="text-sm font-medium text-rose-700">Cannot load the workspace</p>
              <p className="mt-1 text-xs leading-5 text-slate-600">{metaError}</p>
              <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-500">
                {isDemoMode ? (
                  'The static demo snapshot could not be loaded. Check your connection and retry.'
                ) : (
                  <>
                    Make sure the backend is running on{' '}
                    <span className="font-mono">127.0.0.1:8000</span> and PostgreSQL is seeded.
                    Then retry.
                  </>
                )}
              </p>
              <Button className="mt-4 w-full" onClick={() => void loadMeta()}>
                <Icon d={ICONS.refresh} className="h-4 w-4" />
                Retry connection
              </Button>
            </div>
          ) : (
            <div className="mt-6 flex items-center gap-3 text-sm text-slate-600" role="status">
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-200 border-t-indigo-600" />
              {metaLoading
                ? isDemoMode
                  ? 'Loading the demo snapshot…'
                  : 'Connecting to the RegulaFlow API…'
                : 'Preparing workspace…'}
            </div>
          )}
        </div>
      </div>
    )
  }

  const current = VIEW_META[view]
  const settingsItem = ALL_NAV_ITEMS[ALL_NAV_ITEMS.length - 1]

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col bg-slate-900 text-slate-300 lg:flex">
        <div className="px-5 py-5">
          <Brand />
        </div>

        <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-2" aria-label="Main navigation">
          {NAV_GROUPS.map((group) => (
            <div key={group.label}>
              <p className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {group.label}
              </p>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const active = view === item.id
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => navigate(item.id)}
                      aria-current={active ? 'page' : undefined}
                      className={cx(
                        'flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition',
                        active
                          ? 'bg-slate-800 font-medium text-white'
                          : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200',
                      )}
                    >
                      <Icon
                        d={item.icon}
                        className={cx('h-4 w-4 shrink-0', active ? 'text-indigo-400' : '')}
                      />
                      {item.label}
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="space-y-1 border-t border-slate-800 px-3 py-3">
          <button
            type="button"
            onClick={() => navigate(settingsItem.id)}
            aria-current={view === 'settings' ? 'page' : undefined}
            className={cx(
              'flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition',
              view === 'settings'
                ? 'bg-slate-800 font-medium text-white'
                : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200',
            )}
          >
            <Icon
              d={settingsItem.icon}
              className={cx('h-4 w-4 shrink-0', view === 'settings' ? 'text-indigo-400' : '')}
            />
            {settingsItem.label}
          </button>
          <div className="px-3 pt-2 text-[11px] leading-5 text-slate-500">
            <p className="font-medium text-slate-400">{meta.organization.name}</p>
            <p>{isDemoMode ? 'GitHub Pages demo · read-only snapshot' : 'Local dev workspace · PostgreSQL'}</p>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-white lg:hidden">
              <Icon d={ICONS.shield} className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <h1 className="truncate text-base font-semibold text-slate-900">{current.title}</h1>
              <p className="hidden truncate text-xs text-slate-500 sm:block">{current.tagline}</p>
            </div>
            <select
              aria-label="Go to view"
              className="ml-1 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs font-medium text-slate-700 lg:hidden"
              value={view}
              onChange={(event) => navigate(event.target.value as ViewId)}
            >
              {ALL_NAV_ITEMS.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <HealthPill health={health} />
            <label className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 py-1 pl-2.5 pr-1">
              <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Acting as
              </span>
              <select
                aria-label="Acting user"
                className="max-w-[13rem] rounded-md border border-transparent bg-white px-2 py-1 text-xs font-medium text-slate-800 shadow-sm focus:border-indigo-500 focus:outline-none"
                value={actor.id}
                onChange={(event) => switchActor(event.target.value)}
              >
                {meta.users.map((user) => (
                  <option key={user.id} value={user.id}>
                    {user.full_name}
                    {user.role ? ` — ${user.role}` : ''}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </header>

        {isDemoMode && (
          <div
            role="note"
            className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs leading-5 text-amber-900 sm:px-6"
          >
            <span className="font-semibold">GitHub Pages demo.</span> You are browsing a read-only
            snapshot of the seeded workspace. Creating or editing records, running agents and the
            live A2A endpoint require the FastAPI backend and PostgreSQL; run RegulaFlow locally
            for the full application.
          </div>
        )}

        <main className="flex-1 p-4 sm:p-6">
          <div className="mx-auto w-full max-w-7xl" key={`${actor.id}:${view}`}>
            {view === 'dashboard' && (
              <DashboardView meta={meta} actor={actor} navigate={navigate} />
            )}
            {view === 'library' && <LibraryView notify={notify} />}
            {view === 'obligations' && <ObligationsView notify={notify} />}
            {view === 'controls' && <ControlsView notify={notify} />}
            {view === 'assessments' && <AssessmentsView notify={notify} users={meta.users} />}
            {view === 'evidence' && <EvidenceView notify={notify} />}
            {view === 'approvals' && (
              <ApprovalsView notify={notify} actor={actor} users={meta.users} />
            )}
            {view === 'automation' && <AutomationView notify={notify} />}
            {view === 'audit' && <AuditView notify={notify} />}
            {view === 'settings' && (
              <SettingsView
                meta={meta}
                actorId={actor.id}
                onSwitchActor={switchActor}
                onReloadMeta={() => void loadMeta()}
              />
            )}
          </div>
        </main>
      </div>

      {toast && (
        <div
          key={toast.id}
          className="fixed bottom-4 right-4 z-[60] w-[min(24rem,calc(100vw-2rem))]"
          role="status"
          aria-live="polite"
        >
          <div
            className={cx(
              'flex items-start gap-2.5 rounded-xl px-4 py-3 text-sm text-white shadow-lg ring-1',
              toast.kind === 'success'
                ? 'bg-emerald-600 ring-emerald-700'
                : 'bg-rose-600 ring-rose-700',
            )}
          >
            <Icon
              d={toast.kind === 'success' ? ICONS.checkCircle : ICONS.alert}
              className="mt-0.5 h-4 w-4 shrink-0"
            />
            <span className="flex-1">{toast.message}</span>
            <button
              type="button"
              onClick={() => setToast(null)}
              aria-label="Dismiss notification"
              className="rounded p-0.5 transition hover:bg-white/15"
            >
              <Icon d={ICONS.x} className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

export default App

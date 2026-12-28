import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { optional, useResource, useSubmit } from '../hooks'
import type {
  Approval,
  ApprovalHistoryEntry,
  Notify,
  UserSummary,
} from '../types'
import {
  Badge,
  Button,
  Callout,
  Card,
  controlClass,
  EmptyState,
  ErrorState,
  Field,
  FilterChips,
  FormError,
  ICONS,
  Icon,
  LoadingState,
  Modal,
  PageHeader,
  SummaryCard,
} from '../ui'
import { cx, formatDateTime, humanizeAction, statusTone } from '../utils'

type StatusFilter = 'all' | 'pending' | 'approved' | 'rejected'
type Decision = 'approved' | 'rejected'

function initials(name: string): string {
  return name
    .split(' ')
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')
}

function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{humanizeAction(status)}</Badge>
}

function ApprovalFormModal({
  users,
  actorId,
  onClose,
  onSaved,
}: {
  users: UserSummary[]
  actorId: string
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const approvers = users.filter((user) => user.id !== actorId)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [assigneeId, setAssigneeId] = useState(approvers[0]?.id ?? '')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createApproval({
        title: title.trim(),
        description: optional(description),
        assignee_id: assigneeId,
      })
      onSaved(`Approval request sent to ${created.assignee_name}.`)
    })
  }

  return (
    <Modal
      open
      title="New approval request"
      description="Route a change, mapping or assessment for independent review. The approver must be someone other than you."
      onClose={onClose}
    >
      {approvers.length === 0 ? (
        <Callout tone="amber" icon={ICONS.alert}>
          No other active users are available to approve this request. Separation of duties
          requires a different user as approver.
        </Callout>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Title" required>
            <input
              className={controlClass}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="e.g. Approve control mapping changes for Q3"
              required
              minLength={3}
              maxLength={500}
              autoFocus
            />
          </Field>
          <Field label="Description">
            <textarea
              className={controlClass}
              rows={3}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="What is being approved and why? Include references to obligations or controls."
            />
          </Field>
          <Field label="Approver" required hint="Only this person can approve or reject the request.">
            <select
              className={controlClass}
              value={assigneeId}
              onChange={(event) => setAssigneeId(event.target.value)}
              required
            >
              {approvers.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.full_name}
                  {user.role ? ` — ${user.role}` : ''}
                </option>
              ))}
            </select>
          </Field>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Submitting…' : 'Submit for approval'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function DecisionModal({
  approval,
  decision,
  onClose,
  onSaved,
}: {
  approval: Approval
  decision: Decision
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [comments, setComments] = useState('')
  const submitter = useSubmit()
  const approving = decision === 'approved'

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const updated = await endpoints.decideApproval(approval.id, {
        decision,
        comments: optional(comments),
      })
      onSaved(`Approval request ${updated.status}.`)
    })
  }

  return (
    <Modal
      open
      title={approving ? 'Approve request' : 'Reject request'}
      description={approval.title}
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Callout
          tone={approving ? 'emerald' : 'rose'}
          icon={approving ? ICONS.checkCircle : ICONS.alert}
        >
          {approving
            ? 'Approving confirms the change is acceptable. The decision is recorded against your name in the approval history and audit log.'
            : 'Rejecting records the request as not approved. The requester will see your comments in the approval history.'}
        </Callout>
        <Field label="Comments" hint="Optional, but recommended for rejections.">
          <textarea
            className={controlClass}
            rows={3}
            value={comments}
            onChange={(event) => setComments(event.target.value)}
            placeholder={
              approving ? 'Any conditions or notes for the record…' : 'Reason for rejection…'
            }
            autoFocus
          />
        </Field>
        {submitter.error && <FormError message={submitter.error} />}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant={approving ? 'success' : 'danger'}
            disabled={submitter.busy}
          >
            {submitter.busy
              ? 'Recording…'
              : approving
                ? 'Approve request'
                : 'Reject request'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

function ApprovalHistory({ approvalId }: { approvalId: number }) {
  const history = useResource<ApprovalHistoryEntry[]>(
    `approval-history-${approvalId}`,
    () => endpoints.approvalHistory(approvalId),
  )

  if (history.loading && !history.data) {
    return <p className="mt-3 text-xs text-slate-400">Loading history…</p>
  }
  if (history.error) {
    return <p className="mt-3 text-xs text-rose-600">{history.error}</p>
  }
  const entries = history.data ?? []
  return (
    <ol className="mt-3 space-y-3 border-t border-slate-100 pt-3">
      {entries.map((entry) => (
        <li key={entry.history_id} className="flex items-start gap-3">
          <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-indigo-400" />
          <div className="min-w-0 flex-1 text-xs">
            <p className="flex flex-wrap items-center gap-1.5 text-slate-600">
              <span className="font-medium text-slate-800">{entry.actor_name ?? 'Unknown user'}</span>
              <span className="text-slate-400">changed status</span>
              <Badge tone="slate">{humanizeAction(entry.previous_status)}</Badge>
              <Icon d={ICONS.arrowRight} className="h-3 w-3 text-slate-400" />
              <StatusBadge status={entry.new_status} />
            </p>
            {entry.comments && (
              <p className="mt-1 rounded-lg bg-slate-50 px-2.5 py-1.5 text-slate-600">
                “{entry.comments}”
              </p>
            )}
            <p className="mt-1 text-[11px] text-slate-400">{formatDateTime(entry.changed_at)}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

export function ApprovalsView({
  notify,
  actor,
  users,
}: {
  notify: Notify
  actor: UserSummary
  users: UserSummary[]
}) {
  const [filter, setFilter] = useState<StatusFilter>('all')
  const [createOpen, setCreateOpen] = useState(false)
  const [decisionState, setDecisionState] = useState<{
    approval: Approval
    decision: Decision
  } | null>(null)
  const [expandedId, setExpandedId] = useState<number | null>(null)

  const resource = useResource<Approval[]>('approvals', endpoints.approvals)
  const approvals = resource.data ?? []

  const counts = {
    all: approvals.length,
    pending: approvals.filter((item) => item.status === 'pending').length,
    approved: approvals.filter((item) => item.status === 'approved').length,
    rejected: approvals.filter((item) => item.status === 'rejected').length,
  }
  const filtered = filter === 'all' ? approvals : approvals.filter((item) => item.status === filter)
  const awaitingMe = approvals.filter(
    (item) => item.status === 'pending' && item.assignee_id === actor.id,
  ).length
  const myRequests = approvals.filter((item) => item.requester_id === actor.id).length

  const handleCreated = (message: string) => {
    notify('success', message)
    setCreateOpen(false)
    resource.reload()
  }

  const handleDecided = (message: string, approvalId: number) => {
    notify('success', message)
    setDecisionState(null)
    setExpandedId(approvalId)
    resource.reload()
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Approvals"
        description="Route changes through independent human review. Separation of duties is enforced by the API: requesters cannot decide their own requests, and only the assigned approver can decide."
        actions={
          <Button onClick={() => setCreateOpen(true)}>
            <Icon d={ICONS.plus} className="h-4 w-4" />
            New request
          </Button>
        }
      />

      <Callout tone="sky" icon={ICONS.lock}>
        Acting as <span className="font-semibold">{actor.full_name}</span>
        {actor.role ? ` (${actor.role})` : ''}. Use the <span className="font-semibold">Acting as</span>{' '}
        switcher in the header to change user — for example, submit as an analyst and decide as the
        assigned approver.
      </Callout>

      {resource.error && !resource.data && (
        <ErrorState message={resource.error} onRetry={resource.reload} />
      )}
      {!resource.data && !resource.error && <LoadingState label="Loading approvals…" />}

      {resource.data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard label="Pending decisions" value={counts.pending} />
            <SummaryCard
              label="Awaiting your decision"
              value={awaitingMe}
              hint={`As ${actor.full_name}`}
            />
            <SummaryCard label="Requests you raised" value={myRequests} />
            <SummaryCard
              label="Decided"
              value={counts.approved + counts.rejected}
              hint={`${counts.approved} approved · ${counts.rejected} rejected`}
            />
          </div>

          <FilterChips<StatusFilter>
            value={filter}
            onChange={setFilter}
            options={[
              { value: 'all', label: 'All', count: counts.all },
              { value: 'pending', label: 'Pending', count: counts.pending },
              { value: 'approved', label: 'Approved', count: counts.approved },
              { value: 'rejected', label: 'Rejected', count: counts.rejected },
            ]}
          />

          {approvals.length === 0 ? (
            <EmptyState
              icon={ICONS.checkCircle}
              title="No approval requests yet"
              message="Raise a request to route a change to an independent approver."
              action={
                <Button onClick={() => setCreateOpen(true)}>
                  <Icon d={ICONS.plus} className="h-4 w-4" />
                  New request
                </Button>
              }
            />
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={ICONS.search}
              title={`No ${filter} requests`}
              message="Try another filter to see the rest of the approval queue."
              action={
                <Button variant="secondary" onClick={() => setFilter('all')}>
                  Show all requests
                </Button>
              }
            />
          ) : (
            <div className="space-y-4">
              {filtered.map((approval) => {
                const isAssignee = approval.assignee_id === actor.id
                const isRequester = approval.requester_id === actor.id
                const pending = approval.status === 'pending'
                const expanded = expandedId === approval.id
                return (
                  <Card key={approval.id} className="p-5">
                    <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-semibold text-slate-900">{approval.title}</h3>
                          <StatusBadge status={approval.status} />
                          {isRequester && <Badge tone="indigo">You requested</Badge>}
                          {isAssignee && <Badge tone="violet">You approve</Badge>}
                        </div>
                        {approval.description && (
                          <p className="mt-2 text-sm leading-6 text-slate-600">
                            {approval.description}
                          </p>
                        )}

                        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-slate-500">
                          <span className="inline-flex items-center gap-1.5">
                            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-50 text-[10px] font-semibold text-indigo-700">
                              {initials(approval.requester_name)}
                            </span>
                            <span>
                              <span className="font-medium text-slate-700">
                                {approval.requester_name}
                              </span>{' '}
                              requested
                            </span>
                          </span>
                          <Icon d={ICONS.arrowRight} className="h-3.5 w-3.5 text-slate-400" />
                          <span className="inline-flex items-center gap-1.5">
                            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-violet-50 text-[10px] font-semibold text-violet-700">
                              {initials(approval.assignee_name)}
                            </span>
                            <span>
                              <span className="font-medium text-slate-700">
                                {approval.assignee_name}
                              </span>{' '}
                              to decide
                            </span>
                          </span>
                          <span className="text-slate-300">·</span>
                          <span>Raised {formatDateTime(approval.created_at)}</span>
                        </div>

                        {!pending && approval.decision_date && (
                          <div
                            className={cx(
                              'mt-3 rounded-lg px-3 py-2 text-xs',
                              approval.status === 'approved'
                                ? 'bg-emerald-50 text-emerald-800'
                                : 'bg-rose-50 text-rose-800',
                            )}
                          >
                            <span className="font-semibold">
                              {approval.status === 'approved' ? 'Approved' : 'Rejected'}
                            </span>{' '}
                            by {approval.assignee_name} on {formatDateTime(approval.decision_date)}
                            {approval.decision_comments ? ` — “${approval.decision_comments}”` : ''}
                          </div>
                        )}

                        {expanded && (
                          <ApprovalHistory
                            key={`${approval.id}-${approval.status}`}
                            approvalId={approval.id}
                          />
                        )}
                      </div>

                      <div className="flex shrink-0 flex-col items-stretch gap-2 lg:w-52">
                        {pending && isAssignee && (
                          <>
                            <Button
                              variant="success"
                              size="sm"
                              onClick={() => setDecisionState({ approval, decision: 'approved' })}
                            >
                              <Icon d={ICONS.check} className="h-3.5 w-3.5" />
                              Approve
                            </Button>
                            <Button
                              variant="danger"
                              size="sm"
                              onClick={() => setDecisionState({ approval, decision: 'rejected' })}
                            >
                              <Icon d={ICONS.x} className="h-3.5 w-3.5" />
                              Reject
                            </Button>
                          </>
                        )}
                        {pending && isRequester && (
                          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800 ring-1 ring-inset ring-amber-200">
                            Waiting on {approval.assignee_name}. Switch the acting user to{' '}
                            {approval.assignee_name} to decide.
                          </p>
                        )}
                        {pending && !isAssignee && !isRequester && (
                          <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-600 ring-1 ring-inset ring-slate-200">
                            Only {approval.assignee_name} can decide this request.
                          </p>
                        )}
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setExpandedId(expanded ? null : approval.id)}
                          aria-expanded={expanded}
                        >
                          <Icon
                            d={expanded ? ICONS.chevronDown : ICONS.chevronRight}
                            className="h-3.5 w-3.5"
                          />
                          {expanded ? 'Hide history' : 'View history'}
                        </Button>
                      </div>
                    </div>
                  </Card>
                )
              })}
            </div>
          )}
        </>
      )}

      {createOpen && (
        <ApprovalFormModal
          users={users}
          actorId={actor.id}
          onClose={() => setCreateOpen(false)}
          onSaved={handleCreated}
        />
      )}
      {decisionState && (
        <DecisionModal
          approval={decisionState.approval}
          decision={decisionState.decision}
          onClose={() => setDecisionState(null)}
          onSaved={(message) => handleDecided(message, decisionState.approval.id)}
        />
      )}
    </div>
  )
}

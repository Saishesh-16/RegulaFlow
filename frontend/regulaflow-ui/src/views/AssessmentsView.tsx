import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { errorMessage, optional, useResource, useSubmit } from '../hooks'
import type {
  Assessment,
  Gap,
  Notify,
  Obligation,
  RemediationTask,
  UserSummary,
} from '../types'
import {
  Badge,
  Button,
  Card,
  controlClass,
  EmptyState,
  ErrorState,
  Field,
  FormError,
  ICONS,
  Icon,
  LoadingState,
  Modal,
  PageHeader,
  ScoreBar,
  SummaryCard,
  Table,
  Tabs,
  Td,
  Th,
} from '../ui'
import { dateInputToIso, formatDate, isPast, todayInput, truncate } from '../utils'
import { RiskBadge } from './ObligationsView'

interface ComplianceData {
  assessments: Assessment[]
  gaps: Gap[]
  tasks: RemediationTask[]
  obligations: Obligation[]
}

type TabId = 'assessments' | 'gaps' | 'tasks'
type ModalState = { kind: 'assessment' } | { kind: 'gap' } | { kind: 'task' } | null

const TASK_STATUSES = [
  { value: 'pending', label: 'Pending' },
  { value: 'in_progress', label: 'In progress' },
  { value: 'done', label: 'Done' },
]

function AssessmentFormModal({
  obligations,
  onClose,
  onSaved,
}: {
  obligations: Obligation[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [obligationId, setObligationId] = useState(String(obligations[0]?.id ?? ''))
  const [score, setScore] = useState('80')
  const [assessedOn, setAssessedOn] = useState(todayInput())
  const [notes, setNotes] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const numericScore = Number(score)
      if (!Number.isFinite(numericScore) || numericScore < 0 || numericScore > 100) {
        throw new Error('Score must be a number between 0 and 100.')
      }
      const created = await endpoints.createAssessment({
        obligation_id: Number(obligationId),
        score: Math.round(numericScore),
        assessment_date: dateInputToIso(assessedOn),
        reviewer_notes: optional(notes),
      })
      onSaved(`Assessment recorded with a score of ${created.score}%.`)
    })
  }

  return (
    <Modal
      open
      title="Record assessment"
      description="Score how well the bank currently meets an obligation and capture reviewer notes."
      onClose={onClose}
    >
      {obligations.length === 0 ? (
        <p className="text-sm text-slate-500">
          Create an obligation first — assessments are always recorded against an obligation.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Obligation" required>
            <select
              className={controlClass}
              value={obligationId}
              onChange={(event) => setObligationId(event.target.value)}
              required
            >
              {obligations.map((obligation) => (
                <option key={obligation.id} value={obligation.id}>
                  {obligation.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Compliance score (%)" required hint="0 = not met, 100 = fully met">
              <input
                type="number"
                className={controlClass}
                min={0}
                max={100}
                step={1}
                value={score}
                onChange={(event) => setScore(event.target.value)}
                required
              />
            </Field>
            <Field label="Assessment date" hint="The date the review was performed.">
              <input
                type="date"
                className={controlClass}
                value={assessedOn}
                onChange={(event) => setAssessedOn(event.target.value)}
              />
            </Field>
          </div>
          <Field label="Reviewer notes">
            <textarea
              className={controlClass}
              rows={3}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="Sampling results, exceptions observed, areas of strength…"
            />
          </Field>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Saving…' : 'Record assessment'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function GapFormModal({
  obligations,
  onClose,
  onSaved,
}: {
  obligations: Obligation[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [obligationId, setObligationId] = useState(String(obligations[0]?.id ?? ''))
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [deadline, setDeadline] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createGap({
        obligation_id: Number(obligationId),
        name: optional(name),
        description: description.trim(),
        remediation_deadline: dateInputToIso(deadline),
      })
      onSaved(`Gap “${truncate(created.name, 48)}” raised.`)
    })
  }

  return (
    <Modal
      open
      title="Raise compliance gap"
      description="Record where the bank falls short of an obligation so it can be remediated and tracked."
      onClose={onClose}
    >
      {obligations.length === 0 ? (
        <p className="text-sm text-slate-500">
          Create an obligation first — gaps are always raised against an obligation.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Obligation" required>
            <select
              className={controlClass}
              value={obligationId}
              onChange={(event) => setObligationId(event.target.value)}
              required
            >
              {obligations.map((obligation) => (
                <option key={obligation.id} value={obligation.id}>
                  {obligation.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Gap title" hint="Short label; defaults to the description.">
              <input
                className={controlClass}
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Exit plans missing for 2 vendors"
                maxLength={255}
              />
            </Field>
            <Field label="Remediation deadline">
              <input
                type="date"
                className={controlClass}
                value={deadline}
                onChange={(event) => setDeadline(event.target.value)}
              />
            </Field>
          </div>
          <Field label="Description" required>
            <textarea
              className={controlClass}
              rows={3}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="What was found, where, and why it matters."
              required
              minLength={3}
            />
          </Field>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Saving…' : 'Raise gap'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function TaskFormModal({
  gaps,
  users,
  onClose,
  onSaved,
}: {
  gaps: Gap[]
  users: UserSummary[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const ordered = [...gaps].sort((a, b) => Number(a.is_resolved) - Number(b.is_resolved))
  const [gapId, setGapId] = useState(String(ordered[0]?.id ?? ''))
  const [name, setName] = useState('')
  const [assigneeId, setAssigneeId] = useState('')
  const [status, setStatus] = useState('pending')
  const [dueDate, setDueDate] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createTask({
        gap_id: Number(gapId),
        name: name.trim(),
        assignee_id: optional(assigneeId),
        status,
        due_date: dateInputToIso(dueDate),
      })
      onSaved(`Remediation task “${truncate(created.name, 48)}” created.`)
    })
  }

  return (
    <Modal
      open
      title="New remediation task"
      description="Give the gap a concrete action, an owner and a due date."
      onClose={onClose}
    >
      {gaps.length === 0 ? (
        <p className="text-sm text-slate-500">
          Raise a compliance gap first — tasks belong to a gap.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Compliance gap" required>
            <select
              className={controlClass}
              value={gapId}
              onChange={(event) => setGapId(event.target.value)}
              required
            >
              {ordered.map((gap) => (
                <option key={gap.id} value={gap.id}>
                  {gap.name}
                  {gap.is_resolved ? ' (resolved)' : ''}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Task name" required>
            <input
              className={controlClass}
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Obtain exit plans from two vendors"
              required
              minLength={3}
              maxLength={255}
              autoFocus
            />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Assignee">
              <select
                className={controlClass}
                value={assigneeId}
                onChange={(event) => setAssigneeId(event.target.value)}
              >
                <option value="">Unassigned</option>
                {users.map((user) => (
                  <option key={user.id} value={user.id}>
                    {user.full_name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Status">
              <select
                className={controlClass}
                value={status}
                onChange={(event) => setStatus(event.target.value)}
              >
                {TASK_STATUSES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Due date">
              <input
                type="date"
                className={controlClass}
                value={dueDate}
                onChange={(event) => setDueDate(event.target.value)}
              />
            </Field>
          </div>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Saving…' : 'Create task'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

export function AssessmentsView({
  notify,
  users,
}: {
  notify: Notify
  users: UserSummary[]
}) {
  const [tab, setTab] = useState<TabId>('assessments')
  const [modal, setModal] = useState<ModalState>(null)
  const [updatingGapId, setUpdatingGapId] = useState<number | null>(null)
  const [updatingTaskId, setUpdatingTaskId] = useState<number | null>(null)

  const resource = useResource<ComplianceData>('compliance', async () => {
    const [assessments, gaps, tasks, obligations] = await Promise.all([
      endpoints.assessments(),
      endpoints.gaps(),
      endpoints.tasks(),
      endpoints.obligations(),
    ])
    return { assessments, gaps, tasks, obligations }
  })

  const data = resource.data

  const handleSaved = (message: string) => {
    notify('success', message)
    setModal(null)
    resource.reload()
  }

  const toggleGap = async (gap: Gap) => {
    setUpdatingGapId(gap.id)
    try {
      await endpoints.updateGap(gap.id, { is_resolved: !gap.is_resolved })
      notify(
        'success',
        gap.is_resolved
          ? `Gap “${truncate(gap.name, 48)}” reopened.`
          : `Gap “${truncate(gap.name, 48)}” resolved.`,
      )
      resource.reload()
    } catch (reason) {
      notify('error', errorMessage(reason))
    } finally {
      setUpdatingGapId(null)
    }
  }

  const changeTaskStatus = async (task: RemediationTask, status: string) => {
    if (status === task.status) return
    setUpdatingTaskId(task.id)
    try {
      await endpoints.updateTask(task.id, { status })
      notify('success', `Task “${truncate(task.name, 48)}” moved to ${status.replace('_', ' ')}.`)
      resource.reload()
    } catch (reason) {
      notify('error', errorMessage(reason))
    } finally {
      setUpdatingTaskId(null)
    }
  }

  const scores = (data?.assessments ?? [])
    .map((assessment) => assessment.score)
    .filter((score): score is number => score !== null)
  const averageScore =
    scores.length > 0 ? Math.round((scores.reduce((sum, score) => sum + score, 0) / scores.length) * 10) / 10 : null
  const openGaps = (data?.gaps ?? []).filter((gap) => !gap.is_resolved)
  const tasks = data?.tasks ?? []
  const openTasks = tasks.filter((task) => task.status !== 'done')
  const overdueTasks = openTasks.filter((task) => isPast(task.due_date))

  const actionButton = () => {
    if (tab === 'assessments') {
      return (
        <Button onClick={() => setModal({ kind: 'assessment' })}>
          <Icon d={ICONS.plus} className="h-4 w-4" />
          Record assessment
        </Button>
      )
    }
    if (tab === 'gaps') {
      return (
        <Button onClick={() => setModal({ kind: 'gap' })}>
          <Icon d={ICONS.plus} className="h-4 w-4" />
          Raise gap
        </Button>
      )
    }
    return (
      <Button onClick={() => setModal({ kind: 'task' })}>
        <Icon d={ICONS.plus} className="h-4 w-4" />
        New task
      </Button>
    )
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Assessments & Gaps"
        description="Assess compliance against obligations with scores and reviewer notes, raise gaps where the bank falls short, and drive remediation tasks to completion."
        actions={actionButton()}
      />

      {resource.error && !data && <ErrorState message={resource.error} onRetry={resource.reload} />}
      {!data && !resource.error && <LoadingState label="Loading assessments…" />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard
              label="Average assessment score"
              value={averageScore === null ? '—' : `${averageScore}%`}
              hint={`${data.assessments.length} assessments recorded`}
            />
            <SummaryCard
              label="Open gaps"
              value={openGaps.length}
              hint={`${data.gaps.length - openGaps.length} resolved`}
            />
            <SummaryCard
              label="Open remediation tasks"
              value={openTasks.length}
              hint={`${tasks.length - openTasks.length} completed`}
            />
            <SummaryCard
              label="Overdue tasks"
              value={overdueTasks.length}
              hint={overdueTasks.length === 0 ? 'Nothing past due' : 'Past their due date'}
            />
          </div>

          <Tabs
            tabs={[
              { id: 'assessments', label: 'Assessments', count: data.assessments.length },
              { id: 'gaps', label: 'Gaps', count: data.gaps.length },
              { id: 'tasks', label: 'Remediation tasks', count: data.tasks.length },
            ]}
            active={tab}
            onChange={(id) => setTab(id as TabId)}
          />

          {tab === 'assessments' &&
            (data.assessments.length === 0 ? (
              <EmptyState
                icon={ICONS.chart}
                title="No assessments recorded"
                message="Record the first assessment to start tracking compliance scores against obligations."
                action={
                  <Button onClick={() => setModal({ kind: 'assessment' })}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Record assessment
                  </Button>
                }
              />
            ) : (
              <Table
                head={
                  <>
                    <Th>Assessment</Th>
                    <Th>Obligation</Th>
                    <Th>Risk</Th>
                    <Th>Assessed</Th>
                    <Th>Score</Th>
                  </>
                }
              >
                {data.assessments.map((assessment) => (
                  <tr key={assessment.id} className="hover:bg-slate-50/70">
                    <Td className="max-w-sm">
                      <p className="font-medium text-slate-900">{assessment.name}</p>
                      {assessment.reviewer_notes && (
                        <p className="mt-1 text-xs leading-5 text-slate-500">
                          {assessment.reviewer_notes}
                        </p>
                      )}
                    </Td>
                    <Td className="max-w-xs">
                      <p className="text-slate-700">{assessment.obligation_name}</p>
                    </Td>
                    <Td>
                      <RiskBadge risk={assessment.risk_level} />
                    </Td>
                    <Td className="whitespace-nowrap text-slate-600">
                      {formatDate(assessment.assessment_date)}
                    </Td>
                    <Td>
                      <ScoreBar score={assessment.score} />
                    </Td>
                  </tr>
                ))}
              </Table>
            ))}

          {tab === 'gaps' &&
            (data.gaps.length === 0 ? (
              <EmptyState
                icon={ICONS.flag}
                title="No compliance gaps"
                message="Raise a gap when an assessment or review finds that an obligation is not fully met."
                action={
                  <Button onClick={() => setModal({ kind: 'gap' })}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Raise gap
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                {data.gaps.map((gap) => {
                  const overdue = !gap.is_resolved && isPast(gap.remediation_deadline)
                  return (
                    <Card key={gap.id} className="p-5">
                      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="text-sm font-semibold text-slate-900">{gap.name}</h3>
                            {gap.is_resolved ? (
                              <Badge tone="emerald">Resolved</Badge>
                            ) : (
                              <Badge tone="amber">Open</Badge>
                            )}
                            <RiskBadge risk={gap.risk_level} />
                            {overdue && <Badge tone="rose">Overdue</Badge>}
                          </div>
                          <p className="mt-1 text-xs text-slate-500">
                            {gap.obligation_name}
                          </p>
                          <p className="mt-2 text-sm leading-6 text-slate-700">
                            {gap.description}
                          </p>
                          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                            <span>
                              Deadline:{' '}
                              <span className="font-medium text-slate-700">
                                {formatDate(gap.remediation_deadline)}
                              </span>
                            </span>
                            <span>
                              {gap.task_count} remediation task{gap.task_count === 1 ? '' : 's'}
                            </span>
                          </div>
                        </div>
                        <div className="shrink-0">
                          {gap.is_resolved ? (
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => toggleGap(gap)}
                              disabled={updatingGapId === gap.id}
                            >
                              <Icon d={ICONS.undo} className="h-3.5 w-3.5" />
                              {updatingGapId === gap.id ? 'Reopening…' : 'Reopen gap'}
                            </Button>
                          ) : (
                            <Button
                              variant="success"
                              size="sm"
                              onClick={() => toggleGap(gap)}
                              disabled={updatingGapId === gap.id}
                            >
                              <Icon d={ICONS.check} className="h-3.5 w-3.5" />
                              {updatingGapId === gap.id ? 'Resolving…' : 'Mark resolved'}
                            </Button>
                          )}
                        </div>
                      </div>
                    </Card>
                  )
                })}
              </div>
            ))}

          {tab === 'tasks' &&
            (data.tasks.length === 0 ? (
              <EmptyState
                icon={ICONS.clipboard}
                title="No remediation tasks"
                message="Turn gaps into concrete tasks with an owner and a due date so remediation can be tracked."
                action={
                  <Button onClick={() => setModal({ kind: 'task' })}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    New task
                  </Button>
                }
              />
            ) : (
              <Table
                head={
                  <>
                    <Th>Task</Th>
                    <Th>Gap / obligation</Th>
                    <Th>Assignee</Th>
                    <Th>Due</Th>
                    <Th>Status</Th>
                  </>
                }
              >
                {data.tasks.map((task) => {
                  const overdue = task.status !== 'done' && isPast(task.due_date)
                  return (
                    <tr key={task.id} className="hover:bg-slate-50/70">
                      <Td className="max-w-sm">
                        <p className="font-medium text-slate-900">{task.name}</p>
                        {task.completed_at && (
                          <p className="mt-1 text-xs text-emerald-700">
                            Completed {formatDate(task.completed_at)}
                          </p>
                        )}
                      </Td>
                      <Td className="max-w-xs">
                        <p className="text-slate-700">{task.gap_name}</p>
                        <p className="mt-0.5 text-xs text-slate-400">{task.obligation_name}</p>
                      </Td>
                      <Td className="whitespace-nowrap text-slate-600">
                        {task.assignee_name ?? 'Unassigned'}
                      </Td>
                      <Td className="whitespace-nowrap">
                        <span className={overdue ? 'font-medium text-rose-600' : 'text-slate-600'}>
                          {formatDate(task.due_date)}
                        </span>
                        {overdue && (
                          <span className="ml-1.5 rounded-full bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
                            Overdue
                          </span>
                        )}
                      </Td>
                      <Td>
                        <select
                          aria-label={`Status for ${task.name}`}
                          className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-700 shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-60"
                          value={task.status}
                          onChange={(event) => changeTaskStatus(task, event.target.value)}
                          disabled={updatingTaskId === task.id}
                        >
                          {TASK_STATUSES.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                      </Td>
                    </tr>
                  )
                })}
              </Table>
            ))}
        </>
      )}

      {modal?.kind === 'assessment' && data && (
        <AssessmentFormModal
          obligations={data.obligations}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal?.kind === 'gap' && data && (
        <GapFormModal
          obligations={data.obligations}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal?.kind === 'task' && data && (
        <TaskFormModal
          gaps={data.gaps}
          users={users}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
    </div>
  )
}

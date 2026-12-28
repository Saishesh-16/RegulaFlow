import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { useResource, useSubmit } from '../hooks'
import type { Control, Notify, Obligation, Requirement } from '../types'
import {
  Badge,
  Button,
  Callout,
  CheckboxField,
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
  Table,
  Td,
  Th,
} from '../ui'
import { cx, riskTone, truncate } from '../utils'
import { MappingFormModal } from './MappingModal'

interface ObligationsData {
  obligations: Obligation[]
  requirements: Requirement[]
  controls: Control[]
}

type RiskFilter = 'all' | 'high' | 'medium' | 'low'
type ModalState =
  | { kind: 'create' }
  | { kind: 'edit'; obligation: Obligation }
  | { kind: 'map'; obligationId: number }
  | null

const RISK_OPTIONS = [
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
]

export function RiskBadge({ risk }: { risk: string | null }) {
  return (
    <Badge tone={riskTone(risk)}>
      {risk ? risk.charAt(0).toUpperCase() + risk.slice(1) : 'Unspecified'}
    </Badge>
  )
}

function ObligationFormModal({
  obligations,
  requirements,
  onClose,
  onSaved,
}: {
  obligations: Obligation[]
  requirements: Requirement[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [name, setName] = useState('')
  const [requirementId, setRequirementId] = useState(requirements[0]?.requirement_id ?? '')
  const [riskLevel, setRiskLevel] = useState('medium')
  const [description, setDescription] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const duplicate = obligations.some(
        (item) => item.name.toLowerCase() === name.trim().toLowerCase(),
      )
      if (duplicate) {
        throw new Error('An obligation with this name already exists.')
      }
      const created = await endpoints.createObligation({
        name: name.trim(),
        description: description.trim(),
        requirement_id: requirementId,
        risk_level: riskLevel,
      })
      onSaved(`Obligation “${truncate(created.name, 48)}” created.`)
    })
  }

  return (
    <Modal
      open
      title="New obligation"
      description="Translate a regulatory requirement into an internal duty owned by the bank."
      onClose={onClose}
    >
      {requirements.length === 0 ? (
        <Callout tone="amber" icon={ICONS.alert}>
          No requirements exist yet. Add a regulatory document and extract a requirement in the
          Regulatory Library first.
        </Callout>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Obligation name" required>
            <input
              className={controlClass}
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Refresh KYC for high-risk customers annually"
              required
              minLength={3}
              maxLength={255}
              autoFocus
            />
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="sm:col-span-2">
              <Field label="Source requirement" required>
                <select
                  className={controlClass}
                  value={requirementId}
                  onChange={(event) => setRequirementId(event.target.value)}
                  required
                >
                  {requirements.map((requirement) => (
                    <option key={requirement.requirement_id} value={requirement.requirement_id}>
                      {requirement.reference_code} — {truncate(requirement.document_title ?? '', 48)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="Risk level" required>
              <select
                className={controlClass}
                value={riskLevel}
                onChange={(event) => setRiskLevel(event.target.value)}
                required
              >
                {RISK_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <Field label="Description" required>
            <textarea
              className={controlClass}
              rows={3}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="What must the bank do, for which customers or processes, and how often?"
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
              {submitter.busy ? 'Saving…' : 'Create obligation'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function EditObligationModal({
  obligation,
  onClose,
  onSaved,
}: {
  obligation: Obligation
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [riskLevel, setRiskLevel] = useState(obligation.risk_level)
  const [description, setDescription] = useState(obligation.description)
  const [isActive, setIsActive] = useState(obligation.is_active)
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      await endpoints.updateObligation(obligation.id, {
        risk_level: riskLevel,
        description: description.trim(),
        is_active: isActive,
      })
      onSaved(`Obligation “${truncate(obligation.name, 48)}” updated.`)
    })
  }

  return (
    <Modal open title="Edit obligation" description={obligation.name} onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        <Field label="Risk level" required>
          <select
            className={controlClass}
            value={riskLevel}
            onChange={(event) => setRiskLevel(event.target.value)}
            required
          >
            {RISK_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Description" required>
          <textarea
            className={controlClass}
            rows={4}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            required
            minLength={3}
          />
        </Field>
        <CheckboxField
          label="Obligation is active"
          checked={isActive}
          onChange={setIsActive}
        />
        {submitter.error && <FormError message={submitter.error} />}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
            Cancel
          </Button>
          <Button type="submit" disabled={submitter.busy}>
            {submitter.busy ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

export function ObligationsView({ notify }: { notify: Notify }) {
  const [modal, setModal] = useState<ModalState>(null)
  const [riskFilter, setRiskFilter] = useState<RiskFilter>('all')
  const [search, setSearch] = useState('')

  const resource = useResource<ObligationsData>('obligations', async () => {
    const [obligations, requirements, controls] = await Promise.all([
      endpoints.obligations(),
      endpoints.requirements(),
      endpoints.controls(),
    ])
    return { obligations, requirements, controls }
  })

  const data = resource.data
  const obligations = data?.obligations ?? []

  const filtered = obligations.filter((obligation) => {
    if (riskFilter !== 'all' && obligation.risk_level !== riskFilter) return false
    if (!search.trim()) return true
    const haystack =
      `${obligation.name} ${obligation.description} ${obligation.requirement_reference ?? ''} ${obligation.document_title ?? ''}`.toLowerCase()
    return haystack.includes(search.trim().toLowerCase())
  })

  const active = obligations.filter((item) => item.is_active)
  const counts = {
    all: obligations.length,
    high: obligations.filter((item) => item.risk_level === 'high').length,
    medium: obligations.filter((item) => item.risk_level === 'medium').length,
    low: obligations.filter((item) => item.risk_level === 'low').length,
  }
  const unmapped = active.filter((item) => item.control_count === 0).length
  const withGaps = active.filter((item) => item.open_gap_count > 0).length

  const handleSaved = (message: string) => {
    notify('success', message)
    setModal(null)
    resource.reload()
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Obligations"
        description="Bank-specific duties derived from regulatory requirements. Each obligation keeps its source clause, risk level and coverage at hand."
        actions={
          <Button onClick={() => setModal({ kind: 'create' })}>
            <Icon d={ICONS.plus} className="h-4 w-4" />
            New obligation
          </Button>
        }
      />

      {resource.error && !data && <ErrorState message={resource.error} onRetry={resource.reload} />}
      {!data && !resource.error && <LoadingState label="Loading obligations…" />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard label="Active obligations" value={active.length} hint={`${obligations.length} total`} />
            <SummaryCard label="High risk" value={counts.high} hint="Require closest monitoring" />
            <SummaryCard
              label="Without a mapped control"
              value={unmapped}
              hint={unmapped === 0 ? 'Every active obligation is covered' : 'Coverage gap to close'}
            />
            <SummaryCard label="With open gaps" value={withGaps} hint="From assessments" />
          </div>

          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <FilterChips<RiskFilter>
              value={riskFilter}
              onChange={setRiskFilter}
              options={[
                { value: 'all', label: 'All', count: counts.all },
                { value: 'high', label: 'High', count: counts.high },
                { value: 'medium', label: 'Medium', count: counts.medium },
                { value: 'low', label: 'Low', count: counts.low },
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
                placeholder="Search obligations…"
                aria-label="Search obligations"
              />
            </div>
          </div>

          {obligations.length === 0 ? (
            <EmptyState
              icon={ICONS.clipboard}
              title="No obligations yet"
              message="Derive the bank's first obligation from a regulatory requirement, or run the obligation derivation agent in Automation."
              action={
                <Button onClick={() => setModal({ kind: 'create' })}>
                  <Icon d={ICONS.plus} className="h-4 w-4" />
                  New obligation
                </Button>
              }
            />
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={ICONS.search}
              title="No matching obligations"
              message="Try a different search term or clear the risk filter."
              action={
                <Button
                  variant="secondary"
                  onClick={() => {
                    setSearch('')
                    setRiskFilter('all')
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
                  <Th>Obligation</Th>
                  <Th>Risk</Th>
                  <Th>Source requirement</Th>
                  <Th>Coverage</Th>
                  <Th>Status</Th>
                  <Th className="text-right">Actions</Th>
                </>
              }
            >
              {filtered.map((obligation) => (
                <tr key={obligation.id} className="hover:bg-slate-50/70">
                  <Td className="max-w-sm">
                    <p className="font-medium text-slate-900">{obligation.name}</p>
                    <p className="mt-1 text-xs leading-5 text-slate-500">
                      {truncate(obligation.description, 140)}
                    </p>
                  </Td>
                  <Td>
                    <RiskBadge risk={obligation.risk_level} />
                  </Td>
                  <Td className="max-w-[14rem]">
                    <p className="font-mono text-xs text-slate-700">
                      {obligation.requirement_reference ?? '—'}
                    </p>
                    <p className="mt-0.5 text-xs leading-5 text-slate-500">
                      {obligation.document_title ?? 'Unknown document'}
                    </p>
                  </Td>
                  <Td>
                    <div className="flex flex-col gap-1 text-xs">
                      <span
                        className={
                          obligation.control_count > 0
                            ? 'font-medium text-emerald-700'
                            : 'font-medium text-amber-700'
                        }
                      >
                        {obligation.control_count} control
                        {obligation.control_count === 1 ? '' : 's'}
                      </span>
                      <span className="text-slate-500">
                        {obligation.assessment_count} assessment
                        {obligation.assessment_count === 1 ? '' : 's'}
                      </span>
                      {obligation.open_gap_count > 0 && (
                        <span className="text-rose-600">
                          {obligation.open_gap_count} open gap
                          {obligation.open_gap_count === 1 ? '' : 's'}
                        </span>
                      )}
                    </div>
                  </Td>
                  <Td>
                    {obligation.is_active ? (
                      <Badge tone="emerald">Active</Badge>
                    ) : (
                      <Badge tone="slate">Inactive</Badge>
                    )}
                  </Td>
                  <Td className="text-right">
                    <div className="flex justify-end gap-1.5">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => setModal({ kind: 'map', obligationId: obligation.id })}
                      >
                        <Icon d={ICONS.link} className="h-3.5 w-3.5" />
                        Map control
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setModal({ kind: 'edit', obligation })}
                      >
                        Edit
                      </Button>
                    </div>
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </>
      )}

      {modal?.kind === 'create' && data && (
        <ObligationFormModal
          obligations={obligations}
          requirements={data.requirements}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal?.kind === 'edit' && (
        <EditObligationModal
          obligation={modal.obligation}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal?.kind === 'map' && data && (
        <MappingFormModal
          obligations={obligations}
          controls={data.controls}
          initialObligationId={modal.obligationId}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
    </div>
  )
}

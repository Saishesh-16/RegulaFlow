import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { errorMessage, useResource, useSubmit } from '../hooks'
import type { Control, Mapping, Notify, Obligation } from '../types'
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
  SummaryCard,
  Table,
  Tabs,
  Td,
  Th,
} from '../ui'
import { formatDate, truncate } from '../utils'
import { MappingFormModal } from './MappingModal'
import { RiskBadge } from './ObligationsView'

interface ControlsData {
  controls: Control[]
  obligations: Obligation[]
  mappings: Mapping[]
}

type TabId = 'mappings' | 'controls'
type ModalState = { kind: 'control' } | { kind: 'map'; obligationId?: number } | null

function ControlFormModal({
  onClose,
  onSaved,
}: {
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [name, setName] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createControl({ name: name.trim() })
      onSaved(`Control “${created.name}” created.`)
    })
  }

  return (
    <Modal
      open
      title="New control"
      description="Define an internal control that can be mapped to one or more obligations."
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Field label="Control name" required>
          <input
            className={controlClass}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Periodic KYC Review"
            required
            minLength={2}
            maxLength={255}
            autoFocus
          />
        </Field>
        {submitter.error && <FormError message={submitter.error} />}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
            Cancel
          </Button>
          <Button type="submit" disabled={submitter.busy}>
            {submitter.busy ? 'Saving…' : 'Create control'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

export function ControlsView({ notify }: { notify: Notify }) {
  const [tab, setTab] = useState<TabId>('mappings')
  const [modal, setModal] = useState<ModalState>(null)
  const [deletingId, setDeletingId] = useState<number | null>(null)

  const resource = useResource<ControlsData>('controls', async () => {
    const [controls, obligations, mappings] = await Promise.all([
      endpoints.controls(),
      endpoints.obligations(),
      endpoints.mappings(),
    ])
    return { controls, obligations, mappings }
  })

  const data = resource.data

  const handleSaved = (message: string) => {
    notify('success', message)
    setModal(null)
    resource.reload()
  }

  const handleDelete = async (mapping: Mapping) => {
    const confirmed = window.confirm(
      `Remove the mapping between “${mapping.control_name}” and “${truncate(mapping.obligation_name, 60)}”?`,
    )
    if (!confirmed) return
    setDeletingId(mapping.id)
    try {
      await endpoints.deleteMapping(mapping.id)
      notify('success', `Mapping with “${mapping.control_name}” removed.`)
      resource.reload()
    } catch (reason) {
      notify('error', errorMessage(reason))
    } finally {
      setDeletingId(null)
    }
  }

  const unmapped = (data?.obligations ?? []).filter(
    (obligation) => obligation.is_active && obligation.control_count === 0,
  )
  const covered = (data?.obligations ?? []).filter(
    (obligation) => obligation.is_active && obligation.control_count > 0,
  )

  return (
    <div className="space-y-5">
      <PageHeader
        title="Controls & Mappings"
        description="Define the internal controls that satisfy each obligation and record weighted mappings so coverage can be reviewed at a glance."
        actions={
          <>
            <Button variant="secondary" onClick={() => setModal({ kind: 'control' })}>
              <Icon d={ICONS.plus} className="h-4 w-4" />
              New control
            </Button>
            <Button onClick={() => setModal({ kind: 'map' })}>
              <Icon d={ICONS.link} className="h-4 w-4" />
              Map control
            </Button>
          </>
        }
      />

      {resource.error && !data && <ErrorState message={resource.error} onRetry={resource.reload} />}
      {!data && !resource.error && <LoadingState label="Loading controls…" />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard label="Controls defined" value={data.controls.length} />
            <SummaryCard label="Mappings recorded" value={data.mappings.length} />
            <SummaryCard
              label="Obligations covered"
              value={covered.length}
              hint={`of ${covered.length + unmapped.length} active`}
            />
            <SummaryCard
              label="Obligations without a control"
              value={unmapped.length}
              hint={unmapped.length === 0 ? 'Full coverage' : 'Needs a mapping'}
            />
          </div>

          {unmapped.length > 0 && (
            <Card className="border-amber-200 bg-amber-50/60 p-4">
              <div className="flex items-start gap-3">
                <Icon d={ICONS.alert} className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-amber-900">
                    {unmapped.length} active obligation{unmapped.length === 1 ? ' has' : 's have'} no
                    mapped control
                  </p>
                  <p className="mt-0.5 text-xs text-amber-800">
                    Unmapped obligations cannot be evidenced through controls. Map an existing
                    control or create a new one.
                  </p>
                  <ul className="mt-3 space-y-2">
                    {unmapped.map((obligation) => (
                      <li
                        key={obligation.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white px-3 py-2"
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <RiskBadge risk={obligation.risk_level} />
                          <span className="truncate text-sm font-medium text-slate-800">
                            {obligation.name}
                          </span>
                        </div>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setModal({ kind: 'map', obligationId: obligation.id })}
                        >
                          Map control
                        </Button>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </Card>
          )}

          <Tabs
            tabs={[
              { id: 'mappings', label: 'Mappings', count: data.mappings.length },
              { id: 'controls', label: 'Controls', count: data.controls.length },
            ]}
            active={tab}
            onChange={(id) => setTab(id as TabId)}
          />

          {tab === 'mappings' &&
            (data.mappings.length === 0 ? (
              <EmptyState
                icon={ICONS.link}
                title="No control mappings yet"
                message="Map a control to an obligation to show how the bank satisfies it. Each pair can be mapped once."
                action={
                  <Button onClick={() => setModal({ kind: 'map' })}>
                    <Icon d={ICONS.link} className="h-4 w-4" />
                    Map control
                  </Button>
                }
              />
            ) : (
              <Table
                head={
                  <>
                    <Th>Obligation</Th>
                    <Th>Control</Th>
                    <Th className="text-right">Weight</Th>
                    <Th>Mapping notes</Th>
                    <Th className="text-right">Actions</Th>
                  </>
                }
              >
                {data.mappings.map((mapping) => (
                  <tr key={mapping.id} className="hover:bg-slate-50/70">
                    <Td className="max-w-sm">
                      <p className="font-medium text-slate-900">{mapping.obligation_name}</p>
                      <div className="mt-1">
                        <RiskBadge risk={mapping.risk_level} />
                      </div>
                    </Td>
                    <Td>
                      <div className="flex items-center gap-2">
                        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
                          <Icon d={ICONS.shield} className="h-3.5 w-3.5" />
                        </span>
                        <span className="font-medium text-slate-800">{mapping.control_name}</span>
                      </div>
                    </Td>
                    <Td className="text-right">
                      <Badge tone="indigo">{mapping.weight ?? 1} / 10</Badge>
                    </Td>
                    <Td className="max-w-xs text-xs leading-5 text-slate-500">
                      {mapping.mapping_notes || '—'}
                    </Td>
                    <Td className="text-right">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleDelete(mapping)}
                        disabled={deletingId === mapping.id}
                        className="text-rose-600 hover:bg-rose-50 hover:text-rose-700"
                      >
                        <Icon d={ICONS.trash} className="h-3.5 w-3.5" />
                        {deletingId === mapping.id ? 'Removing…' : 'Remove'}
                      </Button>
                    </Td>
                  </tr>
                ))}
              </Table>
            ))}

          {tab === 'controls' &&
            (data.controls.length === 0 ? (
              <EmptyState
                icon={ICONS.shield}
                title="No controls defined yet"
                message="Create the internal controls the bank uses to satisfy its regulatory obligations."
                action={
                  <Button onClick={() => setModal({ kind: 'control' })}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    New control
                  </Button>
                }
              />
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {data.controls.map((control) => (
                  <Card key={control.id} className="flex flex-col p-5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
                          <Icon d={ICONS.shield} className="h-4 w-4" />
                        </span>
                        <h3 className="text-sm font-semibold text-slate-900">{control.name}</h3>
                      </div>
                      <Badge tone={control.mapping_count > 0 ? 'emerald' : 'amber'}>
                        {control.mapping_count} mapping{control.mapping_count === 1 ? '' : 's'}
                      </Badge>
                    </div>
                    <div className="mt-4 flex-1">
                      {control.mapped_obligations.length === 0 ? (
                        <p className="text-xs text-slate-400">
                          Not yet mapped to any obligation.
                        </p>
                      ) : (
                        <ul className="space-y-1.5">
                          {control.mapped_obligations.map((name) => (
                            <li
                              key={name}
                              className="flex items-start gap-2 text-xs leading-5 text-slate-600"
                            >
                              <Icon
                                d={ICONS.check}
                                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500"
                              />
                              {name}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <p className="mt-4 border-t border-slate-100 pt-3 text-[11px] text-slate-400">
                      Created {formatDate(control.created_at)}
                    </p>
                  </Card>
                ))}
              </div>
            ))}
        </>
      )}

      {modal?.kind === 'control' && (
        <ControlFormModal onClose={() => setModal(null)} onSaved={handleSaved} />
      )}
      {modal?.kind === 'map' && data && (
        <MappingFormModal
          obligations={data.obligations}
          controls={data.controls}
          initialObligationId={modal.obligationId}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
    </div>
  )
}

import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { optional, useSubmit } from '../hooks'
import type { Control, Obligation } from '../types'
import { Button, Callout, controlClass, Field, FormError, ICONS, Modal } from '../ui'
import { truncate } from '../utils'

export function MappingFormModal({
  obligations,
  controls,
  initialObligationId,
  onClose,
  onSaved,
}: {
  obligations: Obligation[]
  controls: Control[]
  initialObligationId?: number | null
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [obligationId, setObligationId] = useState(
    String(initialObligationId ?? obligations[0]?.id ?? ''),
  )
  const [controlId, setControlId] = useState(String(controls[0]?.id ?? ''))
  const [weight, setWeight] = useState('1')
  const [notes, setNotes] = useState('')
  const submitter = useSubmit()

  const canSubmit = obligations.length > 0 && controls.length > 0

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const parsedWeight = Number(weight)
      const created = await endpoints.createMapping({
        obligation_id: Number(obligationId),
        control_id: Number(controlId),
        weight: Number.isFinite(parsedWeight) ? parsedWeight : 1,
        mapping_notes: optional(notes),
      })
      onSaved(`“${created.control_name}” mapped to “${truncate(created.obligation_name, 48)}”.`)
    })
  }

  return (
    <Modal
      open
      title="Map control to obligation"
      description="Each obligation–control pair can be mapped once. Use the weight to express how strongly the control covers the obligation."
      onClose={onClose}
    >
      {!canSubmit ? (
        <div className="space-y-3">
          <Callout tone="amber" icon={ICONS.alert}>
            Mapping needs at least one obligation and one control.
            {obligations.length === 0 && ' Create an obligation first.'}
            {controls.length === 0 && ' Create a control first.'}
          </Callout>
          <div className="flex justify-end">
            <Button variant="secondary" onClick={onClose}>
              Close
            </Button>
          </div>
        </div>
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
          <Field label="Control" required>
            <select
              className={controlClass}
              value={controlId}
              onChange={(event) => setControlId(event.target.value)}
              required
            >
              {controls.map((control) => (
                <option key={control.id} value={control.id}>
                  {control.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Weight" hint="1 (weak) to 10 (strong)">
              <input
                type="number"
                className={controlClass}
                min={1}
                max={10}
                step={1}
                value={weight}
                onChange={(event) => setWeight(event.target.value)}
                required
              />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Mapping notes">
                <input
                  className={controlClass}
                  value={notes}
                  onChange={(event) => setNotes(event.target.value)}
                  placeholder="How the control satisfies the obligation"
                />
              </Field>
            </div>
          </div>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Mapping…' : 'Create mapping'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

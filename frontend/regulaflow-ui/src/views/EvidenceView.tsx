import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { optional, useResource, useSubmit } from '../hooks'
import type {
  Assessment,
  Control,
  Evidence,
  LibraryDocument,
  Notify,
  Obligation,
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
  FormError,
  ICONS,
  Icon,
  LoadingState,
  Modal,
  PageHeader,
  SummaryCard,
} from '../ui'
import { formatDate, shortId } from '../utils'

interface EvidenceData {
  evidence: Evidence[]
  obligations: Obligation[]
  assessments: Assessment[]
  controls: Control[]
  documents: LibraryDocument[]
}

function EvidenceFormModal({
  obligations,
  assessments,
  controls,
  documents,
  onClose,
  onSaved,
}: {
  obligations: Obligation[]
  assessments: Assessment[]
  controls: Control[]
  documents: LibraryDocument[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [obligationId, setObligationId] = useState('')
  const [assessmentId, setAssessmentId] = useState('')
  const [controlId, setControlId] = useState('')
  const [documentId, setDocumentId] = useState('')
  const [filePath, setFilePath] = useState('')
  const [fileType, setFileType] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      if (!obligationId && !assessmentId) {
        throw new Error('Link the evidence to at least one obligation or assessment.')
      }
      const created = await endpoints.createEvidence({
        title: title.trim(),
        description: optional(description),
        obligation_id: obligationId ? Number(obligationId) : null,
        assessment_id: assessmentId ? Number(assessmentId) : null,
        control_id: controlId ? Number(controlId) : null,
        source_document_id: optional(documentId),
        file_path: optional(filePath),
        file_type: optional(fileType),
      })
      onSaved(`Evidence “${created.title}” added.`)
    })
  }

  return (
    <Modal
      open
      title="Add evidence"
      description="Record an audit artefact and link it to the obligation or assessment it supports."
      onClose={onClose}
      wide
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Field label="Title" required>
          <input
            className={controlClass}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="e.g. KYC refresh completion report – Q3 FY27"
            required
            minLength={3}
            maxLength={500}
            autoFocus
          />
        </Field>
        <Field label="Description">
          <textarea
            className={controlClass}
            rows={2}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="What does this artefact show?"
          />
        </Field>

        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Link to compliance records
          </p>
          <p className="mt-1 text-xs text-slate-500">
            At least one of obligation or assessment is required. If both are chosen they must
            belong to the same obligation.
          </p>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <Field label="Obligation">
              <select
                className={controlClass}
                value={obligationId}
                onChange={(event) => setObligationId(event.target.value)}
              >
                <option value="">None</option>
                {obligations.map((obligation) => (
                  <option key={obligation.id} value={obligation.id}>
                    {obligation.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Assessment">
              <select
                className={controlClass}
                value={assessmentId}
                onChange={(event) => setAssessmentId(event.target.value)}
              >
                <option value="">None</option>
                {assessments.map((assessment) => (
                  <option key={assessment.id} value={assessment.id}>
                    #{assessment.id} · {assessment.obligation_name}
                    {assessment.score !== null ? ` (${assessment.score}%)` : ''}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Control">
              <select
                className={controlClass}
                value={controlId}
                onChange={(event) => setControlId(event.target.value)}
              >
                <option value="">None</option>
                {controls.map((control) => (
                  <option key={control.id} value={control.id}>
                    {control.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Regulatory source document">
              <select
                className={controlClass}
                value={documentId}
                onChange={(event) => setDocumentId(event.target.value)}
              >
                <option value="">None</option>
                {documents.map((document) => (
                  <option key={document.document_id} value={document.document_id}>
                    {document.title}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="File reference" hint="Reference path only in this workspace; no binary is uploaded.">
            <input
              className={controlClass}
              value={filePath}
              onChange={(event) => setFilePath(event.target.value)}
              placeholder="/evidence/kyc-refresh-q3.pdf"
              maxLength={500}
            />
          </Field>
          <Field label="File type" hint="MIME type or short label.">
            <input
              className={controlClass}
              value={fileType}
              onChange={(event) => setFileType(event.target.value)}
              placeholder="application/pdf"
              maxLength={50}
            />
          </Field>
        </div>
        {submitter.error && <FormError message={submitter.error} />}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
            Cancel
          </Button>
          <Button type="submit" disabled={submitter.busy}>
            {submitter.busy ? 'Saving…' : 'Add evidence'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

export function EvidenceView({ notify }: { notify: Notify }) {
  const [modalOpen, setModalOpen] = useState(false)

  const resource = useResource<EvidenceData>('evidence', async () => {
    const [evidence, obligations, assessments, controls, documents] = await Promise.all([
      endpoints.evidence(),
      endpoints.obligations(),
      endpoints.assessments(),
      endpoints.controls(),
      endpoints.documents(),
    ])
    return { evidence, obligations, assessments, controls, documents }
  })

  const data = resource.data
  const linkedToAssessments = (data?.evidence ?? []).filter((item) => item.assessment_id !== null).length
  const linkedToObligations = (data?.evidence ?? []).filter((item) => item.obligation_id !== null && item.assessment_id === null).length
  const withFiles = (data?.evidence ?? []).filter((item) => item.file_path).length

  return (
    <div className="space-y-5">
      <PageHeader
        title="Evidence"
        description="Audit-ready artefacts linked to obligations, assessments, controls and source documents."
        actions={
          <Button onClick={() => setModalOpen(true)}>
            <Icon d={ICONS.plus} className="h-4 w-4" />
            Add evidence
          </Button>
        }
      />

      <Callout tone="sky" icon={ICONS.info}>
        Evidence records store metadata and file references. Binary document storage is not
        configured in this local workspace, so paths are placeholders and files are not uploaded.
      </Callout>

      {resource.error && !data && <ErrorState message={resource.error} onRetry={resource.reload} />}
      {!data && !resource.error && <LoadingState label="Loading evidence…" />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <SummaryCard label="Evidence items" value={data.evidence.length} />
            <SummaryCard label="Linked to assessments" value={linkedToAssessments} />
            <SummaryCard label="Linked only to obligations" value={linkedToObligations} />
            <SummaryCard
              label="With a file reference"
              value={withFiles}
              hint="Metadata and reference paths only"
            />
          </div>

          {data.evidence.length === 0 ? (
            <EmptyState
              icon={ICONS.folder}
              title="No evidence recorded yet"
              message="Add the artefacts that support your assessments — reports, sample testing workbooks, drill notes and registers."
              action={
                <Button onClick={() => setModalOpen(true)}>
                  <Icon d={ICONS.plus} className="h-4 w-4" />
                  Add evidence
                </Button>
              }
            />
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {data.evidence.map((item) => (
                <Card key={item.id} className="flex flex-col p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-3">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-sky-600">
                        <Icon d={ICONS.folder} className="h-4 w-4" />
                      </span>
                      <div className="min-w-0">
                        <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                        <p className="mt-0.5 text-xs text-slate-400">
                          Uploaded {formatDate(item.uploaded_at)}
                        </p>
                      </div>
                    </div>
                    <Badge tone="slate">#{item.id}</Badge>
                  </div>

                  {item.description && (
                    <p className="mt-3 text-sm leading-6 text-slate-600">{item.description}</p>
                  )}

                  <dl className="mt-4 grid gap-x-4 gap-y-2.5 border-t border-slate-100 pt-4 text-xs sm:grid-cols-2">
                    <div>
                      <dt className="text-slate-400">Obligation</dt>
                      <dd className="mt-0.5 font-medium text-slate-700">
                        {item.obligation_name ?? '—'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">Assessment</dt>
                      <dd className="mt-0.5 font-medium text-slate-700">
                        {item.assessment_id !== null
                          ? `#${item.assessment_id}${item.assessment_score !== null ? ` · ${item.assessment_score}%` : ''}`
                          : '—'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">Control</dt>
                      <dd className="mt-0.5 font-medium text-slate-700">
                        {item.control_name ?? '—'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-400">Source document</dt>
                      <dd className="mt-0.5 font-medium text-slate-700">
                        {item.source_document_title ?? '—'}
                      </dd>
                    </div>
                  </dl>

                  <div className="mt-4 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs">
                    <Icon d={ICONS.file} className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    {item.file_path ? (
                      <span className="break-all font-mono text-[11px] text-slate-600">
                        {item.file_path}
                      </span>
                    ) : (
                      <span className="text-slate-400">No file reference</span>
                    )}
                    {item.file_type && (
                      <Badge tone="slate" className="ml-auto">
                        {item.file_type}
                      </Badge>
                    )}
                  </div>
                  <p className="mt-2 text-[11px] text-slate-400">
                    Record ID {shortId(String(item.id))} · created {formatDate(item.created_at)}
                  </p>
                </Card>
              ))}
            </div>
          )}
        </>
      )}

      {modalOpen && data && (
        <EvidenceFormModal
          obligations={data.obligations}
          assessments={data.assessments}
          controls={data.controls}
          documents={data.documents}
          onClose={() => setModalOpen(false)}
          onSaved={(message) => {
            notify('success', message)
            setModalOpen(false)
            resource.reload()
          }}
        />
      )}
    </div>
  )
}

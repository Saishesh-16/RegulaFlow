import { useState } from 'react'
import type { FormEvent } from 'react'
import { endpoints } from '../api'
import { optional, useResource, useSubmit } from '../hooks'
import type {
  Circular,
  LibraryDocument,
  Notify,
  Requirement,
  RequirementRelationship,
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
  Table,
  Tabs,
  Td,
  Th,
} from '../ui'
import { dateInputToIso, formatDate, todayInput, truncate } from '../utils'

interface LibraryData {
  circulars: Circular[]
  documents: LibraryDocument[]
  requirements: Requirement[]
  relationships: RequirementRelationship[]
}

type ModalKind = 'circular' | 'document' | 'requirement' | 'relationship' | null
type TabId = 'circulars' | 'documents' | 'requirements' | 'relationships'

const RELATIONSHIP_TYPES = ['amends', 'supersedes', 'clarifies', 'references', 'related']

// ---------------------------------------------------------------------------
// Forms
// ---------------------------------------------------------------------------

function CircularFormModal({
  open,
  onClose,
  onSaved,
}: {
  open: boolean
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [title, setTitle] = useState('')
  const [reference, setReference] = useState('')
  const [published, setPublished] = useState(todayInput())
  const [effective, setEffective] = useState('')
  const [summary, setSummary] = useState('')
  const [url, setUrl] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createCircular({
        title: title.trim(),
        reference_number: reference.trim(),
        publication_date: dateInputToIso(published),
        effective_date: dateInputToIso(effective),
        summary: optional(summary),
        url: optional(url),
      })
      onSaved(`Circular ${created.reference_number} ingested.`)
    })
  }

  return (
    <Modal
      open={open}
      title="Ingest circular"
      description="Register a regulatory publication. Documents and requirements can then be attached to it."
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Field label="Title" required>
          <input
            className={controlClass}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="e.g. Master Direction – Customer Due Diligence"
            required
            minLength={3}
            autoFocus
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Reference number" required>
            <input
              className={controlClass}
              value={reference}
              onChange={(event) => setReference(event.target.value)}
              placeholder="RBI/2026-27/04"
              required
              minLength={2}
            />
          </Field>
          <Field label="Publication date">
            <input
              type="date"
              className={controlClass}
              value={published}
              onChange={(event) => setPublished(event.target.value)}
            />
          </Field>
          <Field label="Effective date">
            <input
              type="date"
              className={controlClass}
              value={effective}
              onChange={(event) => setEffective(event.target.value)}
            />
          </Field>
          <Field label="Source URL">
            <input
              className={controlClass}
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="https://www.rbi.org.in/…"
              maxLength={500}
            />
          </Field>
        </div>
        <Field label="Summary">
          <textarea
            className={controlClass}
            rows={3}
            value={summary}
            onChange={(event) => setSummary(event.target.value)}
            placeholder="Short description of what the circular covers."
          />
        </Field>
        {submitter.error && <FormError message={submitter.error} />}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
            Cancel
          </Button>
          <Button type="submit" disabled={submitter.busy}>
            {submitter.busy ? 'Saving…' : 'Ingest circular'}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

function DocumentFormModal({
  open,
  circulars,
  onClose,
  onSaved,
}: {
  open: boolean
  circulars: Circular[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [circularId, setCircularId] = useState(circulars[0]?.circular_id ?? '')
  const [title, setTitle] = useState('')
  const [referenceCode, setReferenceCode] = useState('')
  const [published, setPublished] = useState('')
  const [effective, setEffective] = useState('')
  const [publicDomain, setPublicDomain] = useState(true)
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createDocument({
        circular_id: circularId,
        title: title.trim(),
        reference_code: optional(referenceCode),
        publication_date: dateInputToIso(published),
        effective_date: dateInputToIso(effective),
        is_public_domain: publicDomain,
      })
      onSaved(`Document “${created.title}” created with version 1.`)
    })
  }

  return (
    <Modal
      open={open}
      title="Add document"
      description="Documents are versioned; the first version is created automatically."
      onClose={onClose}
    >
      {circulars.length === 0 ? (
        <Callout tone="amber" icon={ICONS.alert}>
          No circulars exist yet. Ingest a circular first, then add documents to it.
        </Callout>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Circular" required>
            <select
              className={controlClass}
              value={circularId}
              onChange={(event) => setCircularId(event.target.value)}
              required
            >
              {circulars.map((circular) => (
                <option key={circular.circular_id} value={circular.circular_id}>
                  {circular.reference_number} — {truncate(circular.title, 60)}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Document title" required>
            <input
              className={controlClass}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="e.g. Master Direction – KYC (Demo Extract)"
              required
              minLength={3}
              autoFocus
            />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Internal reference code">
              <input
                className={controlClass}
                value={referenceCode}
                onChange={(event) => setReferenceCode(event.target.value)}
                placeholder="MD-KYC-2026"
                maxLength={200}
              />
            </Field>
            <Field label="Publication date" hint="Defaults to the circular date when blank.">
              <input
                type="date"
                className={controlClass}
                value={published}
                onChange={(event) => setPublished(event.target.value)}
              />
            </Field>
            <Field label="Effective date" hint="Defaults to the circular date when blank.">
              <input
                type="date"
                className={controlClass}
                value={effective}
                onChange={(event) => setEffective(event.target.value)}
              />
            </Field>
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={publicDomain}
              onChange={(event) => setPublicDomain(event.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-indigo-600"
            />
            Public domain publication
          </label>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Saving…' : 'Add document'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function RequirementFormModal({
  open,
  documents,
  initialDocumentId,
  onClose,
  onSaved,
}: {
  open: boolean
  documents: LibraryDocument[]
  initialDocumentId?: string | null
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [documentId, setDocumentId] = useState(initialDocumentId ?? documents[0]?.document_id ?? '')
  const [referenceCode, setReferenceCode] = useState('')
  const [section, setSection] = useState('')
  const [clause, setClause] = useState('')
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      const created = await endpoints.createRequirement({
        document_id: documentId,
        reference_code: referenceCode.trim(),
        section_reference: optional(section),
        clause_text: clause.trim(),
      })
      onSaved(`Requirement ${created.reference_code} extracted.`)
    })
  }

  return (
    <Modal
      open={open}
      title="Extract requirement"
      description="Paragraph-level requirements are the traceable source for every obligation."
      onClose={onClose}
    >
      {documents.length === 0 ? (
        <Callout tone="amber" icon={ICONS.alert}>
          No documents exist yet. Add a document to a circular first.
        </Callout>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Document" required>
            <select
              className={controlClass}
              value={documentId}
              onChange={(event) => setDocumentId(event.target.value)}
              required
            >
              {documents.map((document) => (
                <option key={document.document_id} value={document.document_id}>
                  {document.title}
                  {document.circular_reference ? ` (${document.circular_reference})` : ''}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Requirement reference" required>
              <input
                className={controlClass}
                value={referenceCode}
                onChange={(event) => setReferenceCode(event.target.value)}
                placeholder="e.g. 4.2.1"
                required
                maxLength={200}
                autoFocus
              />
            </Field>
            <Field label="Section reference">
              <input
                className={controlClass}
                value={section}
                onChange={(event) => setSection(event.target.value)}
                placeholder="e.g. Chapter IV, Para 4.2"
                maxLength={200}
              />
            </Field>
          </div>
          <Field label="Clause text" required>
            <textarea
              className={controlClass}
              rows={4}
              value={clause}
              onChange={(event) => setClause(event.target.value)}
              placeholder="Verbatim or summarised requirement text."
              required
              minLength={5}
            />
          </Field>
          {submitter.error && <FormError message={submitter.error} />}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="secondary" onClick={onClose} disabled={submitter.busy}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitter.busy}>
              {submitter.busy ? 'Saving…' : 'Extract requirement'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function RelationshipFormModal({
  open,
  requirements,
  onClose,
  onSaved,
}: {
  open: boolean
  requirements: Requirement[]
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [sourceId, setSourceId] = useState(requirements[0]?.requirement_id ?? '')
  const [targetId, setTargetId] = useState(
    requirements[1]?.requirement_id ?? requirements[0]?.requirement_id ?? '',
  )
  const [relationshipType, setRelationshipType] = useState(RELATIONSHIP_TYPES[0])
  const submitter = useSubmit()

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    await submitter.run(async () => {
      if (sourceId === targetId) {
        throw new Error('Choose two different requirements for the relationship.')
      }
      const created = await endpoints.createRelationship({
        source_requirement_id: sourceId,
        target_requirement_id: targetId,
        relationship_type: relationshipType,
      })
      onSaved(`${created.source_reference} ${created.relationship_type} ${created.target_reference}.`)
    })
  }

  return (
    <Modal
      open={open}
      title="Link requirements"
      description="Record how two requirements relate, e.g. an amendment or clarification."
      onClose={onClose}
    >
      {requirements.length < 2 ? (
        <Callout tone="amber" icon={ICONS.alert}>
          At least two requirements are needed to create a relationship.
        </Callout>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <Field label="Source requirement" required>
            <select
              className={controlClass}
              value={sourceId}
              onChange={(event) => setSourceId(event.target.value)}
              required
            >
              {requirements.map((requirement) => (
                <option key={requirement.requirement_id} value={requirement.requirement_id}>
                  {requirement.reference_code} — {truncate(requirement.document_title ?? '', 50)}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Relationship type" required>
            <select
              className={controlClass}
              value={relationshipType}
              onChange={(event) => setRelationshipType(event.target.value)}
              required
            >
              {RELATIONSHIP_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Target requirement" required>
            <select
              className={controlClass}
              value={targetId}
              onChange={(event) => setTargetId(event.target.value)}
              required
            >
              {requirements.map((requirement) => (
                <option key={requirement.requirement_id} value={requirement.requirement_id}>
                  {requirement.reference_code} — {truncate(requirement.document_title ?? '', 50)}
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
              {submitter.busy ? 'Saving…' : 'Create relationship'}
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

// ---------------------------------------------------------------------------
// View
// ---------------------------------------------------------------------------

export function LibraryView({ notify }: { notify: Notify }) {
  const [tab, setTab] = useState<TabId>('circulars')
  const [modal, setModal] = useState<ModalKind>(null)
  const [requirementDocumentId, setRequirementDocumentId] = useState<string | null>(null)

  const library = useResource<LibraryData>('library', async () => {
    const [circulars, documents, requirements, relationships] = await Promise.all([
      endpoints.circulars(),
      endpoints.documents(),
      endpoints.requirements(),
      endpoints.relationships(),
    ])
    return { circulars, documents, requirements, relationships }
  })

  const data = library.data
  const handleSaved = (message: string) => {
    notify('success', message)
    setModal(null)
    library.reload()
  }

  const openRequirementModal = (documentId?: string) => {
    setRequirementDocumentId(documentId ?? null)
    setModal('requirement')
  }

  const actionLabel: Record<TabId, string> = {
    circulars: 'Ingest circular',
    documents: 'Add document',
    requirements: 'Extract requirement',
    relationships: 'Link requirements',
  }

  const tabs = [
    { id: 'circulars', label: 'Circulars', count: data?.circulars.length },
    { id: 'documents', label: 'Documents', count: data?.documents.length },
    { id: 'requirements', label: 'Requirements', count: data?.requirements.length },
    { id: 'relationships', label: 'Relationships', count: data?.relationships.length },
  ]

  return (
    <div className="space-y-5">
      <PageHeader
        title="Regulatory Library"
        description="Ingest circulars, version their documents, break them into traceable requirements and record how requirements relate to each other."
        actions={
          <Button onClick={() => setModal(tab === 'relationships' ? 'relationship' : tab === 'circulars' ? 'circular' : tab === 'documents' ? 'document' : 'requirement')}>
            <Icon d={ICONS.plus} className="h-4 w-4" />
            {actionLabel[tab]}
          </Button>
        }
      />

      <Tabs tabs={tabs} active={tab} onChange={(id) => setTab(id as TabId)} />

      {library.error && !data && <ErrorState message={library.error} onRetry={library.reload} />}
      {!data && !library.error && <LoadingState label="Loading regulatory library…" />}

      {data && (
        <>
          {tab === 'circulars' &&
            (data.circulars.length === 0 ? (
              <EmptyState
                icon={ICONS.book}
                title="No circulars yet"
                message="Ingest your first regulatory publication to start building the library."
                action={
                  <Button onClick={() => setModal('circular')}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Ingest circular
                  </Button>
                }
              />
            ) : (
              <Table
                head={
                  <>
                    <Th>Circular</Th>
                    <Th>Reference</Th>
                    <Th>Published</Th>
                    <Th>Effective</Th>
                    <Th className="text-right">Documents</Th>
                    <Th className="text-right">Requirements</Th>
                  </>
                }
              >
                {data.circulars.map((circular) => (
                  <tr key={circular.circular_id} className="hover:bg-slate-50/70">
                    <Td className="max-w-md">
                      <p className="font-medium text-slate-900">{circular.title}</p>
                      {circular.summary && (
                        <p className="mt-1 text-xs leading-5 text-slate-500">
                          {truncate(circular.summary, 150)}
                        </p>
                      )}
                    </Td>
                    <Td>
                      <Badge tone="indigo">{circular.reference_number}</Badge>
                    </Td>
                    <Td className="whitespace-nowrap text-slate-600">
                      {formatDate(circular.publication_date)}
                    </Td>
                    <Td className="whitespace-nowrap text-slate-600">
                      {formatDate(circular.effective_date)}
                    </Td>
                    <Td className="text-right tabular-nums text-slate-700">
                      {circular.document_count}
                    </Td>
                    <Td className="text-right tabular-nums text-slate-700">
                      {circular.requirement_count}
                    </Td>
                  </tr>
                ))}
              </Table>
            ))}

          {tab === 'documents' &&
            (data.documents.length === 0 ? (
              <EmptyState
                icon={ICONS.file}
                title="No documents yet"
                message="Add a document to a circular. Each document starts at version 1."
                action={
                  <Button onClick={() => setModal('document')}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Add document
                  </Button>
                }
              />
            ) : (
              <Table
                head={
                  <>
                    <Th>Document</Th>
                    <Th>Circular</Th>
                    <Th>Reference code</Th>
                    <Th>Published</Th>
                    <Th>Effective</Th>
                    <Th className="text-right">Version</Th>
                    <Th className="text-right">Requirements</Th>
                    <Th />
                  </>
                }
              >
                {data.documents.map((document) => (
                  <tr key={document.document_id} className="hover:bg-slate-50/70">
                    <Td className="max-w-sm">
                      <p className="font-medium text-slate-900">{document.title}</p>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        {document.is_public_domain && <Badge tone="emerald">Public domain</Badge>}
                        {document.is_active ? (
                          <Badge tone="slate">Active</Badge>
                        ) : (
                          <Badge tone="amber">Inactive</Badge>
                        )}
                      </div>
                    </Td>
                    <Td>
                      <p className="text-slate-700">
                        {document.circular_reference ?? '—'}
                      </p>
                      <p className="mt-0.5 max-w-[14rem] truncate text-xs text-slate-400">
                        {document.circular_title ?? ''}
                      </p>
                    </Td>
                    <Td className="whitespace-nowrap font-mono text-xs text-slate-600">
                      {document.reference_code ?? '—'}
                    </Td>
                    <Td className="whitespace-nowrap text-slate-600">
                      {formatDate(document.publication_date)}
                    </Td>
                    <Td className="whitespace-nowrap text-slate-600">
                      {formatDate(document.effective_date)}
                    </Td>
                    <Td className="text-right">
                      <Badge tone="slate">v{document.current_version ?? 1}</Badge>
                    </Td>
                    <Td className="text-right tabular-nums text-slate-700">
                      {document.requirement_count}
                    </Td>
                    <Td className="text-right">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => openRequirementModal(document.document_id)}
                      >
                        <Icon d={ICONS.plus} className="h-3.5 w-3.5" />
                        Requirement
                      </Button>
                    </Td>
                  </tr>
                ))}
              </Table>
            ))}

          {tab === 'requirements' &&
            (data.requirements.length === 0 ? (
              <EmptyState
                icon={ICONS.clipboard}
                title="No requirements extracted"
                message="Break documents down into paragraph-level requirements so obligations can be traced back to source clauses."
                action={
                  <Button onClick={() => openRequirementModal()}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Extract requirement
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                {data.requirements.map((requirement) => (
                  <Card key={requirement.requirement_id} className="p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge tone="indigo">{requirement.reference_code}</Badge>
                          <span className="text-sm font-medium text-slate-800">
                            {requirement.document_title ?? 'Unknown document'}
                          </span>
                          {requirement.circular_reference && (
                            <span className="text-xs text-slate-400">
                              {requirement.circular_reference}
                            </span>
                          )}
                        </div>
                        {requirement.section_reference && (
                          <p className="mt-1.5 text-xs font-medium text-slate-500">
                            {requirement.section_reference}
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                        <Badge tone={requirement.obligation_count > 0 ? 'emerald' : 'amber'}>
                          {requirement.obligation_count > 0
                            ? `${requirement.obligation_count} obligation${requirement.obligation_count === 1 ? '' : 's'}`
                            : 'No obligations yet'}
                        </Badge>
                        {requirement.is_current && <Badge tone="slate">Current</Badge>}
                      </div>
                    </div>
                    <p className="mt-3 text-sm leading-6 text-slate-700">{requirement.clause_text}</p>
                  </Card>
                ))}
              </div>
            ))}

          {tab === 'relationships' &&
            (data.relationships.length === 0 ? (
              <EmptyState
                icon={ICONS.branch}
                title="No requirement relationships yet"
                message="Link requirements to record amendments, supersessions and clarifications between publications."
                action={
                  <Button onClick={() => setModal('relationship')}>
                    <Icon d={ICONS.plus} className="h-4 w-4" />
                    Link requirements
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                {data.relationships.map((relationship) => (
                  <Card key={relationship.relationship_id} className="flex flex-wrap items-center gap-3 p-4">
                    <Badge tone="indigo">{relationship.source_reference}</Badge>
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                      <Icon d={ICONS.arrowRight} className="h-3 w-3" />
                      {relationship.relationship_type}
                    </span>
                    <Badge tone="violet">{relationship.target_reference}</Badge>
                    <span className="ml-auto text-xs text-slate-400">
                      Added {formatDate(relationship.created_at)}
                    </span>
                  </Card>
                ))}
              </div>
            ))}
        </>
      )}

      {modal === 'circular' && (
        <CircularFormModal open onClose={() => setModal(null)} onSaved={handleSaved} />
      )}
      {modal === 'document' && data && (
        <DocumentFormModal
          open
          circulars={data.circulars}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal === 'requirement' && data && (
        <RequirementFormModal
          open
          documents={data.documents}
          initialDocumentId={requirementDocumentId}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
      {modal === 'relationship' && data && (
        <RelationshipFormModal
          open
          requirements={data.requirements}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
        />
      )}
    </div>
  )
}

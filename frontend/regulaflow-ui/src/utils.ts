export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' ')
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return `${date.toLocaleDateString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  })}, ${date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
}

/** Convert a `YYYY-MM-DD` date input value into an ISO timestamp (or null). */
export function dateInputToIso(value: string): string | null {
  if (!value) return null
  const date = new Date(`${value}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

/** Convert an ISO timestamp into the value format expected by `<input type="date">`. */
export function isoToDateInput(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

export function todayInput(): string {
  return isoToDateInput(new Date().toISOString())
}

export function humanizeAction(action: string): string {
  const cleaned = action.replace(/[._]/g, ' ')
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1)
}

export function formatLabel(value: string | null | undefined): string {
  if (!value) return '—'
  const cleaned = value.replace(/[_-]/g, ' ')
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1)
}

export function isPast(value: string | null | undefined): boolean {
  if (!value) return false
  return new Date(value).getTime() < Date.now()
}

export function truncate(value: string, max = 120): string {
  return value.length > max ? `${value.slice(0, max - 1)}…` : value
}

export function shortId(value: string | null | undefined, length = 8): string {
  if (!value) return '—'
  return value.length > length ? `${value.slice(0, length)}…` : value
}

export function formatDetail(detail: Record<string, unknown> | null): string {
  if (!detail) return '—'
  const entries = Object.entries(detail).filter(([, value]) => value !== null && value !== '')
  if (entries.length === 0) return '—'
  return entries
    .map(([key, value]) => {
      const rendered =
        typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)
      return `${key.replace(/_/g, ' ')}: ${rendered}`
    })
    .join(' · ')
}

export function scoreTone(score: number | null): 'emerald' | 'amber' | 'rose' | 'slate' {
  if (score === null) return 'slate'
  if (score >= 80) return 'emerald'
  if (score >= 65) return 'amber'
  return 'rose'
}

export function riskTone(risk: string | null): 'rose' | 'amber' | 'emerald' | 'slate' {
  switch ((risk ?? '').toLowerCase()) {
    case 'high':
      return 'rose'
    case 'medium':
      return 'amber'
    case 'low':
      return 'emerald'
    default:
      return 'slate'
  }
}

export function statusTone(status: string | null): 'emerald' | 'amber' | 'rose' | 'indigo' | 'slate' {
  switch ((status ?? '').toLowerCase()) {
    case 'approved':
    case 'completed':
    case 'resolved':
    case 'done':
      return 'emerald'
    case 'pending':
    case 'in_progress':
    case 'open':
      return 'amber'
    case 'rejected':
    case 'failed':
      return 'rose'
    case 'running':
      return 'indigo'
    default:
      return 'slate'
  }
}

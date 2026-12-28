import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message
  return 'Something went wrong.'
}

export interface Resource<T> {
  data: T | null
  loading: boolean
  error: string | null
  reload: () => void
  /** Replace local data after a mutation without a round trip. */
  setData: (data: T) => void
}

/**
 * Load an API resource and reload it whenever `key` changes or `reload()` is
 * called. Previous data stays visible while a reload is in flight.
 */
export function useResource<T>(key: string, load: () => Promise<T>): Resource<T> {
  const loadRef = useRef(load)
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)

  // Keep the ref pointing at the latest loader without writing it during render.
  useEffect(() => {
    loadRef.current = load
  })

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    loadRef.current().then(
      (result) => {
        if (cancelled) return
        setData(result)
        setLoading(false)
      },
      (reason: unknown) => {
        if (cancelled) return
        setError(errorMessage(reason))
        setLoading(false)
      },
    )
    return () => {
      cancelled = true
    }
  }, [key, tick])

  const reload = useCallback(() => setTick((value) => value + 1), [])

  return { data, loading, error, reload, setData }
}

export interface Submitter {
  busy: boolean
  error: string | null
  run: (action: () => Promise<void>) => Promise<boolean>
  reset: () => void
}

/** Track busy/error state for a modal form submission. */
export function useSubmit(): Submitter {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const run = useCallback(async (action: () => Promise<void>): Promise<boolean> => {
    setBusy(true)
    setError(null)
    try {
      await action()
      return true
    } catch (reason) {
      setError(errorMessage(reason))
      return false
    } finally {
      setBusy(false)
    }
  }, [])

  const reset = useCallback(() => setError(null), [])

  return { busy, error, run, reset }
}

/** Collapse whitespace and return null for empty optional fields. */
export function optional(value: string): string | null {
  const trimmed = value.trim()
  return trimmed === '' ? null : trimmed
}

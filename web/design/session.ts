import { useState, useEffect, useCallback, useRef } from 'react'
import { json, type Report, type Surface } from '../shared/types'
import type { Checks, Pair } from '../checks/results'

export type Model = Report & {
  checks?: Checks | null
  id: string
  name: string
  exchange?: { expected: number; read: number; valid: boolean }
}

type Revision = { id: string; name: string }

export type CandidateMetrics = {
  parts?: number
  volume_mm3?: number
  changed_parts?: number
  changed_labels?: string[]
  volume_delta_mm3?: number
  check_status?: string
  overlaps?: number
  targets_total?: number
  targets_met?: number
}

export type Candidate = Revision & { parent?: string | null; metrics?: CandidateMetrics }

export type ActionStep = {
  id: string
  kind: 'intent' | 'think' | 'code' | 'preview' | 'build' | 'check' | 'drive' | 'measure' | 'inspect' | 'render' | 'tool'
  title: string
  detail?: string
  state: 'running' | 'done' | 'warn' | 'error'
  ts: number
  duration_ms?: number | null
  parts?: string[]
}

export type JobState = {
  id: string
  changing: boolean
  status: string
  note: string
  started_at?: number
  thinking?: string
  thinking_active?: boolean
  thinking_ms?: number
  steps?: ActionStep[]
  preview_id?: string | null
  preview_complete?: boolean
}

export type TimelineSnapshot = {
  project?: string
  version?: string | null
  steps: ActionStep[]
  elapsed_ms?: number
  status?: 'done' | 'error' | 'stopped'
}

export type Line = {
  role: 'user' | 'ai' | 'error' | 'info'
  text: string
  version?: string | null
  thinking?: string
  thinking_ms?: number
  steps?: ActionStep[]
  elapsed_ms?: number
  supplement?: boolean
  attached?: boolean
  issue?: Pair
  picks?: { key: string; label: string; kind: string; surface?: Surface; path?: string[] }[]
}

export type Session = {
  active: string
  project: {
    brief?: string
    locked?: string[]
    current: string | null
    versions: Revision[]
    draft: Revision | null
    candidates?: Candidate[]
    messages: Line[]
  }
  projects: Revision[]
  job: JobState | null
  timeline?: TimelineSnapshot | null
  before?: Model | null
  stable?: Model | null
  model: Model
  connected: boolean
  engine?: 'agy' | 'gemini' | 'codex'
  engines?: ('agy' | 'gemini' | 'codex')[]
}

const CONCURRENT_ROUTES = new Set([
  'stop',
  'design/send',
  'design/lock',
  'design/brief',
  'select_candidate',
  'geometry/check',
])

export function useSession(onError: (message: string) => void) {
  const [state, set] = useState<Session>()
  const [pending, setPending] = useState(false)
  const [sseConnected, setSseConnected] = useState(false)
  const seq = useRef(0)

  const refresh = useCallback(async () => {
    const ticket = ++seq.current
    try {
      const next = await json<Session>('/api/state', { cache: 'no-store' })
      if (seq.current === ticket) set(next)
    } catch (e) {
      if (ticket === seq.current) onError((e as Error).message)
    }
  }, [onError])

  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    let closed = false
    const es = new EventSource('/api/design/stream')

    es.onopen = () => {
      if (!closed) setSseConnected(true)
    }

    es.addEventListener('state', (ev) => {
      if (closed) return
      try {
        const next = JSON.parse((ev as MessageEvent).data) as Session
        seq.current += 1
        set(next)
      } catch {
        /* ignore malformed frame */
      }
    })

    es.addEventListener('job', (ev) => {
      if (closed) return
      try {
        const nextJob = JSON.parse((ev as MessageEvent).data) as JobState
        set((old) => (old ? { ...old, job: nextJob } : old))
      } catch {
        /* ignore malformed frame */
      }
    })

    es.onerror = () => {
      if (!closed) setSseConnected(false)
    }

    return () => {
      closed = true
      setSseConnected(false)
      es.close()
    }
  }, [])

  const running = !!state?.job
  const checking = state?.model.checks?.status === 'running' || state?.stable?.checks?.status === 'running'

  // Fallback polling only when SSE is disconnected (or gentle keep-sync check).
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const interval = sseConnected ? (running || checking ? 2500 : 12000) : running ? 320 : checking ? 700 : 5000
    async function poll() {
      if (!sseConnected) await refresh()
      if (!cancelled) timer = setTimeout(poll, interval)
    }
    if (!sseConnected) void refresh()
    else timer = setTimeout(poll, interval)
    window.addEventListener('focus', refresh)
    return () => {
      cancelled = true
      clearTimeout(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [refresh, running, checking, sseConnected])

  const head = state?.project.draft?.id || state?.project.current || null
  const busy = running || pending

  async function act(route: string, values: Record<string, unknown> = {}, file?: File) {
    if (!state || pending || (running && !CONCURRENT_ROUTES.has(route))) return false
    setPending(true)
    onError('')
    try {
      await json('/api/' + route, {
        method: 'POST',
        headers: file ? { 'X-EasyCAD': '1' } : { 'X-EasyCAD': '1', 'Content-Type': 'application/json' },
        body: file || JSON.stringify({ project: state.active, version: head, ...values }),
      })
      await refresh()
      return true
    } catch (e) {
      onError((e as Error).message)
      return false
    } finally {
      setPending(false)
    }
  }

  return { state, busy, running, act, pending, head }
}

export type SessionControl = ReturnType<typeof useSession>

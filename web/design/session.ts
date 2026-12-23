import { useState, useEffect, useCallback, useRef } from 'react'
import { json, type Report, type Surface } from '../shared/types'
import type { Checks, Pair } from '../checks/results'
import type { DmuReport } from '../assembly/dmuTypes'

export type PackageInfo = {
  entry_file: string
  step_files: string[]
  missing_references: string[]
}

export type RevisionAudit = {
  source_name: string
  baseline_version?: string | null
  matched_count: number
  added: string[]
  removed: string[]
  modified: string[]
  unchanged: string[]
  inherited_joints: number
  broken_joints: Array<{ label: string; kind?: string; reason: string }>
}

export type Model = Report & {
  checks?: Checks | null
  dmu?: DmuReport | null
  id: string
  name: string
  exchange?: { expected: number; read: number; valid: boolean }
  package_info?: PackageInfo | null
  revision_audit?: RevisionAudit | null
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

export type ThinkingImage = {
  url: string
  caption?: string
}

export type ThinkingEntry = {
  id: string
  title?: string
  text: string
  active?: boolean
  duration_ms?: number
  seq: number
  group_key?: string
  images?: ThinkingImage[]
}

export type MemoryItem = {
  id: string
  title: string
  problem: string
  solution: string
  tags: string[]
  project_id?: string | null
  project_name?: string | null
  source_version?: string | null
  created_at: number
  updated_at: number
}

export type MemoryProposal = {
  id: string
  title: string
  problem: string
  solution: string
  tags: string[]
  status: 'pending' | 'confirmed' | 'dismissed'
  memory_id?: string | null
}

export type EvolutionStep = {
  id: string
  seq: number
  revision: string
  title: string
  kind: 'import' | 'preview' | 'build' | 'candidate' | 'accepted'
  parts_count: number
  labels: string[]
  timestamp: number
  parent_revision?: string | null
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
  thinking_entries?: ThinkingEntry[]
  memory_proposals?: MemoryProposal[]
  steps?: ActionStep[]
  preview_id?: string | null
  preview_complete?: boolean
}

export type Line = {
  role: 'user' | 'ai' | 'error' | 'info'
  text: string
  version?: string | null
  thinking?: string
  thinking_ms?: number
  thinking_entries?: ThinkingEntry[]
  memory_proposals?: MemoryProposal[]
  steps?: ActionStep[]
  elapsed_ms?: number
  supplement?: boolean
  attached?: boolean
  issue?: Pair
  picks?: { key: string; label: string; kind: string; surface?: Surface; path?: string[] }[]
}

export type ExemptOverlap = {
  a: string
  b: string
  kind: 'flexible' | 'press_fit' | 'thread' | 'accepted'
  reason?: string
  created_at?: number
}

export type Session = {
  active: string
  project: {
    brief?: string
    locked?: string[]
    flexible_parts?: string[]
    exempt_overlaps?: ExemptOverlap[]
    current: string | null
    versions: Revision[]
    draft: Revision | null
    candidates?: Candidate[]
    evolution?: EvolutionStep[]
    messages: Line[]
  }
  projects: Revision[]
  memories?: MemoryItem[]
  job: JobState | null
  before?: Model | null
  stable?: Model | null
  model: Model
  connected: boolean
  engine?: 'agy' | 'gemini' | 'codex'
  engines?: ('agy' | 'gemini' | 'codex')[]
}

const CONCURRENT_ROUTES = new Set([
  'stop',
  'rename',
  'design/send',
  'design/lock',
  'design/brief',
  'select_candidate',
  'geometry/check',
  'checks/exempt',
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

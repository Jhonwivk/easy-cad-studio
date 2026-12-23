/** Revision-local facts, triage grouping, exemptions and resolution diff. */
import type { Point } from '../shared/types'

export type ExemptionKind = 'flexible' | 'press_fit' | 'thread' | 'accepted'

export type Pair = {
  a: string
  b: string
  state: 'overlap' | 'expected_overlap' | 'unknown' | 'clear' | 'touch' | 'missing'
  mesh?: string
  distance?: number
  points?: [Point, Point]
  overlap?: number
  penetration_mm?: [number, number, number]
  separation_mm?: [number, number, number]
  reason?: string
  source?: 'user_flexible' | 'user_exempt' | 'model_flexible' | string
  exemption_kind?: ExemptionKind | string
  exempt_key?: string
  error?: string
}
export type FloatingPart = {
  key: string
  reason: 'isolated' | 'ungrounded_component' | string
  nearest_part?: string | null
  nearest_distance_mm?: number | null
}
export type MateClosure = {
  a: string
  b: string
  kind: string
  label: string
  pos_error_mm?: number
  angle_error_deg?: number
  offset_mm?: number
  brep_gap_mm?: number | null
  closed: boolean
  issue?: string | null
}
export type SelectedIssue = Pair & { token: string }
export type Checks = {
  status: 'running' | 'done' | 'partial' | 'error'
  token?: string
  error?: string
  total?: number
  tested?: number
  excluded?: number
  unknown?: number
  invalid?: string[]
  unread?: number
  pairs?: Pair[]
  expected_overlaps?: Pair[]
  floating_parts?: FloatingPart[]
  mate_closure?: MateClosure[]
  targets?: {
    kind?: 'min_gap' | 'span' | 'bore' | 'axis_distance' | 'frozen' | 'hardpoints_frozen'
    keys: string[]
    axis?: string | number[]
    mm?: number
    actual?: number | string
    angle_deg?: number
    tolerance?: number
    met?: boolean
    label?: string
    shifted?: Array<{ part: string; point: string; shift_mm: number | null }>
  }[]
  tight_clearances?: Array<{
    a: string
    b: string
    distance_mm: number
    required_mm: number
    deficit_mm: number
  }>
  interface_drifts?: Array<{
    part: string
    interface: string
    kind: 'connector_missing' | 'connector_shifted' | string
    shift_mm: number | null
    angle_deg: number | null
    detail: string
  }>
  recheck?: Pair & { previous?: number }
}

export type IssueSeverity = 'critical' | 'minor'

export type TriagedIssue = {
  id: string
  kind: 'overlap' | 'floating' | 'mate' | 'unknown'
  severity: IssueSeverity
  keys: string[]
  pair?: Pair
  floating?: FloatingPart
  mate?: MateClosure
  summaryText: string
  payload: Record<string, unknown>
}

export type PartIssueGroup = {
  key: string
  count: number
  criticalCount: number
  issues: TriagedIssue[]
}

export type ResolutionDiff = {
  resolved: TriagedIssue[]
  remaining: TriagedIssue[]
  introduced: TriagedIssue[]
}

export const number = (value: number) => (value > 0 && value < 0.0001 ? '<0.0001' : String(+value.toFixed(4)))
export const volume = (value: number) => number(value) + ' mm³'

export function pairId(a: string, b: string): string {
  const [x, y] = a < b ? [a, b] : [b, a]
  return `overlap:${x}|${y}`
}

export function classifyOverlapSeverity(row: Pair): IssueSeverity {
  const sep = row.separation_mm
  const maxShift = sep ? Math.max(...sep.map((v) => Math.abs(v))) : 0
  if (maxShift >= 1.0 || (row.overlap ?? 0) >= 100) return 'critical'
  return 'minor'
}

export function pairReading(row: Pair) {
  if (row.state === 'missing') return '实例已变更，需复核'
  if (row.state === 'unknown') return '尚未核实'
  if (row.state === 'expected_overlap') {
    const why = row.reason && row.reason !== 'flexible' && row.reason !== 'allowed' ? ` · ${row.reason}` : ''
    return '预期柔性/过盈 ' + volume(row.overlap!) + why
  }
  if (row.state === 'overlap') {
    const base = '重叠 ' + volume(row.overlap!)
    if (row.separation_mm) {
      const idx = row.separation_mm.findIndex((v) => Math.abs(v) > 1e-4)
      if (idx >= 0) {
        const axis = ['X', 'Y', 'Z'][idx]
        const delta = row.separation_mm[idx]
        return `${base} · 退让 ${axis}${delta >= 0 ? '+' : ''}${number(delta)} mm`
      }
    }
    return base
  }
  if (row.distance === undefined) return '未检出重叠，距离未核实'
  return row.state === 'touch' ? '接触 · 0 mm' : '间隙 ' + number(row.distance) + ' mm'
}

export function collectTriagedIssues(c: Checks | null | undefined): TriagedIssue[] {
  if (!c) return []
  const items: TriagedIssue[] = []
  for (const p of c.pairs || []) {
    if (p.state === 'overlap') {
      const severity = classifyOverlapSeverity(p)
      items.push({
        id: pairId(p.a, p.b),
        kind: 'overlap',
        severity,
        keys: [p.a, p.b],
        pair: p,
        summaryText: pairReading(p),
        payload: {
          kind: 'overlap',
          a: p.a,
          b: p.b,
          overlap_mm3: p.overlap,
          penetration_mm: p.penetration_mm,
          separation_mm: p.separation_mm,
        },
      })
    } else if (p.state === 'unknown') {
      items.push({
        id: `unknown:${[p.a, p.b].sort().join('|')}`,
        kind: 'unknown',
        severity: 'minor',
        keys: [p.a, p.b],
        pair: p,
        summaryText: p.error || '尚未核实',
        payload: { kind: 'unknown', a: p.a, b: p.b, error: p.error },
      })
    }
  }
  for (const f of c.floating_parts || []) {
    items.push({
      id: `floating:${f.key}`,
      kind: 'floating',
      severity: 'critical',
      keys: [f.key],
      floating: f,
      summaryText: f.reason === 'isolated' ? '悬空孤立件' : '未连接至固定基准',
      payload: {
        kind: 'floating',
        key: f.key,
        reason: f.reason,
        nearest_part: f.nearest_part,
        nearest_distance_mm: f.nearest_distance_mm,
      },
    })
  }
  for (const m of c.mate_closure || []) {
    if (!m.closed) {
      items.push({
        id: `mate:${[m.a, m.b].sort().join('|')}|${m.label}`,
        kind: 'mate',
        severity: 'critical',
        keys: [m.a, m.b],
        mate: m,
        summaryText: m.issue || `配合未闭合 (${number(m.brep_gap_mm ?? 0)} mm)`,
        payload: {
          kind: 'mate_closure',
          a: m.a,
          b: m.b,
          mate_kind: m.kind,
          label: m.label,
          brep_gap_mm: m.brep_gap_mm,
          issue: m.issue,
        },
      })
    }
  }
  return items
}

export function groupIssuesByPart(issues: TriagedIssue[]): PartIssueGroup[] {
  const byPart = new Map<string, TriagedIssue[]>()
  for (const item of issues) {
    for (const key of item.keys) {
      const list = byPart.get(key)
      if (list) list.push(item)
      else byPart.set(key, [item])
    }
  }
  // Greedy cover: order parts by most issues first so high-frequency offenders (e.g. a single rubber boot) bubble to the top
  const groups: PartIssueGroup[] = []
  for (const [key, list] of byPart.entries()) {
    groups.push({
      key,
      count: list.length,
      criticalCount: list.filter((i) => i.severity === 'critical').length,
      issues: list,
    })
  }
  groups.sort((a, b) => b.count - a.count || b.criticalCount - a.criticalCount || a.key.localeCompare(b.key))
  return groups
}

export function computeResolutionDiff(
  before: Checks | null | undefined,
  current: Checks | null | undefined,
): ResolutionDiff | null {
  if (!before || !current) return null
  if (before.status === 'running' || before.status === 'error' || current.status === 'running' || current.status === 'error') {
    return null
  }
  const prevItems = collectTriagedIssues(before)
  const currItems = collectTriagedIssues(current)
  if (prevItems.length === 0 && currItems.length === 0) return null
  const prevMap = new Map(prevItems.map((i) => [i.id, i]))
  const currMap = new Map(currItems.map((i) => [i.id, i]))
  const resolved = prevItems.filter((i) => !currMap.has(i.id))
  const remaining = currItems.filter((i) => prevMap.has(i.id))
  const introduced = currItems.filter((i) => !prevMap.has(i.id))
  return { resolved, remaining, introduced }
}

export function summary(c: Checks | null | undefined) {
  if (!c) return '未检查'
  if (c.status === 'running') return '检查中…'
  if (c.status === 'error') return '未完成'
  const count = c.pairs?.filter((p) => p.state === 'overlap').length || 0
  if (count) return count + ' 对重叠'
  const floating = c.floating_parts?.length || 0
  if (floating) return floating + ' 件悬空'
  const unclosed = c.mate_closure?.filter((m) => !m.closed).length || 0
  if (unclosed) return unclosed + ' 项配合未闭合'
  if (
    c.status === 'partial' ||
    c.unread ||
    c.targets?.some((t) => t.actual == null) ||
    c.recheck?.state === 'missing'
  )
    return '部分未核实'
  if (c.targets?.some((t) => t.met === false)) return '有偏差'
  if (c.recheck) return '已复查'
  return c.total ? '未见重叠' : '单件'
}

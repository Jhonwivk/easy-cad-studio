/** Revision-local facts, independent of the assistant's interpretation. */
import type { Point } from '../shared/types'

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
    kind?: 'min_gap' | 'span' | 'bore' | 'axis_distance' | 'frozen'
    keys: string[]
    axis?: string | number[]
    mm?: number
    actual?: number | string
    angle_deg?: number
    tolerance?: number
    met?: boolean
  }[]
  recheck?: Pair & { previous?: number }
}
export const number = (value: number) => (value > 0 && value < 0.0001 ? '<0.0001' : String(+value.toFixed(4)))
export const volume = (value: number) => number(value) + ' mm³'
export function pairReading(row: Pair) {
  if (row.state === 'missing') return '实例已变更，需复核'
  if (row.state === 'unknown') return '尚未核实'
  if (row.state === 'expected_overlap') return '预期柔性/过盈 ' + volume(row.overlap!)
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

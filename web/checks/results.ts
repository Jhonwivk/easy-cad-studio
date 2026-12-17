/** Revision-local facts, independent of the assistant's interpretation. */
import type { Point } from '../shared/types'

export type Pair = {
  a: string
  b: string
  state: 'overlap' | 'unknown' | 'clear' | 'touch' | 'missing'
  mesh?: string
  distance?: number
  points?: [Point, Point]
  overlap?: number
  error?: string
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
  if (row.state === 'overlap') return '重叠 ' + volume(row.overlap!)
  if (row.distance === undefined) return '未检出重叠，距离未核实'
  return row.state === 'touch' ? '接触 · 0 mm' : '间隙 ' + number(row.distance) + ' mm'
}
export function summary(c: Checks | null | undefined) {
  if (!c) return '未检查'
  if (c.status === 'running') return '检查中…'
  if (c.status === 'error') return '未完成'
  const count = c.pairs?.filter((p) => p.state === 'overlap').length || 0
  if (count) return count + ' 对重叠'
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

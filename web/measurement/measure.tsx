/** Dedicated inspection tool. Selections and readings live outside the design conversation. */
import { useEffect, useState } from 'react'
import { Ruler, X, RotateCcw } from 'lucide-react'
import {
  type Hit,
  type Part,
  type Point,
  type Mode,
  describe,
  fmt,
  reference,
  json,
  identity,
  extent,
} from '../shared/types'
import { HitIcon, coords } from '../shared/inspect'
import type { Viewport } from '../viewport/viewport'

export const commands = {
  free: '通用测量',
  distance: '最小距离',
  axis_distance: '轴心距',
  angle: '夹角',
  length: '边长',
  enclosed: '轮廓面积',
  area: '面面积',
  volume: '实体体积',
}
export type Command = keyof typeof commands
export const filterFor: Record<Command, Mode> = {
  free: 'auto',
  distance: 'auto',
  axis_distance: 'auto',
  angle: 'auto',
  length: 'edge',
  enclosed: 'edge',
  area: 'face',
  volume: 'solid',
}
export const combinations: Record<string, Mode[]> = {
  任意两对象: ['auto', 'auto'],
  点到点: ['vertex', 'vertex'],
  点到线: ['vertex', 'edge'],
  点到面: ['vertex', 'face'],
  线到线: ['edge', 'edge'],
  线到面: ['edge', 'face'],
  面到面: ['face', 'face'],
  实体到实体: ['solid', 'solid'],
}
type Result = {
  distance?: number
  wall_clearance?: number
  angle_deg?: number
  supplement_deg?: number
  points?: [Point, Point]
  area?: number
  error?: string
}
type Props = {
  project: string
  version: string
  exploded: boolean
  parts: Part[]
  hits: Hit[]
  command: Command
  change: (c: Command, preset?: string) => void
  preset: string
  drop: (i: number) => void
  close: () => void
  viewer: Viewport | null
}
export function MeasurePanel({
  project,
  version,
  exploded,
  parts,
  hits,
  command,
  change,
  preset,
  drop,
  close,
  viewer,
}: Props) {
  const [result, setResult] = useState<Result>()
  const twoTarget =
    command === 'distance' || command === 'free' || command === 'axis_distance' || command === 'angle'
  const query =
    (command === 'distance' || command === 'free') && hits.length === 2
      ? 'distance'
      : command === 'axis_distance' && hits.length === 2
        ? 'axis_distance'
        : command === 'angle' && hits.length === 2
          ? 'angle'
          : command === 'enclosed' && hits.length
            ? 'enclosed'
            : null
  const names = hits.map((h) => parts.find((p) => p.key === h.key)?.label)
  useEffect(() => {
    setResult(undefined)
    viewer?.dimension()
    if (!query) return
    const controller = new AbortController()
    const signal = controller.signal
    json<Result>('/api/geometry/measure', {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
      body: JSON.stringify({ project, version, operation: query, picks: hits.map(reference) }),
    })
      .then((data) => {
        if (!signal.aborted) {
          setResult(data)
          const label =
            data.distance != null
              ? (query === 'axis_distance' ? '中心距 ' : '') + Number(data.distance.toFixed(2)) + ' mm'
              : undefined
          viewer?.dimension(data.points, label)
        }
      })
      .catch((e) => {
        if (!signal.aborted) setResult({ error: e.message })
      })
    return () => {
      controller.abort()
      viewer?.dimension()
    }
  }, [project, query, hits, version, viewer])
  const h = hits[0]
  const pair = result?.points
  const xyz = pair ? (pair[1].map((x, i) => Math.abs(x - pair[0][i])) as Point) : null
  const single = h?.body || parts.find((p) => p.key === h?.key)
  const unit = (n: number, s = 'mm') => (
    <strong>
      {Number(n.toFixed(4))} <small>{s}</small>
    </strong>
  )
  const sum = (fn: (hit: Hit) => number) => hits.reduce((sum, h) => sum + fn(h), 0)
  const hint =
    command === 'free'
      ? '选一个对象查看自身属性，再选一个测最小距离。'
      : command === 'distance'
        ? '依次选择两个对象，测量实际几何之间的最小距离。'
        : command === 'axis_distance'
          ? '依次选择两个圆柱面、圆锥面或圆边，测量两轴线中心距与夹角。'
          : command === 'angle'
            ? '依次选择两个平面、圆柱面或直线边，测量夹角。'
            : command === 'length'
              ? '选择一条或多条边。'
              : command === 'area'
                ? '选择一个或多个面。'
                : command === 'volume'
                  ? '选择一个实体查看体积和外形尺寸。'
                  : '选择一条闭合边，或依次选取同一平面内首尾相连的边。'
  return (
    <section className="measureBox">
      <div className="measureHead">
        <Ruler />
        测量
        <i />
        <button title="退出测量" onClick={close}>
          <X />
        </button>
      </div>
      <div className="measureBody">
        <div className="commands">
          {(Object.keys(commands) as Command[]).map((k) => (
            <button
              aria-pressed={command === k}
              className={command === k ? 'on' : ''}
              key={k}
              onClick={() => change(k)}
            >
              {commands[k]}
            </button>
          ))}
        </div>
        {command === 'distance' && (
          <label className="preset">
            对象类型
            <select
              aria-label="距离对象类型"
              value={preset}
              onChange={(e) => change('distance', e.target.value)}
            >
              {Object.keys(combinations).map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
        )}
        <p>{hint}</p>
        {exploded && <p className="exploded-note">爆炸视图中按原装配位置测量</p>}
        <div className="targets">
          {hits.map((hit, i) => (
            <button key={identity(hit)} onClick={() => drop(i)}>
              <HitIcon hit={hit} />
              {names[i]} · {describe(hit)}
              <i />
              <X />
            </button>
          ))}
          {(!hits.length || (twoTarget && hits.length === 1)) && (
            <span>{twoTarget ? (hits.length === 0 ? '选择第一个对象' : '选择第二个对象') : '等待选择'}</span>
          )}
        </div>
        {hits.length > 0 && (
          <div className="readings" aria-live="polite">
            {query && !result && '正在测量…'}
            {result?.error && <p>{result.error}</p>}
            {result?.distance != null && (
              <>
                {command === 'axis_distance' ? '轴线中心距' : '最小距离'}
                {unit(result.distance)}
                {command === 'axis_distance' && result.wall_clearance != null && (
                  <span>孔壁净距　{fmt(result.wall_clearance)} mm</span>
                )}
                {command === 'axis_distance' && result.angle_deg != null && (
                  <span>轴线夹角　{fmt(result.angle_deg)}°</span>
                )}
                {xyz && (
                  <div className="delta">
                    {xyz.map((x, i) => (
                      <span key={i}>
                        Δ{'XYZ'[i]}
                        <b>{fmt(x)}</b>
                      </span>
                    ))}
                  </div>
                )}
              </>
            )}
            {command === 'angle' && result?.angle_deg != null && (
              <>
                夹角{unit(result.angle_deg, '°')}
                {result.supplement_deg != null && <span>补角　{fmt(result.supplement_deg)}°</span>}
              </>
            )}
            {result?.area != null && <>围合面积{unit(result.area, 'mm²')}</>}
            {command === 'enclosed' && <span>线长合计　{fmt(sum((h) => h.curve!.length))} mm</span>}
            {!query && command !== 'distance' && command !== 'axis_distance' && command !== 'angle' && (
              <>
                {h.vertex != null && h.point && (
                  <>
                    顶点坐标 XYZ<strong className="position">{coords(h.point)} mm</strong>
                  </>
                )}
                {h.curve && (
                  <>
                    {hits.length === 1 ? '边长' : '总长度'}
                    {unit(sum((h) => h.curve!.length))}
                    {hits.length === 1 && h.curve.diameter != null && (
                      <span>直径　{fmt(h.curve.diameter)} mm</span>
                    )}
                  </>
                )}
                {h.surface && (
                  <>
                    {hits.length === 1 ? '面面积' : '总面积'}
                    {unit(
                      sum((h) => h.surface!.area!),
                      'mm²',
                    )}
                    {hits.length === 1 && h.surface.diameter != null && (
                      <span>直径　{fmt(h.surface.diameter)} mm</span>
                    )}
                  </>
                )}
                {h.vertex == null && !h.curve && !h.surface && single && (
                  <>
                    体积{unit(single.volume, 'mm³')}
                    <span>外形尺寸 XYZ</span>
                    <span>{extent(single)}</span>
                  </>
                )}
              </>
            )}
          </div>
        )}
      </div>
      <div className="measureFoot">
        <button disabled={!hits.length} onClick={() => change(command, preset)}>
          <RotateCcw />
          重新测量
        </button>
        <button className="primary" onClick={close}>
          完成测量
        </button>
      </div>
    </section>
  )
}

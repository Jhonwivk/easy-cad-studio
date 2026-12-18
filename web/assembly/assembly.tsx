/** Inspect the same versioned relationships used by the kinematics service. */
import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, RotateCcw, X } from 'lucide-react'
import { fmt, json, type Point, type Part } from '../shared/types'
import { VernierSlider } from '../shared/PrecisionUI'
import { JointIcon } from './JointIcon'
import './assembly.css'

type Link = {
  a: string
  b?: string
  kind: string
  label: string
  origin?: Point
  axis?: Point
  limits?: [number, number]
  dof?: number
  face_a?: number
  face_b?: number
  value?: number
  status?: string
}
export type Assembly = {
  grounded: string[]
  joints: Link[]
  constraints: Link[]
  issues: string[]
  unlinked: string[]
}
type Poses = Record<string, number[]>
export type Inspection = { id: string; link: Link; value: number; poses?: Poses }
const names: Record<string, string> = {
  rigid: '固定副',
  revolute: '转动副',
  slider: '移动副',
  cylindrical: '圆柱副',
  ball: '球面副',
  planar: '平面副',
  fixed: '固定基准',
  coaxial: '同轴',
  coincident: '重合',
  parallel: '平行',
  perpendicular: '垂直',
  distance: '距离',
}
const motion: Record<string, string> = {
  rigid: '相对位置和姿态锁定',
  revolute: '同轴，轴向锁定',
  slider: '沿轴平移，转动锁定',
  cylindrical: '同轴，沿轴移动和转动',
  ball: '球心重合，允许三轴转动',
  planar: '平面重合，面内移动和转动',
}
const statuses: Record<string, string> = {
  verified: '零位已核对',
  declared: '未核实',
  invalid: '引用无效',
  conflict: '零位冲突',
}
const xyz = (p: Point) => p.map(fmt).join(' / ')
export function AssemblyPanel({
  project,
  version,
  assembly,
  parts,
  members,
  active,
  inspect,
  disabled,
}: {
  project: string
  version: string
  assembly?: Assembly | null
  parts: Part[]
  members: Set<string>
  active: Inspection | null
  inspect: (v: Inspection | null) => void
  disabled: boolean
}) {
  const [open, setOpen] = useState(true)
  const [value, setValue] = useState(0)
  const [failure, setFailure] = useState('')
  const [computing, setComputing] = useState(false)
  const link = active?.link
  const canDrive = link?.kind === 'revolute' || link?.kind === 'slider'
  const angular = link?.kind === 'revolute'
  const units = angular ? '°' : ' mm'
  const range = link?.limits || (angular ? [-90, 90] : [-25, 25])
  const name = (k: string) => parts.find((p) => p.key === k)?.label || k
  useEffect(() => {
    if (!active || !canDrive || disabled || value === active.value) {
      setComputing(false)
      return
    }
    if (!value) {
      inspect({ ...active, value: 0, poses: undefined })
      setFailure('')
      return
    }
    const controller = new AbortController()
    const signal = controller.signal
    setComputing(true)
    const timer = setTimeout(() => {
      json<{ poses: Poses }>('/api/assembly/drive', {
        method: 'POST',
        signal,
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project, version, index: Number(active.id.slice(1)), value }),
      })
        .then((data) => {
          if (!signal.aborted) {
            setFailure('')
            inspect({ ...active, value, poses: data.poses })
          }
        })
        .catch((err) => {
          if (!signal.aborted) setFailure(err.message)
        })
        .finally(() => {
          if (!signal.aborted) setComputing(false)
        })
    }, 35)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [value, active?.id, version, disabled])
  const sections: [string, string, Link[]][] = [
    [
      'c',
      '约束',
      [
        ...(assembly?.constraints || []),
        ...(assembly?.grounded || []).map((a) => ({ a, kind: 'fixed', label: '' })),
      ],
    ],
    ['j', '运动副', assembly?.joints || []],
  ]
  const visible = (l: Link) => !members.size || members.has(l.a) || !!(l.b && members.has(l.b))
  if (parts.length < 2 && !assembly) return null
  const count = sections.reduce((n, [, , items]) => n + items.filter(visible).length, 0)
  return (
    <div className="relations">
      <button className="relations-title" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? <ChevronDown /> : <ChevronRight />}
        {members.size ? '所选对象的关系' : '装配关系'}
        <i />
        {count || '未定义'}
      </button>
      {open && (
        <div className="relation-content">
          {assembly?.issues.map((err, i) => (
            <p className="relation-error" key={i}>
              {err}
            </p>
          ))}
          {!count && <p>{assembly ? '没有相关约束或运动副' : '当前模型未提供约束和运动副。'}</p>}
          {!!assembly?.unlinked.length && !members.size && <p>{assembly.unlinked.length} 件没有连接定义</p>}
          {link && active && (
            <div className="relation-detail">
              <div>
                <JointIcon kind={link.kind} title={names[link.kind] || link.kind} />
                <strong>{names[link.kind]}</strong>
                {link.dof != null && <span>局部 {link.dof} 自由度</span>}
                <i />
                <button title="退出关系预览" onClick={() => inspect(null)}>
                  <X />
                </button>
              </div>
              <span className="endpoint first">
                {name(link.a)}
                {link.face_a != null ? ' · 面 ' + (link.face_a + 1) : ''}
              </span>
              {link.b && (
                <span className="endpoint second">
                  {name(link.b)}
                  {link.face_b != null ? ' · 面 ' + (link.face_b + 1) : ''}
                </span>
              )}
              {motion[link.kind] && <div>{motion[link.kind]}</div>}
              {link.status && (
                <div>
                  {statuses[link.status]}
                  {link.kind === 'distance' && ' · ' + link.value + ' mm'}
                </div>
              )}
              {link.origin && <div>基点　{xyz(link.origin)} mm</div>}
              {link.axis && <div>轴向　{xyz(link.axis)}</div>}
              {canDrive && (
                <>
                  <div>
                    {link.limits ? '限位 ' + range.join(' ~ ') + units : '未定义限位'}
                    <i />
                    <b>
                      {fmt(active.value)}
                      {units}
                    </b>
                  </div>
                  <div>
                    <VernierSlider
                      ariaLabel="试动"
                      disabled={disabled || !!assembly?.issues.length}
                      min={range[0]}
                      max={range[1]}
                      step={angular ? 0.5 : 0.1}
                      unit={angular ? '°' : 'mm'}
                      resetValue={0}
                      value={value}
                      onChange={setValue}
                    />
                    <button className="icon" title="回到零位" onClick={() => setValue(0)}>
                      <RotateCcw />
                    </button>
                  </div>
                  <small>{computing ? '求解中…' : failure || '运动预览 · 未检查碰撞'}</small>
                </>
              )}
            </div>
          )}
          {sections.map(
            ([prefix, title, entries]) =>
              entries.some(visible) && (
                <div key={prefix}>
                  <small>{title}</small>
                  {entries.map((item, i) => {
                    const id = prefix + i
                    return (
                      visible(item) && (
                        <button
                          key={id}
                          className={'relation-row ' + (active?.id === id ? 'on' : '')}
                          disabled={disabled}
                          aria-pressed={active?.id === id}
                          title={item.label || names[item.kind]}
                          onClick={() => {
                            setValue(0)
                            setFailure('')
                            inspect(active?.id === id ? null : { id, link: item, value: 0 })
                          }}
                        >
                          <b className="relation-row-title">
                            <JointIcon kind={item.kind} title={names[item.kind] || item.kind} />
                            <span>
                              {names[item.kind]}
                              {item.label && item.label !== names[item.kind] ? ' · ' + item.label : ''}
                            </span>
                          </b>
                          <span>
                            {name(item.a)}
                            {item.b ? ' ↔ ' + name(item.b) : ''}
                          </span>
                        </button>
                      )
                    )
                  })}
                </div>
              ),
          )}
        </div>
      )}
    </div>
  )
}

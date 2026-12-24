/** Inspect the same versioned relationships used by the kinematics service. */
import { useEffect, useState } from 'react'
import { Activity, Check, ChevronDown, ChevronRight, LoaderCircle, RotateCcw, Sliders, Sparkles, X } from 'lucide-react'
import { fmt, json, type Point, type Part } from '../shared/types'
import { VernierSlider } from '../shared/PrecisionUI'
import { JointIcon } from './JointIcon'
import type { DmuReport, DmuRunOptions, InferredAssembly, MechanismDiagnosis } from './dmuTypes'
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
  couplings?: Array<{
    kind: string
    joint_a?: number
    joint_b?: number
    ratio?: number
    phase?: number
    offset?: number
    terms?: Array<{ joint: number; coef: number }>
    label?: string
  }>
  diagnosis?: MechanismDiagnosis | null
  overridden?: boolean
  has_native_assembly?: boolean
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
  dmuRunning = false,
  dmuReport,
  onOpenDmuReport,
  onRunDmu,
  onCancelDmu,
  onInferDmu,
  onConfirmRelations,
  onResetRelations,
  onAiInferRelations,
  onUpdateJointKind,
}: {
  project: string
  version: string
  assembly?: Assembly | null
  parts: Part[]
  members: Set<string>
  active: Inspection | null
  inspect: (v: Inspection | null) => void
  disabled: boolean
  dmuRunning?: boolean
  dmuReport?: DmuReport | null
  onOpenDmuReport?: () => void
  onRunDmu?: (opts: DmuRunOptions) => void
  onCancelDmu?: () => void
  onInferDmu?: () => Promise<InferredAssembly | null>
  onConfirmRelations?: (payload: {
    grounded: string[]
    joints: InferredAssembly['joints']
    constraints: InferredAssembly['constraints']
  }) => Promise<boolean>
  onResetRelations?: () => Promise<boolean>
  onAiInferRelations?: (inferred?: InferredAssembly | null) => void
  onUpdateJointKind?: (index: number, kind: string) => Promise<boolean>
}) {
  const [open, setOpen] = useState(true)
  const [value, setValue] = useState(0)
  const [failure, setFailure] = useState('')
  const [computing, setComputing] = useState(false)
  const [inferring, setInferring] = useState(false)
  const [inferred, setInferred] = useState<InferredAssembly | null>(null)
  const [selectedInferred, setSelectedInferred] = useState<Set<number>>(new Set())
  const [dmuMenuOpen, setDmuMenuOpen] = useState(false)
  const [optSweep, setOptSweep] = useState(true)
  const [optEnvelope, setOptEnvelope] = useState(true)
  const [optDisassembly, setOptDisassembly] = useState(false)
  const [optDynamics, setOptDynamics] = useState(false)
  const [optSingleJoint, setOptSingleJoint] = useState(false)
  const [optCoupled, setOptCoupled] = useState(false)
  const [minGapText, setMinGapText] = useState('')
  const [updatingKind, setUpdatingKind] = useState(false)
  const [multiDofOpen, setMultiDofOpen] = useState(false)
  const [multiValues, setMultiValues] = useState<Record<number, number>>({})
  const [multiBusy, setMultiBusy] = useState(false)
  const [multiError, setMultiError] = useState('')
  const link = active?.link
  const activeJointIndex = active?.id.startsWith('j') ? Number(active.id.slice(1)) : null
  const canDrive = link?.kind === 'revolute' || link?.kind === 'slider'
  const movableJoints = (assembly?.joints || [])
    .map((j, idx) => ({ idx, joint: j }))
    .filter(({ joint }) => joint.kind === 'revolute' || joint.kind === 'slider')
  const movableJointCount = movableJoints.length
  const angular = link?.kind === 'revolute'
  const units = angular ? '°' : ' mm'
  const range = link?.limits || (angular ? [-90, 90] : [-25, 25])
  const name = (k: string) => parts.find((p) => p.key === k)?.label || k
  /** Two drivers for the combined check: the joint being inspected plus the next independent one. */
  const coupledPick = (): number[] => {
    const coupledTargets = new Set(
      (assembly?.couplings || []).flatMap((c) => (c.joint_b != null ? [c.joint_b] : [])),
    )
    const independent = movableJoints.map((m) => m.idx).filter((i) => !coupledTargets.has(i))
    const pool = independent.length >= 2 ? independent : movableJoints.map((m) => m.idx)
    const first = canDrive && activeJointIndex != null && pool.includes(activeJointIndex) ? activeJointIndex : pool[0]
    const second = pool.find((i) => i !== first)
    return second == null ? [first] : [first, second]
  }

  useEffect(() => {
    if (active && active.value !== value) {
      setValue(active.value)
    }
  }, [active?.id, active?.value])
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
  useEffect(() => {
    if (!multiDofOpen || disabled || !movableJoints.length) return
    const nonZero = Object.entries(multiValues).filter(([, v]) => Math.abs(v) > 1e-6)
    const first = movableJoints[0]
    if (!nonZero.length) {
      if (active?.id === 'multi') {
        inspect({ id: 'multi', link: first.joint, value: 0, poses: undefined })
      }
      setMultiError('')
      setMultiBusy(false)
      return
    }
    const controller = new AbortController()
    const signal = controller.signal
    setMultiBusy(true)
    const timer = setTimeout(() => {
      const drivers: Record<number, number> = {}
      for (const { idx } of movableJoints) {
        const val = multiValues[idx] ?? 0
        if (Math.abs(val) > 1e-6) drivers[idx] = val
      }
      json<{ poses: Poses }>('/api/assembly/drive_multi', {
        method: 'POST',
        signal,
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project, version, drivers }),
      })
        .then((data) => {
          if (!signal.aborted) {
            setMultiError('')
            inspect({ id: 'multi', link: first.joint, value: 0, poses: data.poses })
          }
        })
        .catch((err) => {
          if (!signal.aborted) setMultiError(err.message || '多轴联动求解失败')
        })
        .finally(() => {
          if (!signal.aborted) setMultiBusy(false)
        })
    }, 45)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [multiDofOpen, multiValues, version, disabled])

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
          {assembly?.diagnosis && assembly.diagnosis.status !== 'empty' && (
            <div
              data-dmu-diagnosis=""
              title={`自由度 DOF=${assembly.diagnosis.dof} · 零位闭合残差 ${assembly.diagnosis.zero_residual.toExponential(1)} mm`}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                flexWrap: 'wrap',
                padding: '5px 8px',
                borderRadius: 6,
                fontSize: 11,
                background:
                  assembly.diagnosis.status === 'conflict'
                    ? 'rgba(239,68,68,0.16)'
                    : assembly.diagnosis.status === 'warning'
                      ? 'rgba(245,158,11,0.16)'
                      : 'rgba(16,185,129,0.14)',
                color:
                  assembly.diagnosis.status === 'conflict'
                    ? '#f87171'
                    : assembly.diagnosis.status === 'warning'
                      ? '#fbbf24'
                      : '#34d399',
              }}
            >
              <strong>可动自由度 {assembly.diagnosis.dof}</strong>
              <span>
                ·{' '}
                {assembly.diagnosis.zero_residual <= 1e-4
                  ? '装配已闭合'
                  : `错位 ${assembly.diagnosis.zero_residual.toFixed(3)} mm`}
              </span>
              {assembly.diagnosis.over_constrained > 0 && (
                <span>· 过约束 {assembly.diagnosis.over_constrained}</span>
              )}
              {assembly.diagnosis.singularities.length > 0 && (
                <span>· 卡死死点 {assembly.diagnosis.singularities[0].at_value}{assembly.diagnosis.singularities[0].unit}</span>
              )}
            </div>
          )}
          {(onInferDmu || onRunDmu || (assembly?.overridden && onResetRelations)) && parts.length >= 2 && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginBottom: 4 }}>
              {onInferDmu && (
                <button
                  type="button"
                  data-dmu-infer-btn=""
                  disabled={disabled || inferring}
                  onClick={() => {
                    setInferring(true)
                    void onInferDmu()
                      .then((res) => {
                        if (res) {
                          setInferred(res)
                          setSelectedInferred(new Set(res.joints.map((_, idx) => idx)))
                        }
                      })
                      .finally(() => setInferring(false))
                  }}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    height: 24,
                    padding: '0 8px',
                    fontSize: 11,
                    borderRadius: 5,
                    background: 'var(--slot)',
                    border: '1px solid var(--rule-strong)',
                  }}
                >
                  {inferring ? (
                    <LoaderCircle className="spin" style={{ width: 12, height: 12 }} />
                  ) : (
                    <Sparkles style={{ width: 12, height: 12 }} />
                  )}
                  自动识别配合
                </button>
              )}
              {assembly?.overridden && onResetRelations && (
                <button
                  type="button"
                  data-dmu-reset-btn=""
                  disabled={disabled}
                  title="清除手动或自动覆盖的配合，恢复模型自带的原始装配关系"
                  onClick={() => {
                    void onResetRelations().then((ok) => {
                      if (ok) {
                        setInferred(null)
                        inspect(null)
                      }
                    })
                  }}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    height: 24,
                    padding: '0 8px',
                    fontSize: 11,
                    borderRadius: 5,
                    background: 'rgba(245, 158, 11, 0.14)',
                    color: '#fbbf24',
                    border: '1px solid rgba(245, 158, 11, 0.4)',
                  }}
                >
                  <RotateCcw style={{ width: 11, height: 11 }} />
                  {assembly.has_native_assembly ? '恢复原始配合' : '清除识别配合'}
                </button>
              )}
              {onRunDmu && (
                <button
                  type="button"
                  data-dmu-run-trigger=""
                  disabled={disabled || dmuRunning}
                  onClick={() => setDmuMenuOpen((v) => !v)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    height: 24,
                    padding: '0 8px',
                    fontSize: 11,
                    fontWeight: 600,
                    borderRadius: 5,
                    background: 'var(--accent, #3b82f6)',
                    color: '#fff',
                  }}
                >
                  {dmuRunning ? (
                    <LoaderCircle className="spin" style={{ width: 12, height: 12 }} />
                  ) : (
                    <Activity style={{ width: 12, height: 12 }} />
                  )}
                  {dmuRunning ? '仿真计算中…' : '运动仿真 ▾'}
                </button>
              )}
              {movableJointCount >= 2 && (
                <button
                  type="button"
                  data-multi-dof-toggle=""
                  disabled={disabled}
                  aria-pressed={multiDofOpen}
                  onClick={() => {
                    const next = !multiDofOpen
                    setMultiDofOpen(next)
                    if (!next) {
                      setMultiValues({})
                      if (active?.id === 'multi') inspect(null)
                    } else {
                      setDmuMenuOpen(false)
                    }
                  }}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    height: 24,
                    padding: '0 8px',
                    fontSize: 11,
                    borderRadius: 5,
                    background: multiDofOpen ? 'rgba(59, 130, 246, 0.16)' : 'var(--slot)',
                    color: multiDofOpen ? 'var(--accent, #3b82f6)' : 'inherit',
                    border: multiDofOpen
                      ? '1px solid rgba(59, 130, 246, 0.45)'
                      : '1px solid var(--rule-strong)',
                  }}
                >
                  <Sliders style={{ width: 12, height: 12 }} />
                  多轴联动
                </button>
              )}
              {dmuRunning && onCancelDmu && (
                <button
                  type="button"
                  data-dmu-cancel-btn=""
                  onClick={onCancelDmu}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 3,
                    height: 24,
                    padding: '0 7px',
                    fontSize: 11,
                    fontWeight: 600,
                    borderRadius: 5,
                    background: 'rgba(239, 68, 68, 0.18)',
                    color: '#f87171',
                    border: '1px solid rgba(239, 68, 68, 0.45)',
                  }}
                >
                  <X style={{ width: 11, height: 11 }} />
                  停止
                </button>
              )}
            </div>
          )}
          {dmuRunning && (
            <div
              data-dmu-live-progress=""
              role="status"
              style={{
                display: 'grid',
                gap: 5,
                padding: '7px 8px',
                marginBottom: 6,
                borderRadius: 6,
                background: 'rgba(59, 130, 246, 0.1)',
                border: '1px solid rgba(59, 130, 246, 0.35)',
                fontSize: 11,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <LoaderCircle className="spin" style={{ width: 12, height: 12, flexShrink: 0, color: 'var(--accent, #3b82f6)' }} />
                <span style={{ flex: 1, minWidth: 0, wordBreak: 'break-word' }}>
                  {dmuReport?.progress?.detail || '正在启动运动仿真计算…'}
                </span>
                {dmuReport?.progress?.fraction != null && (
                  <strong style={{ flexShrink: 0 }}>{Math.round(dmuReport.progress.fraction * 100)}%</strong>
                )}
              </div>
              <div
                style={{
                  height: 4,
                  borderRadius: 99,
                  background: 'rgba(59, 130, 246, 0.2)',
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    height: '100%',
                    width: `${Math.max(8, Math.round((dmuReport?.progress?.fraction ?? 0.08) * 100))}%`,
                    background: 'var(--accent, #3b82f6)',
                    transition: 'width 200ms ease',
                  }}
                />
              </div>
            </div>
          )}
          {!dmuRunning && dmuReport && (dmuReport.status === 'done' || dmuReport.status === 'partial') && (
            <div
              data-dmu-summary-card=""
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: 6,
                padding: '6px 8px',
                marginBottom: 6,
                borderRadius: 6,
                fontSize: 11,
                background: dmuReport.sweeps?.some((s) => s.has_collision)
                  ? 'rgba(239, 68, 68, 0.12)'
                  : 'rgba(16, 185, 129, 0.12)',
                border: dmuReport.sweeps?.some((s) => s.has_collision)
                  ? '1px solid rgba(239, 68, 68, 0.35)'
                  : '1px solid rgba(16, 185, 129, 0.35)',
              }}
            >
              <span>
                {dmuReport.sweeps?.length
                  ? dmuReport.sweeps.some((s) => s.has_collision)
                    ? `仿真完成 · 检出 ${dmuReport.sweeps.filter((s) => s.has_collision).length} 处碰撞`
                    : `仿真完成 · ${dmuReport.sweeps.length} 个运动副无碰撞`
                  : '拆装与仿真检查已完成'}
              </span>
              {onOpenDmuReport && (
                <button
                  type="button"
                  onClick={onOpenDmuReport}
                  style={{
                    height: 22,
                    padding: '0 7px',
                    borderRadius: 4,
                    fontSize: 10.5,
                    fontWeight: 600,
                    background: 'var(--slot)',
                    border: '1px solid var(--rule-strong)',
                  }}
                >
                  查看报告
                </button>
              )}
            </div>
          )}
          {multiDofOpen && movableJointCount >= 2 && (
            <div
              data-multi-dof-panel=""
              style={{
                display: 'grid',
                gap: 6,
                padding: 8,
                marginBottom: 6,
                borderRadius: 6,
                background: 'var(--slot)',
                border: '1px solid var(--rule-strong)',
                fontSize: 11,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                <strong>多轴同步联动（{movableJointCount} 个自由度）</strong>
                <button
                  type="button"
                  data-multi-dof-reset=""
                  onClick={() => {
                    setMultiValues({})
                    setMultiError('')
                    if (active?.id === 'multi') inspect(null)
                  }}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 3,
                    height: 22,
                    padding: '0 6px',
                    borderRadius: 4,
                    fontSize: 10.5,
                    border: '1px solid var(--rule-strong)',
                  }}
                >
                  <RotateCcw style={{ width: 11, height: 11 }} />
                  全部回零
                </button>
              </div>
              {movableJoints.map(({ idx, joint }) => {
                const isRev = joint.kind === 'revolute'
                const lim = joint.limits || (isRev ? [-90, 90] : [-25, 25])
                const curVal = multiValues[idx] ?? 0
                return (
                  <div key={idx} style={{ display: 'grid', gap: 2 }}>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, minWidth: 0 }}>
                        <JointIcon kind={joint.kind} />
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {joint.label || `${name(joint.a)} ↔ ${name(joint.b || '')}`}
                        </span>
                      </span>
                      <b>
                        {fmt(curVal)}
                        {isRev ? '°' : ' mm'}
                      </b>
                    </div>
                    <VernierSlider
                      ariaLabel={joint.label || `运动副 ${idx}`}
                      disabled={disabled || !!assembly?.issues.length}
                      min={lim[0]}
                      max={lim[1]}
                      step={isRev ? 1 : 0.5}
                      unit={isRev ? '°' : 'mm'}
                      resetValue={0}
                      value={curVal}
                      onChange={(nextVal) => setMultiValues((prev) => ({ ...prev, [idx]: nextVal }))}
                    />
                  </div>
                )
              })}
              <small style={{ color: multiError ? '#f87171' : 'var(--muted)' }}>
                {multiBusy ? '正在同步求解多轴位姿…' : multiError || '可同时拖动多个关节实时预览复合姿态'}
              </small>
            </div>
          )}
          {dmuMenuOpen && onRunDmu && (
            <div
              data-dmu-options=""
              style={{
                display: 'grid',
                gap: 5,
                padding: 8,
                marginBottom: 6,
                borderRadius: 6,
                background: 'var(--slot)',
                border: '1px solid var(--rule-strong)',
                fontSize: 11.5,
              }}
            >
              {canDrive && activeJointIndex != null && movableJointCount > 1 && (
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer', paddingBottom: 4, borderBottom: '1px solid var(--rule)' }}>
                  <input
                    type="checkbox"
                    checked={optSingleJoint}
                    onChange={(e) => setOptSingleJoint(e.target.checked)}
                  />
                  <span>仅检查当前运动副（{link?.label || `#${activeJointIndex}`}）</span>
                </label>
              )}
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: 6, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  style={{ marginTop: 2 }}
                  checked={optSweep}
                  onChange={(e) => setOptSweep(e.target.checked)}
                />
                <span style={{ display: 'grid', gap: 1 }}>
                  <strong>运动碰撞与撞停检查</strong>
                  <small style={{ color: 'var(--muted)', fontSize: 10.5 }}>检查全行程是否撞车，标出精确卡死角度</small>
                </span>
              </label>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: 6, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  style={{ marginTop: 2 }}
                  checked={optEnvelope}
                  onChange={(e) => setOptEnvelope(e.target.checked)}
                />
                <span style={{ display: 'grid', gap: 1 }}>
                  <strong>生成运动空间包络</strong>
                  <small style={{ color: 'var(--muted)', fontSize: 10.5 }}>画出零件运动扫过的最大空间轮廓</small>
                </span>
              </label>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: 6, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  style={{ marginTop: 2 }}
                  checked={optDisassembly}
                  onChange={(e) => setOptDisassembly(e.target.checked)}
                />
                <span style={{ display: 'grid', gap: 1 }}>
                  <strong>拆装顺序检查</strong>
                  <small style={{ color: 'var(--muted)', fontSize: 10.5 }}>检查每个零件能否顺利装入或拆出</small>
                </span>
              </label>
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: 6, cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  style={{ marginTop: 2 }}
                  checked={optDynamics}
                  onChange={(e) => setOptDynamics(e.target.checked)}
                />
                <span style={{ display: 'grid', gap: 1 }}>
                  <strong>驱动扭矩与受力分析</strong>
                  <small style={{ color: 'var(--muted)', fontSize: 10.5 }}>估算电机所需峰值扭矩与轴承承受反力</small>
                </span>
              </label>
              {movableJointCount >= 2 && (
                <label data-dmu-coupled-option="" style={{ display: 'flex', alignItems: 'flex-start', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    style={{ marginTop: 2 }}
                    checked={optCoupled}
                    onChange={(e) => setOptCoupled(e.target.checked)}
                  />
                  <span style={{ display: 'grid', gap: 1 }}>
                    <strong>多动作组合碰撞检查</strong>
                    <small style={{ color: 'var(--muted)', fontSize: 10.5 }}>
                      同时动 {coupledPick().map((i) => (assembly?.joints[i]?.label || `#${i}`)).join(' + ')}，检查所有组合姿态
                    </small>
                  </span>
                </label>
              )}
              <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span style={{ flex: 1 }}>最小安全间隙 (mm)</span>
                <input
                  data-dmu-min-gap=""
                  type="number"
                  min={0}
                  step={0.1}
                  placeholder="不要求"
                  value={minGapText}
                  onChange={(e) => setMinGapText(e.target.value)}
                  style={{
                    width: 72,
                    height: 22,
                    fontSize: 11,
                    padding: '0 5px',
                    borderRadius: 4,
                    background: 'var(--panel, transparent)',
                    color: 'inherit',
                    border: '1px solid var(--rule-strong)',
                  }}
                />
              </label>
              <button
                type="button"
                disabled={dmuRunning || (!optSweep && !optDisassembly && !optDynamics && !optCoupled)}
                onClick={() => {
                  setDmuMenuOpen(false)
                  onRunDmu({
                    joint: optSingleJoint && canDrive && activeJointIndex != null ? activeJointIndex : null,
                    sweep: optSweep,
                    find_stop: optSweep,
                    envelope: optSweep && optEnvelope,
                    disassembly: optDisassembly,
                    dynamics: optDynamics ? { rpm: 30 } : null,
                    min_gap_mm: Math.max(0, Number(minGapText) || 0),
                    coupled_joints: optCoupled ? coupledPick() : null,
                  })
                }}
                style={{
                  height: 28,
                  marginTop: 2,
                  borderRadius: 5,
                  fontWeight: 600,
                  background: 'var(--accent, #3b82f6)',
                  color: '#fff',
                }}
              >
                开始运动仿真
              </button>
            </div>
          )}
          {inferred && onConfirmRelations && (
            <div
              data-dmu-inferred-drawer=""
              style={{
                display: 'grid',
                gap: 6,
                padding: 8,
                marginBottom: 6,
                borderRadius: 6,
                background: 'var(--slot)',
                border: '1px solid var(--accent, #3b82f6)',
                fontSize: 11.5,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <strong>
                  几何自动识别候选（{inferred.joints.length} 条
                  {inferred.summary?.redundant ? ` · 已过滤 ${inferred.summary.redundant} 条重复项` : ''}）
                </strong>
                <button type="button" onClick={() => setInferred(null)}>
                  <X style={{ width: 12, height: 12 }} />
                </button>
              </div>
              {inferred.preview_diagnosis && (
                <div
                  data-dmu-infer-preview=""
                  style={{
                    padding: '4px 7px',
                    borderRadius: 5,
                    fontSize: 11,
                    background:
                      inferred.preview_diagnosis.over_constrained > 0
                        ? 'rgba(245, 158, 11, 0.15)'
                        : 'rgba(16, 185, 129, 0.14)',
                    color: inferred.preview_diagnosis.over_constrained > 0 ? '#fbbf24' : '#34d399',
                  }}
                >
                  预计可动自由度 {inferred.preview_diagnosis.dof} · 过约束 {inferred.preview_diagnosis.over_constrained}
                  {inferred.unlinked_count ? ` · ${inferred.unlinked_count} 件未关联` : ' · 全部零件已连接'}
                </div>
              )}
              {(inferred.has_native_assembly || (assembly && !assembly.overridden && assembly.joints.length > 0)) && (
                <div
                  data-dmu-overwrite-warn=""
                  style={{
                    padding: '4px 7px',
                    borderRadius: 5,
                    fontSize: 10.5,
                    background: 'rgba(245, 158, 11, 0.14)',
                    border: '1px solid rgba(245, 158, 11, 0.35)',
                    color: '#fbbf24',
                  }}
                >
                  当前模型原本自带配合关系，确认启用将覆盖原关系（之后可随时点「恢复原始配合」还原）。
                </div>
              )}
              {inferred.grounded.length > 0 && (
                <div style={{ fontSize: 11, opacity: 0.85 }}>
                  固定基座：{inferred.grounded.map(name).join('、')}
                </div>
              )}
              <div style={{ display: 'grid', gap: 4, maxHeight: 240, overflowY: 'auto', paddingRight: 2 }}>
                {inferred.joints
                  .map((j, idx) => ({ j, idx }))
                  .sort(
                    (a, b) =>
                      Number(b.j.kind !== 'rigid') - Number(a.j.kind !== 'rigid') ||
                      Number(Boolean(b.j.ambiguity)) - Number(Boolean(a.j.ambiguity)) ||
                      a.idx - b.idx,
                  )
                  .map(({ j, idx }) => (
                    <div
                      key={idx}
                      title={j.ambiguity || j.label}
                      style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 11 }}
                    >
                      <input
                        type="checkbox"
                        checked={selectedInferred.has(idx)}
                        onChange={(e) => {
                          const next = new Set(selectedInferred)
                          if (e.target.checked) next.add(idx)
                          else next.delete(idx)
                          setSelectedInferred(next)
                        }}
                      />
                      <JointIcon kind={j.kind} />
                      <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {name(j.a)} ↔ {name(j.b)}
                        {j.ambiguity ? ' · 待确认' : ''}
                      </span>
                      <select
                        aria-label={`调整 ${name(j.a)} 与 ${name(j.b)} 的配合类型`}
                        value={j.kind}
                        onChange={(e) => {
                          const nextKind = e.target.value
                          setInferred((prev) =>
                            prev
                              ? {
                                  ...prev,
                                  joints: prev.joints.map((item, k) =>
                                    k === idx ? { ...item, kind: nextKind, label: names[nextKind] || nextKind } : item,
                                  ),
                                }
                              : prev,
                          )
                        }}
                        style={{
                          height: 20,
                          fontSize: 10.5,
                          borderRadius: 4,
                          padding: '0 3px',
                          background: 'var(--panel, transparent)',
                          color: 'inherit',
                          border: '1px solid var(--rule-strong)',
                        }}
                      >
                        <option value="rigid">固定副</option>
                        <option value="revolute">转动副</option>
                        <option value="slider">移动副</option>
                        <option value="cylindrical">圆柱副</option>
                        <option value="ball">球面副</option>
                        <option value="planar">平面副</option>
                      </select>
                    </div>
                  ))}
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  data-dmu-confirm-relations=""
                  onClick={() => {
                    const chosen = inferred.joints.filter((_, idx) => selectedInferred.has(idx))
                    void onConfirmRelations({
                      grounded: inferred.grounded,
                      joints: chosen,
                      constraints: inferred.constraints,
                    }).then((ok) => {
                      if (ok) setInferred(null)
                    })
                  }}
                  style={{
                    flex: 1,
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 4,
                    height: 26,
                    padding: '0 8px',
                    borderRadius: 5,
                    fontWeight: 600,
                    background: '#10b981',
                    color: '#fff',
                  }}
                >
                  <Check style={{ width: 12, height: 12 }} />
                  确认启用所选配合
                </button>
                {onAiInferRelations && (
                  <button
                    type="button"
                    data-dmu-ai-infer=""
                    title="静态 STEP 缺少谁固定、谁主动运动的语义时，交给 AI 结合三维图像与零件结构补全准确的运动关系"
                    onClick={() => {
                      const snap = inferred
                      setInferred(null)
                      onAiInferRelations(snap)
                    }}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: 4,
                      height: 26,
                      padding: '0 8px',
                      borderRadius: 5,
                      fontWeight: 600,
                      background: 'rgba(59, 130, 246, 0.16)',
                      color: 'var(--accent, #3b82f6)',
                      border: '1px solid rgba(59, 130, 246, 0.45)',
                    }}
                  >
                    <Sparkles style={{ width: 11, height: 11 }} />
                    交 AI 补全运动语义
                  </button>
                )}
              </div>
            </div>
          )}
          {!!assembly?.couplings?.length && (
            <div data-couplings="" style={{ display: 'grid', gap: 3, marginBottom: 6, fontSize: 11 }}>
              <small>同步联动 ({assembly.couplings.length})</small>
              {assembly.couplings.slice(0, 24).map((c, i) => {
                const jl = (idx?: number) =>
                  idx == null ? '?' : assembly.joints[idx]?.label || `#${idx}`
                const text = c.terms?.length
                  ? c.terms.map((t) => `${t.coef}·${jl(t.joint)}`).join(' + ') + ' = 常数'
                  : c.kind === 'phase'
                    ? `${jl(c.joint_b)} = ${jl(c.joint_a)} ${(c.phase ?? c.offset ?? 0) >= 0 ? '+' : ''}${c.phase ?? c.offset ?? 0}°`
                    : c.kind === 'planetary'
                      ? `行星轮系联动 ${c.label || ''}`
                      : `${jl(c.joint_b)} = ${c.ratio ?? 1} × ${jl(c.joint_a)}`
                return (
                  <div key={i} style={{ padding: '3px 6px', borderRadius: 4, background: 'var(--slot)' }}>
                    {c.label ? <b>{c.label}：</b> : null}
                    {text}
                  </div>
                )
              })}
              {assembly.couplings.length > 24 && <small>另有 {assembly.couplings.length - 24} 条</small>}
            </div>
          )}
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
              {activeJointIndex != null && onUpdateJointKind && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                  <span style={{ fontSize: 11, color: 'var(--muted)' }}>类型</span>
                  <select
                    data-joint-kind-select=""
                    aria-label="切换运动副类型"
                    disabled={disabled || updatingKind}
                    value={link.kind}
                    onChange={(e) => {
                      const nextKind = e.target.value
                      if (nextKind === link.kind) return
                      setUpdatingKind(true)
                      void onUpdateJointKind(activeJointIndex, nextKind)
                        .then((ok) => {
                          if (ok) {
                            setValue(0)
                            inspect({
                              ...active,
                              value: 0,
                              poses: undefined,
                              link: { ...link, kind: nextKind },
                            })
                          }
                        })
                        .finally(() => setUpdatingKind(false))
                    }}
                    style={{
                      flex: 1,
                      height: 24,
                      fontSize: 11,
                      borderRadius: 4,
                      padding: '0 6px',
                      background: 'var(--slot)',
                      color: 'inherit',
                      border: '1px solid var(--rule-strong)',
                    }}
                  >
                    <option value="rigid">固定副 (0 自由度)</option>
                    <option value="revolute">转动副 (1 自由度)</option>
                    <option value="slider">移动副 (1 自由度)</option>
                    <option value="cylindrical">圆柱副 (2 自由度)</option>
                    <option value="ball">球面副 (3 自由度)</option>
                    <option value="planar">平面副 (3 自由度)</option>
                  </select>
                </div>
              )}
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

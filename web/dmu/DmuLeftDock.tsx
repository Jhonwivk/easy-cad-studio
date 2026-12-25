/** Left 4-Tab DMU Dock: Assembly Tree, Mechanism Graph, 2D SVG Schematic & Study Analysis Tree. */
import { useMemo, useState, type ReactNode } from 'react'
import {
  Activity,
  AlertTriangle,
  Box,
  Boxes,
  ChevronsLeft,
  Download,
  Eye,
  EyeOff,
  GitBranch,
  History,
  Layers,
  Link2,
  LoaderCircle,
  Plus,
  RotateCcw,
  Scan,
  ShieldCheck,
  Sliders,
  Sparkles,
} from 'lucide-react'
import { JointIcon } from '../assembly/JointIcon'
import type { InferredAssembly } from '../assembly/dmuTypes'
import { DockResizer } from '../shared/PrecisionUI'
import { Tool } from '../shared/Tool'
import {
  ENGINEERING_LABELS,
  VALIDITY_LABELS,
  type DmuLeftTab,
  type MechanismJointEdge,
} from './types'
import type { DmuWorkspaceControl } from './useDmuWorkspace'

const JOINT_KIND_LABELS: Record<string, string> = {
  rigid: '固定副',
  revolute: '转动副',
  slider: '移动副',
  cylindrical: '圆柱副',
  ball: '球面副',
  planar: '平面副',
}

export function DmuLeftDock({
  project = '',
  dmu,
  leftW,
  setLeftW,
  resetLeftW,
  partLabel,
  assemblyTreeNode,
  hiddenCount,
  priorActive,
  hasPicks,
  partsCount,
  onShowAll,
  onIsolate,
  onCollapse,
  onFocusParts,
  onInferDmu,
  onConfirmRelations,
  onResetRelations,
  onAiInferRelations,
  onUpdateJointKind,
}: {
  project?: string
  dmu: DmuWorkspaceControl
  leftW: number
  setLeftW: (next: number) => void
  resetLeftW: () => void
  partLabel: (key: string) => string
  assemblyTreeNode: ReactNode
  hiddenCount: number
  priorActive: boolean
  hasPicks: boolean
  partsCount: number
  onShowAll: () => void
  onIsolate: () => void
  onCollapse: () => void
  onFocusParts: (keys: string[]) => void
  onInferDmu: () => Promise<InferredAssembly | null>
  onConfirmRelations: (payload: {
    grounded: string[]
    joints: InferredAssembly['joints']
    constraints: InferredAssembly['constraints']
  }) => Promise<boolean>
  onResetRelations: () => Promise<boolean>
  onAiInferRelations: (snap?: InferredAssembly | null) => void
  onUpdateJointKind: (index: number, kind: string) => Promise<boolean>
}) {
  const {
    leftTab,
    setLeftTab,
    mechanism,
    selectedStudy,
    runs,
    selectedRunId,
    runDetail,
    keepouts,
    inspectorTarget,
    setInspectorTarget,
    setRightTab,
    visibleEnvelopeIds,
    toggleEnvelopeVisibility,
    visibleTrajectoryIds,
    toggleTrajectoryVisibility,
  } = dmu

  const [inferring, setInferring] = useState(false)
  const [inferredSnap, setInferredSnap] = useState<InferredAssembly | null>(null)

  const schematicLayout = useMemo(() => {
    const groups = mechanism?.groups || []
    const interEdges = (mechanism?.joints || []).filter((j) => j.group_a && j.group_b && j.group_a !== j.group_b)
    const coords = new Map<string, { x: number; y: number }>()
    if (!groups.length) return { W: 236, H: 296, pillW: 112, coords }

    // BFS topological layers rooted at grounded cluster(s)
    const adj = new Map<string, Set<string>>()
    for (const g of groups) adj.set(g.id, new Set())
    for (const e of interEdges) {
      adj.get(e.group_a)?.add(e.group_b)
      adj.get(e.group_b)?.add(e.group_a)
    }

    const depth = new Map<string, number>()
    const queue: string[] = []
    const roots = groups.filter((g) => g.grounded)
    const seedRoots = roots.length ? roots : [groups[0]]
    for (const r of seedRoots) {
      depth.set(r.id, 0)
      queue.push(r.id)
    }
    while (queue.length) {
      const cur = queue.shift()!
      const d = depth.get(cur) || 0
      for (const nxt of adj.get(cur) || []) {
        if (!depth.has(nxt)) {
          depth.set(nxt, d + 1)
          queue.push(nxt)
        }
      }
    }
    let maxD = 0
    for (const d of depth.values()) maxD = Math.max(maxD, d)
    for (const g of groups) {
      if (!depth.has(g.id)) {
        maxD += 1
        depth.set(g.id, maxD)
      }
    }

    const layers = new Map<number, typeof groups>()
    for (const g of groups) {
      const d = depth.get(g.id) || 0
      const list = layers.get(d) || []
      list.push(g)
      layers.set(d, list)
    }
    const sortedDepths = Array.from(layers.keys()).sort((a, b) => a - b)
    // Wrap wide parallel layers (>2 nodes) into clean 2-column visual rows so SVG stays 1:1 legible inside the dock
    const MAX_PER_ROW = 2
    const visualRows: Array<typeof groups> = []
    for (const d of sortedDepths) {
      const row = layers.get(d)!
      for (let i = 0; i < row.length; i += MAX_PER_ROW) {
        visualRows.push(row.slice(i, i + MAX_PER_ROW))
      }
    }
    const maxCols = Math.max(1, ...visualRows.map((r) => r.length))
    const pillW = maxCols >= 2 ? 104 : 142
    const W = 236
    const rowStep = visualRows.length <= 2 ? 116 : visualRows.length <= 4 ? 74 : 56
    const padY = visualRows.length <= 2 ? 90 : 28
    const H = Math.max(296, (Math.max(1, visualRows.length) - 1) * rowStep + padY * 2)

    visualRows.forEach((row, rowIdx) => {
      const y =
        visualRows.length === 1
          ? H / 2
          : H - padY - (rowIdx / Math.max(1, visualRows.length - 1)) * (H - padY * 2)
      row.forEach((g, colIdx) => {
        const x = ((colIdx + 0.5) / row.length) * W
        coords.set(g.id, { x, y })
      })
    })
    return { W, H, pillW, coords }
  }, [mechanism])

  const openInspector = (target: typeof inspectorTarget) => {
    setInspectorTarget(target)
    setRightTab('properties')
  }

  const tabs: Array<{ id: DmuLeftTab; label: string }> = [
    { id: 'assembly', label: '装配' },
    { id: 'mechanism', label: '机构' },
    { id: 'schematic', label: '简图' },
    { id: 'analysis', label: '分析' },
  ]

  const renderJointRow = (j: MechanismJointEdge) => {
    const selected = inspectorTarget.kind === 'joint' && inspectorTarget.index === j.index
    return (
      <button
        key={j.index}
        type="button"
        className={'dmu-row' + (selected ? ' selected' : '')}
        onClick={() => {
          onFocusParts([j.a, j.b])
          openInspector({ kind: 'joint', index: j.index })
        }}
      >
        <JointIcon kind={j.kind} title={JOINT_KIND_LABELS[j.kind] || j.kind} />
        <span className="dmu-row-main">
          {j.label || `${partLabel(j.a)} ↔ ${partLabel(j.b)}`}
        </span>
        <span className="dmu-row-sub">
          {JOINT_KIND_LABELS[j.kind] || j.kind}
          {j.blocking ? ' · 阻滞' : ''}
        </span>
      </button>
    )
  }

  return (
    <aside className="dock" data-dmu-left-dock="">
      <div className="dock-inner">
        <div className="treehead" style={{ paddingRight: 4 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, fontWeight: 650 }}>
            <Boxes style={{ width: 14, height: 14, color: 'var(--accent)' }} />
            DMU 导航树
          </span>
          <Tool title="收起左侧面板" shortcut="Tab" onClick={onCollapse}>
            <ChevronsLeft />
          </Tool>
        </div>

        <div className="dmu-dock-tabs" role="tablist" aria-label="DMU 左侧视图切换">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={leftTab === t.id}
              data-dmu-left-tab={t.id}
              className={'dmu-dock-tab' + (leftTab === t.id ? ' on' : '')}
              onClick={() => setLeftTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {leftTab === 'assembly' && (
          <>
            <div className="rows">{assemblyTreeNode}</div>
            {keepouts.length > 0 && (
              <div style={{ padding: '6px 8px', borderTop: '1px solid var(--rule)' }}>
                <div className="dmu-sec-head">
                  <span>已挂载防撞禁区 ({keepouts.length})</span>
                </div>
                {keepouts.map((k) => (
                  <div key={k.key} className="dmu-row">
                    <Box style={{ width: 12, height: 12, color: 'var(--amber)' }} />
                    <span className="dmu-row-main">
                      {k.level} · {k.source_parts.map(partLabel).join('+')}
                    </span>
                    <span className="dmu-row-sub">+{k.safety_margin_mm}mm</span>
                  </div>
                ))}
              </div>
            )}
            <div className="treeFoot">
              <button type="button" onClick={onShowAll} disabled={!hiddenCount}>
                <Eye />
                全部显示
              </button>
              {partsCount > 1 && (
                <button type="button" onClick={onIsolate} disabled={!priorActive && !hasPicks}>
                  <Scan />
                  {priorActive ? '结束隔离' : '隔离所选'}
                </button>
              )}
            </div>
          </>
        )}

        {leftTab === 'mechanism' && (
          <div className="dmu-scroll" data-dmu-mechanism-tab="">
            {mechanism?.diagnosis && (
              <div className="dmu-sec">
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                  <span className={'dmu-pill ' + (mechanism.diagnosis.status === 'ok' ? 'pass' : 'warn')}>
                    DOF {mechanism.diagnosis.dof}
                  </span>
                  {mechanism.diagnosis.closed_loop && <span className="dmu-pill">闭环机构</span>}
                  {mechanism.diagnosis.over_constrained > 0 && (
                    <span className="dmu-pill warn">过约束 {mechanism.diagnosis.over_constrained}</span>
                  )}
                  <span className="dmu-pill">残差 {mechanism.diagnosis.zero_residual.toExponential(1)}mm</span>
                </div>
              </div>
            )}

            {/* Mechanism recognition actions */}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
              <button
                type="button"
                className="dmu-btn outlined"
                disabled={inferring || partsCount < 2}
                onClick={() => {
                  setInferring(true)
                  void onInferDmu()
                    .then((res) => {
                      if (res) setInferredSnap(res)
                    })
                    .finally(() => setInferring(false))
                }}
              >
                {inferring ? <LoaderCircle className="spin" style={{ width: 12, height: 12 }} /> : <Sparkles style={{ width: 12, height: 12 }} />}
                几何识别
              </button>
              <button
                type="button"
                className="dmu-btn outlined"
                disabled={partsCount < 2}
                onClick={() => onAiInferRelations(inferredSnap)}
              >
                AI 语义补全
              </button>
              {mechanism?.overridden && mechanism?.has_native_assembly && (
                <button
                  type="button"
                  className="dmu-btn outlined"
                  onClick={() => void onResetRelations().then((ok) => ok && void dmu.refresh())}
                >
                  <RotateCcw style={{ width: 11, height: 11 }} />
                  恢复原生
                </button>
              )}
            </div>

            {inferredSnap && (
              <div className="dmu-sec" style={{ padding: 7, border: '1px solid var(--accent)', borderRadius: 6 }}>
                <div className="dmu-sec-head">
                  <span>新识别 {inferredSnap.joints.length} 条候选</span>
                  <button
                    type="button"
                    className="dmu-btn run"
                    style={{ height: 22, padding: '0 7px' }}
                    onClick={() =>
                      void onConfirmRelations({
                        grounded: inferredSnap.grounded,
                        joints: inferredSnap.joints,
                        constraints: inferredSnap.constraints,
                      }).then((ok) => {
                        if (ok) {
                          setInferredSnap(null)
                          void dmu.refresh()
                        }
                      })
                    }
                  >
                    确认启用
                  </button>
                </div>
                {inferredSnap.joints.slice(0, 8).map((j, idx) => (
                  <div key={idx} className="dmu-row">
                    <JointIcon kind={j.kind} />
                    <span className="dmu-row-main">
                      {partLabel(j.a)} ↔ {partLabel(j.b)}
                    </span>
                    <span className="dmu-row-sub">{Math.round(j.confidence * 100)}%</span>
                  </div>
                ))}
              </div>
            )}

            {/* Pending confirmation queue */}
            {!!mechanism?.pending_queue?.length && (
              <div className="dmu-sec">
                <div className="dmu-sec-head" style={{ color: 'var(--amber)' }}>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <AlertTriangle style={{ width: 12, height: 12 }} />
                    待确认配合 ({mechanism.pending_queue.length})
                  </span>
                </div>
                {mechanism.pending_queue.map((j) => (
                  <div key={j.index} className="dmu-row" style={{ flexWrap: 'wrap' }}>
                    <span className="dmu-row-main">
                      {partLabel(j.a)} ↔ {partLabel(j.b)}
                    </span>
                    <select
                      className="dmu-select"
                      style={{ height: 22, fontSize: 11 }}
                      value={j.kind}
                      onChange={(e) =>
                        void onUpdateJointKind(j.index, e.target.value).then((ok) => ok && void dmu.refresh())
                      }
                    >
                      {Object.entries(JOINT_KIND_LABELS).map(([k, lbl]) => (
                        <option key={k} value={k}>
                          {lbl}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            )}

            {/* Rigid body clusters */}
            <div className="dmu-sec">
              <div className="dmu-sec-head">
                <span>刚体运动组 ({mechanism?.groups?.length || 0})</span>
              </div>
              {(mechanism?.groups || []).map((g) => (
                <button
                  key={g.id}
                  type="button"
                  className="dmu-row"
                  onClick={() => onFocusParts(g.members)}
                >
                  <Layers style={{ width: 12, height: 12, color: g.grounded ? 'var(--emerald)' : 'var(--accent)' }} />
                  <span className="dmu-row-main">
                    {g.label} {g.grounded ? '（机架）' : ''}
                  </span>
                  <span className="dmu-row-sub">{g.member_count} 件</span>
                </button>
              ))}
            </div>

            {/* Joints list: movable joints surfaced first for multi-DOF readability */}
            {(() => {
              const allJoints = mechanism?.joints || []
              const movableJoints = allJoints.filter((j) => j.kind !== 'rigid')
              const rigidJoints = allJoints.filter((j) => j.kind === 'rigid')
              return (
                <>
                  {movableJoints.length > 0 && (
                    <div className="dmu-sec">
                      <div className="dmu-sec-head">
                        <span>可动运动副 ({movableJoints.length})</span>
                      </div>
                      {movableJoints.map(renderJointRow)}
                    </div>
                  )}
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span>{movableJoints.length > 0 ? `固定连接 (${rigidJoints.length})` : `运动副 (${allJoints.length})`}</span>
                    </div>
                    {(movableJoints.length > 0 ? rigidJoints : allJoints).map(renderJointRow)}
                  </div>
                </>
              )
            })()}

            {/* Couplings & Closed Loops */}
            {!!mechanism?.couplings?.length && (
              <div className="dmu-sec">
                <div className="dmu-sec-head">
                  <span>联动耦合 ({mechanism.couplings.length})</span>
                </div>
                {mechanism.couplings.map((c, idx) => (
                  <div key={idx} className="dmu-row">
                    <Link2 style={{ width: 12, height: 12, color: '#a78bfa' }} />
                    <span className="dmu-row-main">{c.label || `${c.kind} J${c.joint_a}↔J${c.joint_b}`}</span>
                    <span className="dmu-row-sub">
                      {c.pitch_mm != null ? `P=${c.pitch_mm}` : c.ratio != null ? `i=${c.ratio}` : ''}
                    </span>
                  </div>
                ))}
              </div>
            )}
            {!!mechanism?.cycles?.length && (
              <div className="dmu-sec">
                <div className="dmu-sec-head">
                  <span>运动闭环 ({mechanism.cycles.length})</span>
                </div>
                {mechanism.cycles.map((cy) => (
                  <div key={cy.id} className="dmu-row">
                    <GitBranch style={{ width: 12, height: 12, color: 'var(--amber)' }} />
                    <span className="dmu-row-main">{cy.id}</span>
                    <span className="dmu-row-sub">{cy.joints.length} 副</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {leftTab === 'schematic' && (
          <div className="dmu-scroll" data-dmu-schematic-tab="">
            <div className="dmu-schematic-wrap">
              <svg
                className="dmu-schematic-svg"
                style={{ height: schematicLayout.H, minHeight: schematicLayout.H }}
                viewBox={`0 0 ${schematicLayout.W} ${schematicLayout.H}`}
                aria-label="机构运动拓扑简图"
              >
                {/* Joint edges (inter-group kinematic edges only; intra-group rigid members are already merged in nodes) */}
                {(() => {
                  const inter = (mechanism?.joints || []).filter((j) => j.group_a !== j.group_b)
                  const pairCounts = new Map<string, number>()
                  const pairSeen = new Map<string, number>()
                  for (const j of inter) {
                    const k = [j.group_a, j.group_b].sort().join('|')
                    pairCounts.set(k, (pairCounts.get(k) || 0) + 1)
                  }
                  return inter.map((j) => {
                    const p1 = schematicLayout.coords.get(j.group_a)
                    const p2 = schematicLayout.coords.get(j.group_b)
                    if (!p1 || !p2) return null
                    const pk = [j.group_a, j.group_b].sort().join('|')
                    const totalSame = pairCounts.get(pk) || 1
                    const occ = pairSeen.get(pk) || 0
                    pairSeen.set(pk, occ + 1)
                    const bend = totalSame > 1 ? (occ - (totalSame - 1) / 2) * 26 : 0
                    const dx = p2.x - p1.x
                    const dy = p2.y - p1.y
                    const dist = Math.max(1, Math.hypot(dx, dy))
                    const nx = -dy / dist
                    const ny = dx / dist
                    const cx = (p1.x + p2.x) / 2 + nx * bend
                    const cy = (p1.y + p2.y) / 2 + ny * bend
                    const mx = 0.25 * p1.x + 0.5 * cx + 0.25 * p2.x
                    const my = 0.25 * p1.y + 0.5 * cy + 0.25 * p2.y
                    const color =
                      j.blocking || j.source_kind === 'pending_confirmation'
                        ? '#f59e0b'
                        : j.kind === 'revolute'
                          ? '#38bdf8'
                          : j.kind === 'slider'
                            ? '#a78bfa'
                            : '#64748b'
                    return (
                      <g
                        key={j.index}
                        style={{ cursor: 'pointer' }}
                        onClick={() => {
                          onFocusParts([j.a, j.b])
                          openInspector({ kind: 'joint', index: j.index })
                        }}
                      >
                        <title>{`J${j.index} · ${j.label} (${partLabel(j.a)} ↔ ${partLabel(j.b)})`}</title>
                        {bend === 0 ? (
                          <line
                            x1={p1.x}
                            y1={p1.y}
                            x2={p2.x}
                            y2={p2.y}
                            stroke={color}
                            strokeWidth={j.kind === 'rigid' ? 1.4 : 2.4}
                            strokeDasharray={j.kind === 'rigid' ? '3,3' : undefined}
                          />
                        ) : (
                          <path
                            d={`M ${p1.x} ${p1.y} Q ${cx} ${cy} ${p2.x} ${p2.y}`}
                            fill="none"
                            stroke={color}
                            strokeWidth={j.kind === 'rigid' ? 1.4 : 2.4}
                            strokeDasharray={j.kind === 'rigid' ? '3,3' : undefined}
                          />
                        )}
                        <circle cx={mx} cy={my} r={8} fill="var(--elevated, #181c25)" stroke={color} strokeWidth={1.5} />
                        <text x={mx} y={my + 3} textAnchor="middle" fontSize="8.5" fill={color} fontWeight="700">
                          {j.kind === 'revolute' ? 'R' : j.kind === 'slider' ? 'P' : j.kind === 'rigid' ? 'F' : 'J'}
                        </text>
                      </g>
                    )
                  })
                })()}

                {/* Rigid group nodes */}
                {(mechanism?.groups || []).map((g) => {
                  const pt = schematicLayout.coords.get(g.id)
                  if (!pt) return null
                  const pw = schematicLayout.pillW
                  const shortName = partLabel(g.representative_part || g.leader)
                  const maxChars = pw >= 130 ? 11 : pw >= 100 ? 7 : 5
                  const trimmed = shortName.length > maxChars ? `${shortName.slice(0, maxChars - 1)}…` : shortName
                  const titleText = `${trimmed} (${g.member_count}件)`
                  return (
                    <g
                      key={g.id}
                      style={{ cursor: 'pointer' }}
                      onClick={() => onFocusParts(g.members)}
                    >
                      <title>{`${shortName} · 共 ${g.member_count} 件${g.grounded ? '（固定机架）' : ''}`}</title>
                      <rect
                        x={pt.x - pw / 2}
                        y={pt.y - 13}
                        width={pw}
                        height={26}
                        rx={g.grounded ? 4 : 13}
                        fill={g.grounded ? 'rgba(16,185,129,0.18)' : 'rgba(59,130,246,0.18)'}
                        stroke={g.grounded ? '#10b981' : '#3b82f6'}
                        strokeWidth={1.5}
                      />
                      <text
                        x={pt.x}
                        y={pt.y + 3.5}
                        textAnchor="middle"
                        fontSize="9.5"
                        fill="var(--ink, #eef1f6)"
                        fontWeight="600"
                      >
                        {titleText}
                      </text>
                    </g>
                  )
                })}
              </svg>
              <div className="dmu-schematic-legend">
                <span>R 转动副</span>
                <span>P 移动副</span>
                <span>F 固定副</span>
                <span style={{ color: '#10b981' }}>■ 机架</span>
                <span style={{ color: '#f59e0b' }}>● 待确认/阻滞</span>
              </div>
            </div>
          </div>
        )}

        {leftTab === 'analysis' && (
          <div className="dmu-scroll" data-dmu-analysis-tab="">
            {selectedStudy && (
              <>
                <div className="dmu-sec">
                  <div className="dmu-sec-head">
                    <span>当前算例配置</span>
                  </div>
                  <button
                    type="button"
                    className={'dmu-row' + (inspectorTarget.kind === 'study' ? ' selected' : '')}
                    onClick={() => openInspector({ kind: 'study' })}
                  >
                    <Sliders style={{ width: 12, height: 12, color: 'var(--accent)' }} />
                    <span className="dmu-row-main">{selectedStudy.name}</span>
                    <span className="dmu-row-sub">{selectedStudy.precision}</span>
                  </button>
                  <button
                    type="button"
                    className={'dmu-row' + (inspectorTarget.kind === 'locks' ? ' selected' : '')}
                    onClick={() => openInspector({ kind: 'locks' })}
                  >
                    <ShieldCheck style={{ width: 12, height: 12, color: 'var(--emerald)' }} />
                    <span className="dmu-row-main">设计锁定与护栏</span>
                    <span className="dmu-row-sub">
                      {selectedStudy.design_locks.locked_parts.length} 件锁
                    </span>
                  </button>
                </div>

                {/* Load Cases */}
                <div className="dmu-sec">
                  <div className="dmu-sec-head">
                    <span>运动工况 ({selectedStudy.cases.length})</span>
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 20, padding: '0 5px' }}
                      onClick={() => openInspector({ kind: 'case', id: '__new__' })}
                    >
                      <Plus style={{ width: 11, height: 11 }} />
                    </button>
                  </div>
                  {selectedStudy.cases.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      className={
                        'dmu-row' +
                        (inspectorTarget.kind === 'case' && inspectorTarget.id === c.id ? ' selected' : '')
                      }
                      style={{ opacity: c.enabled === false ? 0.5 : 1 }}
                      onClick={() => openInspector({ kind: 'case', id: c.id })}
                    >
                      <Activity style={{ width: 12, height: 12 }} />
                      <span className="dmu-row-main">{c.name}</span>
                      <span className="dmu-row-sub">
                        {c.enabled === false ? '停用' : c.kind === 'multi_grid' ? '2D' : '1D'}
                      </span>
                    </button>
                  ))}
                </div>

                {/* Sensors */}
                <div className="dmu-sec">
                  <div className="dmu-sec-head">
                    <span>测量传感器 ({selectedStudy.sensors.length})</span>
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 20, padding: '0 5px' }}
                      onClick={() => openInspector({ kind: 'sensor', id: '__new__' })}
                    >
                      <Plus style={{ width: 11, height: 11 }} />
                    </button>
                  </div>
                  {selectedStudy.sensors.map((s) => {
                    const isTraj = s.kind === 'point_trajectory'
                    const trajOn = visibleTrajectoryIds.includes(s.id)
                    return (
                      <div
                        key={s.id}
                        className={
                          'dmu-row' +
                          (inspectorTarget.kind === 'sensor' && inspectorTarget.id === s.id ? ' selected' : '')
                        }
                      >
                        <button
                          type="button"
                          className="dmu-row-main"
                          style={{ textAlign: 'left', justifyContent: 'flex-start' }}
                          onClick={() => openInspector({ kind: 'sensor', id: s.id })}
                        >
                          {s.name}
                        </button>
                        {isTraj && (
                          <button
                            type="button"
                            title={trajOn ? '隐藏三维轨迹线' : '显示三维轨迹线'}
                            onClick={() => toggleTrajectoryVisibility(s.id)}
                          >
                            {trajOn ? <Eye style={{ width: 12, height: 12, color: '#38bdf8' }} /> : <EyeOff style={{ width: 12, height: 12 }} />}
                          </button>
                        )}
                        <span className="dmu-row-sub">{s.unit}</span>
                      </div>
                    )
                  })}
                </div>

                {/* Engineering Rules */}
                <div className="dmu-sec">
                  <div className="dmu-sec-head">
                    <span>工程规则 ({selectedStudy.rules.length})</span>
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 20, padding: '0 5px' }}
                      onClick={() => openInspector({ kind: 'rule', id: '__new__' })}
                    >
                      <Plus style={{ width: 11, height: 11 }} />
                    </button>
                  </div>
                  {selectedStudy.rules.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      className={
                        'dmu-row' +
                        (inspectorTarget.kind === 'rule' && inspectorTarget.id === r.id ? ' selected' : '')
                      }
                      onClick={() => openInspector({ kind: 'rule', id: r.id })}
                    >
                      <span className="dmu-row-main">
                        {r.code} · {r.name}
                      </span>
                      <span className="dmu-row-sub">{r.min_val != null ? `≥${r.min_val}` : r.max_val != null ? `≤${r.max_val}` : ''}</span>
                    </button>
                  ))}
                </div>

                {/* Envelopes */}
                <div className="dmu-sec">
                  <div className="dmu-sec-head">
                    <span>运动包络 ({runDetail?.envelopes?.length || 0})</span>
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 20, padding: '0 5px' }}
                      onClick={() => openInspector({ kind: 'envelope' })}
                    >
                      <Plus style={{ width: 11, height: 11 }} />
                    </button>
                  </div>
                  {(runDetail?.envelopes || []).map((env) => {
                    const shown = visibleEnvelopeIds.includes(env.id)
                    const stepHref =
                      project && runDetail?.id && env.step_file
                        ? `/api/dmu/runs/artifact/${encodeURIComponent(project)}/${encodeURIComponent(runDetail.id)}/${encodeURIComponent(env.step_file)}`
                        : null
                    return (
                      <div key={env.id} className="dmu-row">
                        <button
                          type="button"
                          title={shown ? '隐藏包络体' : '三维显示包络体'}
                          onClick={() => toggleEnvelopeVisibility(env.id)}
                        >
                          {shown ? <Eye style={{ width: 12, height: 12, color: '#38bdf8' }} /> : <EyeOff style={{ width: 12, height: 12 }} />}
                        </button>
                        <span className="dmu-row-main">
                          {env.level} · {env.source_parts.map(partLabel).join('+')}
                        </span>
                        <span className="dmu-row-sub">+{env.safety_margin_mm}mm</span>
                        {stepHref && (
                          <a
                            href={stepHref}
                            download={env.step_file || 'envelope.step'}
                            title="导出 L3 运动包络 STEP 实体"
                            className="dmu-btn outlined"
                            style={{ height: 20, padding: '0 5px', fontSize: 10, textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                          >
                            <Download style={{ width: 10, height: 10 }} />
                            STEP
                          </a>
                        )}
                      </div>
                    )
                  })}
                </div>
              </>
            )}

            {/* Immutable Run History */}
            <div className="dmu-sec">
              <div className="dmu-sec-head">
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <History style={{ width: 12, height: 12 }} />
                  计算历史 ({runs.length})
                </span>
              </div>
              {runs.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  className={'dmu-row' + (r.id === selectedRunId ? ' selected' : '')}
                  onClick={() => {
                    void dmu.selectRun(r.id)
                    setRightTab('results')
                  }}
                >
                  <span className="dmu-row-main">
                    {r.seq_label} · {r.study_name}
                  </span>
                  <span className={'dmu-pill ' + r.engineering_status}>
                    {ENGINEERING_LABELS[r.engineering_status]}
                  </span>
                  {r.validity_status !== 'valid' && (
                    <span className={'dmu-pill ' + r.validity_status}>
                      {VALIDITY_LABELS[r.validity_status].slice(0, 4)}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
      <DockResizer side="right" width={leftW} onResize={setLeftW} onReset={resetLeftW} />
    </aside>
  )
}

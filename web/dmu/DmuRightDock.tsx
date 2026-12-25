/** Right 3-Tab DMU Dock: Contextual Properties Inspector, Engineering Results & Comparison, Persistent AI Copilot. */
import { useEffect, useState, type ReactNode } from 'react'
import {
  AlertTriangle,
  Box,
  Crosshair,
  Download,
  Eye,
  GitCompareArrows,
  LoaderCircle,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
} from 'lucide-react'
import { DockResizer } from '../shared/PrecisionUI'
import type { Hit, Part, Point } from '../shared/types'
import {
  ENGINEERING_LABELS,
  RULE_KIND_LABELS,
  SENSOR_KIND_LABELS,
  VALIDITY_LABELS,
  type AnalysisMode,
  type DmuIssueRecord,
  type DmuLoadCase,
  type DmuRightTab,
  type DmuRule,
  type DmuSensor,
  type DynamicsLevel,
  type PrecisionTier,
  type RuleKind,
  type SensorKind,
} from './types'
import { formatDriverPose, type DmuWorkspaceControl } from './useDmuWorkspace'

const JOINT_KIND_LABELS: Record<string, string> = {
  rigid: '固定副',
  revolute: '转动副',
  slider: '移动副',
  cylindrical: '圆柱副',
  ball: '球面副',
  planar: '平面副',
}

export function DmuRightDock({
  project,
  dmu,
  parts,
  picks,
  partLabel,
  rightW,
  setRightW,
  resetRightW,
  aiHost,
  onFocusParts,
  onUpdateJointKind,
  onSendQuickPrompt,
}: {
  project: string
  dmu: DmuWorkspaceControl
  parts: Part[]
  picks: Hit[]
  partLabel: (key: string) => string
  rightW: number
  setRightW: (next: number) => void
  resetRightW: () => void
  aiHost: ReactNode
  onFocusParts: (keys: string[]) => void
  onUpdateJointKind: (index: number, kind: string) => Promise<boolean>
  onSendQuickPrompt: (text: string, focusParts?: string[]) => void
}) {
  const {
    rightTab,
    setRightTab,
    inspectorTarget,
    selectedStudy,
    mechanism,
    runs,
    runDetail,
    activeCase,
    activeFrameIndex,
    currentFrame,
    selectedIssue,
    setSelectedIssue,
    comparison,
    comparing,
    generatingEnvelope,
    checkingTool,
    toolAccessResult,
    visibleDfa,
    setVisibleDfa,
  } = dmu

  // Study form local draft
  const [studyName, setStudyName] = useState('')
  const [studyDesc, setStudyDesc] = useState('')
  const [studyPrec, setStudyPrec] = useState<PrecisionTier>('standard')
  const [studyMode, setStudyMode] = useState<AnalysisMode>('hard_stop')
  const [studyDyn, setStudyDyn] = useState<DynamicsLevel>('kinematic')
  const [studyStaticClash, setStudyStaticClash] = useState(true)
  const [studyIncEnv, setStudyIncEnv] = useState(false)
  const [studyIncDfa, setStudyIncDfa] = useState(false)
  const [studyRpm, setStudyRpm] = useState(0)

  // Sensor form local draft
  const [senName, setSenName] = useState('最小动态间隙')
  const [senKind, setSenKind] = useState<SensorKind>('min_dynamic_gap')
  const [senPartA, setSenPartA] = useState('')
  const [senPartB, setSenPartB] = useState('')
  const [senPointA, setSenPointA] = useState('0,0,0')
  const [senPointB, setSenPointB] = useState('0,0,0')
  const [senExpr, setSenExpr] = useState('')
  const [senUnit, setSenUnit] = useState('mm')

  // Rule form local draft
  const [ruleCode, setRuleCode] = useState('CLR-001')
  const [ruleName, setRuleName] = useState('动态最小间隙要求')
  const [ruleKind, setRuleKind] = useState<RuleKind>('min_clearance')
  const [rulePartA, setRulePartA] = useState('')
  const [rulePartB, setRulePartB] = useState('')
  const [ruleMin, setRuleMin] = useState('2.0')
  const [ruleMax, setRuleMax] = useState('')

  // LoadCase form local draft
  const [caseName, setCaseName] = useState('双轴组合工况')
  const [caseKind, setCaseKind] = useState<DmuLoadCase['kind']>('single_sweep')
  const [caseDrivers, setCaseDrivers] = useState<number[]>([])
  const [caseGridSteps, setCaseGridSteps] = useState(7)
  const [caseEnabled, setCaseEnabled] = useState(true)

  // Envelope form
  const [envLevel, setEnvLevel] = useState<'L1' | 'L2' | 'L3'>('L3')
  const [envParts, setEnvParts] = useState<string[]>([])
  const [envMargin, setEnvMargin] = useState(2.0)
  const [envKeepout, setEnvKeepout] = useState(false)

  // Tool access form
  const [toolPart, setToolPart] = useState('')
  const [toolKind, setToolKind] = useState<'wrench_sector' | 'socket'>('wrench_sector')
  const [toolOrigin, setToolOrigin] = useState('0,0,0')
  const [toolAxis, setToolAxis] = useState('0,0,1')
  const [toolRadius, setToolRadius] = useState(14)
  const [toolLength, setToolLength] = useState(95)
  const [toolSweep, setToolSweep] = useState(60)

  // Compare selectors
  const [cmpBase, setCmpBase] = useState('')
  const [cmpTarget, setCmpTarget] = useState('')

  // Joint driver range draft
  const [drvLo, setDrvLo] = useState('-30')
  const [drvHi, setDrvHi] = useState('30')
  const [drvSteps, setDrvSteps] = useState('25')

  useEffect(() => {
    if (!selectedStudy) return
    setStudyName(selectedStudy.name)
    setStudyDesc(selectedStudy.description || '')
    setStudyPrec(selectedStudy.precision)
    setStudyMode(selectedStudy.analysis_mode)
    setStudyDyn(selectedStudy.dynamics_level)
    setStudyStaticClash(selectedStudy.include_static_clash)
    setStudyIncEnv(selectedStudy.include_envelope)
    setStudyIncDfa(selectedStudy.include_disassembly)
    setStudyRpm(selectedStudy.rpm || 0)
  }, [selectedStudy?.id, selectedStudy?.study_revision])

  useEffect(() => {
    if (runs.length >= 2) {
      setCmpTarget((prev) => prev || runs[0].id)
      setCmpBase((prev) => prev || runs[1].id)
    }
  }, [runs])

  useEffect(() => {
    const firstKey = parts[0]?.key || ''
    const secondKey = parts[1]?.key || firstKey
    if (!senPartA && firstKey) setSenPartA(firstKey)
    if (!senPartB && secondKey) setSenPartB(secondKey)
    if (!toolPart && firstKey) setToolPart(firstKey)
    if (!envParts.length && firstKey) setEnvParts([firstKey])
  }, [parts])

  useEffect(() => {
    if (inspectorTarget.kind === 'joint' && selectedStudy) {
      const drv = selectedStudy.drivers.find((d) => d.joint === inspectorTarget.index)
      const j = mechanism?.joints?.find((x) => x.index === inspectorTarget.index)
      const rng = drv?.range || j?.limits || (j?.kind === 'slider' ? [-25, 25] : [-45, 45])
      setDrvLo(String(rng[0]))
      setDrvHi(String(rng[1]))
      setDrvSteps(String(drv?.steps || 25))
    }
    if (inspectorTarget.kind === 'sensor' && selectedStudy && inspectorTarget.id && inspectorTarget.id !== '__new__') {
      const s = selectedStudy.sensors.find((x) => x.id === inspectorTarget.id)
      if (s) {
        setSenName(s.name)
        setSenKind(s.kind)
        setSenPartA(s.part_a || '')
        setSenPartB(s.part_b || '')
        setSenPointA((s.point_a || [0, 0, 0]).join(','))
        setSenPointB((s.point_b || [0, 0, 0]).join(','))
        setSenExpr(s.expression || '')
        setSenUnit(s.unit || 'mm')
      }
    }
    if (inspectorTarget.kind === 'rule' && selectedStudy && inspectorTarget.id && inspectorTarget.id !== '__new__') {
      const r = selectedStudy.rules.find((x) => x.id === inspectorTarget.id)
      if (r) {
        setRuleCode(r.code)
        setRuleName(r.name)
        setRuleKind(r.kind)
        setRulePartA(r.part_a || '')
        setRulePartB(r.part_b || '')
        setRuleMin(r.min_val != null ? String(r.min_val) : '')
        setRuleMax(r.max_val != null ? String(r.max_val) : '')
      }
    }
    if (inspectorTarget.kind === 'case' && selectedStudy) {
      if (inspectorTarget.id === '__new__') {
        const movable = (mechanism?.joints || [])
          .filter((j) => j.kind === 'revolute' || j.kind === 'slider')
          .map((j) => j.index)
        setCaseName(`工况 ${selectedStudy.cases.length + 1}`)
        setCaseKind(movable.length >= 2 ? 'multi_grid' : 'single_sweep')
        setCaseDrivers(movable.slice(0, 2))
        setCaseGridSteps(7)
        setCaseEnabled(true)
      } else {
        const c = selectedStudy.cases.find((x) => x.id === inspectorTarget.id)
        if (c) {
          setCaseName(c.name)
          setCaseKind(c.kind)
          setCaseDrivers(c.drivers)
          setCaseGridSteps(c.grid_steps || 7)
          setCaseEnabled(c.enabled !== false)
        }
      }
    }
  }, [inspectorTarget, selectedStudy?.id, selectedStudy?.study_revision, mechanism])

  const formatPartText = (raw: string) => {
    let out = raw.replace(/\{([^{}]+)\}/g, (match, inner: string) => {
      // Prettify Python/JSON driver pose dicts like `{'2': -69.32277}` into `转动副=-69.32°`
      const pairs = [...inner.matchAll(/['"](\d+)['"]\s*:\s*(-?\d+(?:\.\d+)?)/g)]
      if (!pairs.length) return match
      return pairs
        .map(([, idxStr, numStr]) => {
          const j = mechanism?.joints?.find((x) => String(x.index) === idxStr)
          const rawLbl = j?.label ? j.label.replace(/\s*[（(].*$/, '').trim() || j.label : `J${idxStr}`
          const lbl = rawLbl.slice(0, 12)
          const unit = j?.kind === 'slider' ? ' mm' : '°'
          return `${lbl}=${Number(numStr).toFixed(2)}${unit}`
        })
        .join(', ')
    })
    // Trim excessive 5-6 decimal noise in mm³ / mm readouts
    out = out.replace(/(\d+\.\d{3,})\s*(mm³|mm3|mm)/g, (_, num: string, u: string) => `${Number(num).toFixed(2)} ${u}`)
    return out.replace(/\b([A-Za-z][A-Za-z0-9_-]{1,40})\b/g, (tok) => {
      const matched = parts.find((p) => p.key === tok)
      return matched ? matched.label : tok
    })
  }

  const parseVec3 = (raw: string, fallback: Point): Point => {
    const nums = raw.split(',').map((s) => Number(s.trim()))
    if (nums.length === 3 && nums.every((n) => Number.isFinite(n))) {
      return [nums[0], nums[1], nums[2]]
    }
    return fallback
  }

  const jumpToIssue = (iss: DmuIssueRecord) => {
    setSelectedIssue(iss)
    if (iss.parts.length) onFocusParts(iss.parts)
    if (iss.case_id && runDetail) {
      const targetCase = runDetail.cases.find((c) => c.case_id === iss.case_id)
      let fIdx = 0
      if (targetCase?.spectrum?.length && Object.keys(iss.at_pose || {}).length) {
        let bestErr = Infinity
        targetCase.spectrum.forEach((f, i) => {
          let err = 0
          for (const [k, v] of Object.entries(iss.at_pose)) {
            err += Math.abs((f.drivers[k] ?? 0) - v)
          }
          if (err < bestErr) {
            bestErr = err
            fIdx = i
          }
        })
      }
      dmu.selectCase(iss.case_id, fIdx)
    }
  }

  const sendIssueToAi = (iss: DmuIssueRecord) => {
    jumpToIssue(iss)
    setRightTab('ai')
    const poseTxt = formatDriverPose(iss.at_pose)
    const msg =
      `请在遵守当前 DMU 设计锁定护栏的前提下，修复问题 [${iss.rule_code}]：${iss.summary}` +
      `（涉及零件：${iss.parts.map(partLabel).join('、')}，姿态：${poseTxt}）。` +
      (iss.recommendation ? `建议方向：${iss.recommendation}。` : '') +
      `修改后请运行同一 DMU 算例复验并与 ${runDetail?.seq_label || '基线记录'} 对比确认问题已闭环且无新增干涉。`
    onSendQuickPrompt(msg, iss.parts)
  }

  const artifactUrl = (filename?: string) =>
    runDetail?.id && filename
      ? `/api/dmu/runs/artifact/${encodeURIComponent(project)}/${encodeURIComponent(runDetail.id)}/${encodeURIComponent(filename)}`
      : null

  const tabs: Array<{ id: DmuRightTab; label: string }> = [
    { id: 'properties', label: '属性配置' },
    { id: 'results', label: '结果与对比' },
    { id: 'ai', label: 'AI 副驾' },
  ]

  return (
    <aside className="dmu-right-shell chrome-bar" data-dmu-right-dock="">
      <DockResizer side="left" width={rightW} onResize={setRightW} onReset={resetRightW} />
      <div className="dmu-right-inner">
        <div className="dmu-dock-tabs three" role="tablist" aria-label="DMU 右侧面板切换">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={rightTab === t.id}
              data-dmu-right-tab={t.id}
              className={'dmu-dock-tab' + (rightTab === t.id ? ' on' : '')}
              onClick={() => setRightTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* TAB 1: CONTEXTUAL PROPERTIES INSPECTOR */}
        {rightTab === 'properties' && (
          <div className="dmu-scroll" data-dmu-properties-tab="">
            {inspectorTarget.kind === 'study' && selectedStudy && (
              <form
                className="dmu-form"
                onSubmit={(e) => {
                  e.preventDefault()
                  void dmu.updateStudy(selectedStudy.id, {
                    name: studyName.trim() || selectedStudy.name,
                    description: studyDesc.trim(),
                    precision: studyPrec,
                    analysis_mode: studyMode,
                    dynamics_level: studyDyn,
                    include_static_clash: studyStaticClash,
                    include_envelope: studyIncEnv,
                    include_disassembly: studyIncDfa,
                    rpm: studyRpm,
                  })
                }}
              >
                <div className="dmu-sec-head">
                  <span>算例参数 (r{selectedStudy.study_revision})</span>
                  {dmu.studies.length > 1 && (
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 22 }}
                      onClick={() => void dmu.deleteStudy(selectedStudy.id)}
                    >
                      <Trash2 style={{ width: 11, height: 11 }} />
                    </button>
                  )}
                </div>
                <label className="dmu-field">
                  <span>算例名称</span>
                  <input type="text" value={studyName} onChange={(e) => setStudyName(e.target.value)} />
                </label>
                <label className="dmu-field">
                  <span>工程说明</span>
                  <textarea value={studyDesc} onChange={(e) => setStudyDesc(e.target.value)} />
                </label>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>精度档位</span>
                    <select value={studyPrec} onChange={(e) => setStudyPrec(e.target.value as PrecisionTier)}>
                      <option value="fast">Fast 快速</option>
                      <option value="standard">Standard 标准</option>
                      <option value="exact">Exact 精确防漏</option>
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>分析模式</span>
                    <select value={studyMode} onChange={(e) => setStudyMode(e.target.value as AnalysisMode)}>
                      <option value="hard_stop">物理撞停</option>
                      <option value="full_path">全程穿刺</option>
                      <option value="extrema_search">极值搜索</option>
                    </select>
                  </label>
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>动力学层级</span>
                    <select value={studyDyn} onChange={(e) => setStudyDyn(e.target.value as DynamicsLevel)}>
                      <option value="kinematic">纯运动学</option>
                      <option value="quasi_static">准静态载荷</option>
                      <option value="rigid_dynamic">Exudyn 刚体动力学</option>
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>驱动转速 (RPM)</span>
                    <input type="number" value={studyRpm} onChange={(e) => setStudyRpm(Number(e.target.value))} />
                  </label>
                </div>
                <label className="dmu-check-row">
                  <span>包含零位静态干涉分类</span>
                  <input type="checkbox" checked={studyStaticClash} onChange={(e) => setStudyStaticClash(e.target.checked)} />
                </label>
                <label className="dmu-check-row">
                  <span>计算结束自动生成运动包络</span>
                  <input type="checkbox" checked={studyIncEnv} onChange={(e) => setStudyIncEnv(e.target.checked)} />
                </label>
                <label className="dmu-check-row">
                  <span>包含 DFA 多步可拆装通道核验</span>
                  <input type="checkbox" checked={studyIncDfa} onChange={(e) => setStudyIncDfa(e.target.checked)} />
                </label>
                <button type="submit" className="dmu-btn run">
                  保存算例配置
                </button>
              </form>
            )}

            {inspectorTarget.kind === 'locks' && selectedStudy && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span>设计锁定与防作弊护栏</span>
                </div>
                <label className="dmu-check-row">
                  <span>禁止复验缩减运动行程</span>
                  <input
                    type="checkbox"
                    checked={selectedStudy.design_locks.lock_driver_limits}
                    onChange={(e) =>
                      void dmu.updateStudy(selectedStudy.id, {
                        design_locks: { ...selectedStudy.design_locks, lock_driver_limits: e.target.checked },
                      })
                    }
                  />
                </label>
                <label className="dmu-check-row">
                  <span>禁止复验放宽工程规则门槛</span>
                  <input
                    type="checkbox"
                    checked={selectedStudy.design_locks.lock_rules}
                    onChange={(e) =>
                      void dmu.updateStudy(selectedStudy.id, {
                        design_locks: { ...selectedStudy.design_locks, lock_rules: e.target.checked },
                      })
                    }
                  />
                </label>
                <div className="dmu-sec-head">
                  <span>锁定保护零件（修改即告警）</span>
                </div>
                {parts.map((p) => {
                  const locked = selectedStudy.design_locks.locked_parts.includes(p.key)
                  return (
                    <label key={p.key} className="dmu-check-row">
                      <span>{p.label}</span>
                      <input
                        type="checkbox"
                        checked={locked}
                        onChange={(e) => {
                          const next = e.target.checked
                            ? [...selectedStudy.design_locks.locked_parts, p.key]
                            : selectedStudy.design_locks.locked_parts.filter((k) => k !== p.key)
                          void dmu.updateStudy(selectedStudy.id, {
                            design_locks: { ...selectedStudy.design_locks, locked_parts: next },
                          })
                        }}
                      />
                    </label>
                  )
                })}
              </div>
            )}

            {inspectorTarget.kind === 'joint' && selectedStudy && (() => {
              const joint = mechanism?.joints?.find((j) => j.index === inspectorTarget.index)
              if (!joint) return <p style={{ color: 'var(--muted)' }}>未找到指定运动副。</p>
              return (
                <div className="dmu-form">
                  <div className="dmu-sec-head">
                    <span>运动副 #{joint.index} · {joint.label}</span>
                  </div>
                  <div style={{ fontSize: 11.5 }}>
                    {partLabel(joint.a)} ↔ {partLabel(joint.b)}
                  </div>
                  <label className="dmu-field">
                    <span>运动副类型</span>
                    <select
                      value={joint.kind}
                      onChange={(e) =>
                        void onUpdateJointKind(joint.index, e.target.value).then((ok) => ok && void dmu.refresh())
                      }
                    >
                      {Object.entries(JOINT_KIND_LABELS).map(([k, lbl]) => (
                        <option key={k} value={k}>
                          {lbl}
                        </option>
                      ))}
                    </select>
                  </label>
                  {(joint.kind === 'revolute' || joint.kind === 'slider') && (
                    <>
                      <div className="dmu-grid-3">
                        <label className="dmu-field">
                          <span>下限</span>
                          <input type="number" value={drvLo} onChange={(e) => setDrvLo(e.target.value)} />
                        </label>
                        <label className="dmu-field">
                          <span>上限</span>
                          <input type="number" value={drvHi} onChange={(e) => setDrvHi(e.target.value)} />
                        </label>
                        <label className="dmu-field">
                          <span>采样帧</span>
                          <input type="number" value={drvSteps} onChange={(e) => setDrvSteps(e.target.value)} />
                        </label>
                      </div>
                      <button
                        type="button"
                        className="dmu-btn run"
                        onClick={() => {
                          const lo = Number(drvLo)
                          const hi = Number(drvHi)
                          const st = Math.max(3, Math.round(Number(drvSteps) || 25))
                          if (!Number.isFinite(lo) || !Number.isFinite(hi)) return
                          const others = selectedStudy.drivers.filter((d) => d.joint !== joint.index)
                          const nextDrivers = [
                            ...others,
                            { joint: joint.index, label: joint.label, range: [lo, hi], steps: st },
                          ]
                          const jKey = String(joint.index)
                          const unitSym = joint.kind === 'revolute' ? '°' : 'mm'
                          const hasCase = selectedStudy.cases.some((c) => c.drivers.includes(joint.index))
                          const nextCases = hasCase
                            ? selectedStudy.cases.map((c) => {
                                if (!c.drivers.includes(joint.index)) return c
                                const updatedRanges = {
                                  ...(c.ranges || {}),
                                  [jKey]: [lo, hi] as [number, number],
                                }
                                const updatedName =
                                  c.kind === 'single_sweep' && c.drivers.length === 1
                                    ? `${joint.label || `运动副 #${joint.index}`} 全行程扫掠 (${lo}~${hi}${unitSym})`
                                    : c.name
                                return { ...c, name: updatedName, ranges: updatedRanges }
                              })
                            : [
                                ...selectedStudy.cases,
                                {
                                  id: `case_j${joint.index}`,
                                  name: `${joint.label || `运动副 #${joint.index}`} 全行程扫掠 (${lo}~${hi}${unitSym})`,
                                  kind: 'single_sweep' as const,
                                  drivers: [joint.index],
                                  ranges: { [jKey]: [lo, hi] as [number, number] },
                                  grid_steps: 7,
                                  adaptive_refine: true,
                                  enabled: true,
                                },
                              ]
                          void dmu.updateStudy(selectedStudy.id, { drivers: nextDrivers, cases: nextCases })
                        }}
                      >
                        更新驱动行程
                      </button>
                    </>
                  )}
                </div>
              )
            })()}

            {inspectorTarget.kind === 'case' && selectedStudy && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span>{inspectorTarget.id === '__new__' ? '新建运动工况' : '编辑运动工况'}</span>
                  {inspectorTarget.id && inspectorTarget.id !== '__new__' && selectedStudy.cases.length > 1 && (
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      title="删除此工况"
                      style={{ height: 22 }}
                      onClick={() => {
                        const next = selectedStudy.cases.filter((c) => c.id !== inspectorTarget.id)
                        void dmu.updateStudy(selectedStudy.id, { cases: next })
                        dmu.setInspectorTarget({ kind: 'study' })
                      }}
                    >
                      <Trash2 style={{ width: 11, height: 11 }} />
                    </button>
                  )}
                </div>
                <label className="dmu-field">
                  <span>工况名称</span>
                  <input type="text" value={caseName} onChange={(e) => setCaseName(e.target.value)} />
                </label>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>工况类型</span>
                    <select value={caseKind} onChange={(e) => setCaseKind(e.target.value as DmuLoadCase['kind'])}>
                      <option value="single_sweep">单轴扫掠 (1D)</option>
                      <option value="multi_grid">多自由度参数网格 (2D)</option>
                      <option value="discrete_pose">离散关键位姿</option>
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>每轴网格点</span>
                    <input
                      type="number"
                      min={2}
                      max={31}
                      value={caseGridSteps}
                      onChange={(e) => setCaseGridSteps(Number(e.target.value))}
                    />
                  </label>
                </div>
                <label className="dmu-check-row">
                  <span>启用此工况参与算例计算</span>
                  <input type="checkbox" checked={caseEnabled} onChange={(e) => setCaseEnabled(e.target.checked)} />
                </label>
                <div className="dmu-sec-head">
                  <span>参与驱动副</span>
                </div>
                {(mechanism?.joints || [])
                  .filter((j) => j.kind === 'revolute' || j.kind === 'slider')
                  .map((j) => {
                    const checked = caseDrivers.includes(j.index)
                    return (
                      <label key={j.index} className="dmu-check-row">
                        <span>
                          J{j.index} · {j.label}
                        </span>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            setCaseDrivers((prev) =>
                              e.target.checked ? [...prev, j.index] : prev.filter((x) => x !== j.index),
                            )
                          }}
                        />
                      </label>
                    )
                  })}
                <button
                  type="button"
                  className="dmu-btn run"
                  onClick={() => {
                    const isNew = inspectorTarget.id === '__new__'
                    const cid = isNew ? `case_${Date.now().toString(36)}` : inspectorTarget.id
                    const existing = selectedStudy.cases.find((c) => c.id === cid)
                    const newCase: DmuLoadCase = {
                      ...(existing || {}),
                      id: cid,
                      name: caseName.trim() || '新建工况',
                      kind: caseKind,
                      drivers: caseDrivers.length ? caseDrivers : [0],
                      grid_steps: Math.max(2, caseGridSteps),
                      adaptive_refine: existing?.adaptive_refine ?? true,
                      enabled: caseEnabled,
                    }
                    const next = existing
                      ? selectedStudy.cases.map((c) => (c.id === cid ? newCase : c))
                      : [...selectedStudy.cases, newCase]
                    void dmu.updateStudy(selectedStudy.id, { cases: next })
                  }}
                >
                  保存工况
                </button>
              </div>
            )}

            {inspectorTarget.kind === 'sensor' && selectedStudy && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span>{inspectorTarget.id === '__new__' ? '新增动态传感器' : '编辑动态传感器'}</span>
                  {inspectorTarget.id && inspectorTarget.id !== '__new__' && (
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 22 }}
                      onClick={() => {
                        const next = selectedStudy.sensors.filter((s) => s.id !== inspectorTarget.id)
                        void dmu.updateStudy(selectedStudy.id, { sensors: next })
                        dmu.setInspectorTarget({ kind: 'study' })
                      }}
                    >
                      <Trash2 style={{ width: 11, height: 11 }} />
                    </button>
                  )}
                </div>
                <label className="dmu-field">
                  <span>传感器名称</span>
                  <input type="text" value={senName} onChange={(e) => setSenName(e.target.value)} />
                </label>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>测量类型</span>
                    <select
                      value={senKind}
                      onChange={(e) => {
                        const nextKind = e.target.value as SensorKind
                        setSenKind(nextKind)
                        const defaultNames = new Set(['最小动态间隙', ...Object.values(SENSOR_KIND_LABELS)])
                        if (inspectorTarget.kind === 'sensor' && inspectorTarget.id === '__new__' && defaultNames.has(senName)) {
                          setSenName(SENSOR_KIND_LABELS[nextKind] || senName)
                        }
                        if (nextKind === 'axis_angle' || nextKind === 'relative_rotation') setSenUnit('deg')
                        else if (nextKind !== 'expression') setSenUnit('mm')
                      }}
                    >
                      {Object.entries(SENSOR_KIND_LABELS).map(([k, lbl]) => (
                        <option key={k} value={k}>
                          {lbl}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>单位</span>
                    <input type="text" value={senUnit} onChange={(e) => setSenUnit(e.target.value)} />
                  </label>
                </div>
                {senKind === 'expression' ? (
                  <label className="dmu-field">
                    <span>表达式（引用已有传感器 id，如 sen_gap - 2.0）</span>
                    <input type="text" value={senExpr} onChange={(e) => setSenExpr(e.target.value)} />
                  </label>
                ) : (
                  <>
                    <div className="dmu-grid-2">
                      <label className="dmu-field">
                        <span>零件 A</span>
                        <select value={senPartA} onChange={(e) => setSenPartA(e.target.value)}>
                          {parts.map((p) => (
                            <option key={p.key} value={p.key}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="dmu-field">
                        <span>零件 B</span>
                        <select value={senPartB} onChange={(e) => setSenPartB(e.target.value)}>
                          <option value="">（单件/基准）</option>
                          {parts.map((p) => (
                            <option key={p.key} value={p.key}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    {(senKind === 'point_distance' || senKind === 'point_trajectory') && (
                      <div className="dmu-grid-2">
                        <label className="dmu-field">
                          <span>A 点坐标 (x,y,z)</span>
                          <input type="text" value={senPointA} onChange={(e) => setSenPointA(e.target.value)} />
                        </label>
                        {senKind === 'point_distance' && (
                          <label className="dmu-field">
                            <span>B 点坐标 (x,y,z)</span>
                            <input type="text" value={senPointB} onChange={(e) => setSenPointB(e.target.value)} />
                          </label>
                        )}
                      </div>
                    )}
                  </>
                )}
                <button
                  type="button"
                  className="dmu-btn run"
                  onClick={() => {
                    const sid =
                      !inspectorTarget.id || inspectorTarget.id === '__new__'
                        ? `sen_${Date.now().toString(36)}`
                        : inspectorTarget.id
                    const nextSensor: DmuSensor = {
                      id: sid,
                      name: senName.trim() || '传感器',
                      kind: senKind,
                      part_a: senKind === 'expression' ? null : senPartA || null,
                      part_b: senKind === 'expression' ? null : senPartB || null,
                      point_a:
                        senKind === 'point_distance' || senKind === 'point_trajectory'
                          ? parseVec3(senPointA, [0, 0, 0])
                          : null,
                      point_b: senKind === 'point_distance' ? parseVec3(senPointB, [0, 0, 0]) : null,
                      expression: senKind === 'expression' ? senExpr.trim() : null,
                      unit: senUnit.trim() || 'mm',
                      enabled: true,
                    }
                    const next = [...selectedStudy.sensors.filter((s) => s.id !== sid), nextSensor]
                    void dmu.updateStudy(selectedStudy.id, { sensors: next })
                  }}
                >
                  保存传感器
                </button>
              </div>
            )}

            {inspectorTarget.kind === 'rule' && selectedStudy && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span>{inspectorTarget.id === '__new__' ? '新增工程判定规则' : '编辑工程规则'}</span>
                  {inspectorTarget.id && inspectorTarget.id !== '__new__' && (
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 22 }}
                      onClick={() => {
                        const next = selectedStudy.rules.filter((r) => r.id !== inspectorTarget.id)
                        void dmu.updateStudy(selectedStudy.id, { rules: next })
                        dmu.setInspectorTarget({ kind: 'study' })
                      }}
                    >
                      <Trash2 style={{ width: 11, height: 11 }} />
                    </button>
                  )}
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>规则编号</span>
                    <input type="text" value={ruleCode} onChange={(e) => setRuleCode(e.target.value)} />
                  </label>
                  <label className="dmu-field">
                    <span>规则类型</span>
                    <select value={ruleKind} onChange={(e) => setRuleKind(e.target.value as RuleKind)}>
                      {Object.entries(RULE_KIND_LABELS).map(([k, lbl]) => (
                        <option key={k} value={k}>
                          {lbl}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <label className="dmu-field">
                  <span>规则名称</span>
                  <input type="text" value={ruleName} onChange={(e) => setRuleName(e.target.value)} />
                </label>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>限定零件 A（留空为全局）</span>
                    <select value={rulePartA} onChange={(e) => setRulePartA(e.target.value)}>
                      <option value="">全局所有零件</option>
                      {parts.map((p) => (
                        <option key={p.key} value={p.key}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>限定零件 B</span>
                    <select value={rulePartB} onChange={(e) => setRulePartB(e.target.value)}>
                      <option value="">不限</option>
                      {parts.map((p) => (
                        <option key={p.key} value={p.key}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>下限 (min)</span>
                    <input type="number" step="0.1" value={ruleMin} onChange={(e) => setRuleMin(e.target.value)} />
                  </label>
                  <label className="dmu-field">
                    <span>上限 (max)</span>
                    <input type="number" step="0.1" value={ruleMax} onChange={(e) => setRuleMax(e.target.value)} />
                  </label>
                </div>
                <button
                  type="button"
                  className="dmu-btn run"
                  onClick={() => {
                    const rid =
                      !inspectorTarget.id || inspectorTarget.id === '__new__'
                        ? `rule_${Date.now().toString(36)}`
                        : inspectorTarget.id
                    const nextRule: DmuRule = {
                      id: rid,
                      code: ruleCode.trim() || 'RULE-1',
                      name: ruleName.trim() || '工程规则',
                      kind: ruleKind,
                      scope: rulePartA && rulePartB ? 'pair' : 'global',
                      part_a: rulePartA || null,
                      part_b: rulePartB || null,
                      min_val: ruleMin !== '' ? Number(ruleMin) : null,
                      max_val: ruleMax !== '' ? Number(ruleMax) : null,
                      unit: ruleKind === 'max_swing_angle' ? 'deg' : 'mm',
                      priority: rulePartA && rulePartB ? 100 : 10,
                      enabled: true,
                      exempt: false,
                    }
                    const next = [...selectedStudy.rules.filter((r) => r.id !== rid), nextRule]
                    void dmu.updateStudy(selectedStudy.id, { rules: next })
                  }}
                >
                  保存规则（支持秒级重评）
                </button>
              </div>
            )}

            {inspectorTarget.kind === 'envelope' && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <Box style={{ width: 12, height: 12 }} />
                    三层运动包络体生成 (L1/L2/L3)
                  </span>
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>包络层级</span>
                    <select value={envLevel} onChange={(e) => setEnvLevel(e.target.value as 'L1' | 'L2' | 'L3')}>
                      <option value="L1">L1 快速显示包络</option>
                      <option value="L2">L2 保守工程网格</option>
                      <option value="L3">L3 有效 B-Rep 实体 + STEP</option>
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>安全裕度 (mm)</span>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      step={0.5}
                      value={envMargin}
                      onChange={(e) => setEnvMargin(Number(e.target.value))}
                    />
                  </label>
                </div>
                <label className="dmu-check-row">
                  <span>同时挂载为工程防撞禁区 (Keep-Out)</span>
                  <input type="checkbox" checked={envKeepout} onChange={(e) => setEnvKeepout(e.target.checked)} />
                </label>
                <div className="dmu-sec-head">
                  <span>选择参与扫掠的运动件</span>
                </div>
                {parts.map((p) => {
                  const checked = envParts.includes(p.key)
                  return (
                    <label key={p.key} className="dmu-check-row">
                      <span>{p.label}</span>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) =>
                          setEnvParts((prev) =>
                            e.target.checked ? [...prev, p.key] : prev.filter((k) => k !== p.key),
                          )
                        }
                      />
                    </label>
                  )
                })}
                <button
                  type="button"
                  className="dmu-btn run"
                  disabled={!runDetail?.id || !envParts.length || generatingEnvelope}
                  onClick={() =>
                    void dmu.generateEnvelope({
                      level: envLevel,
                      parts: envParts,
                      safety_margin_mm: envMargin,
                      mount_keepout: envKeepout,
                    })
                  }
                >
                  {generatingEnvelope ? <LoaderCircle className="spin" style={{ width: 12, height: 12 }} /> : null}
                  {runDetail?.id ? `基于 ${runDetail.seq_label} 生成包络` : '请先运行一次算例'}
                </button>
                {(runDetail?.envelopes || []).map((env) => {
                  const stepHref = artifactUrl(env.step_file || undefined)
                  return (
                    <div key={env.id} className="dmu-event-item info">
                      <strong>
                        {env.level} · {env.source_parts.map(partLabel).join('+')} (+{env.safety_margin_mm}mm)
                      </strong>
                      <small>
                        体积 {env.volume_mm3?.toFixed(1) ?? '—'} mm³ · {env.valid_solid ? '有效 B-Rep 实体' : '网格包络'}
                      </small>
                      {stepHref && (
                        <a href={stepHref} download style={{ fontSize: 11, color: 'var(--accent)' }}>
                          下载 STEP 包络体
                        </a>
                      )}
                    </div>
                  )
                })}
              </div>
            )}

            {inspectorTarget.kind === 'tool' && (
              <div className="dmu-form">
                <div className="dmu-sec-head">
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <Wrench style={{ width: 12, height: 12 }} />
                    拆装工具可达性检查
                  </span>
                  {picks[0]?.point && (
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      style={{ height: 22 }}
                      onClick={() => {
                        const hit = picks[0]
                        if (hit.key) setToolPart(hit.key)
                        if (hit.point) setToolOrigin(hit.point.map((n) => n.toFixed(2)).join(','))
                        const norm = hit.surface?.normal || hit.surface?.axis
                        if (norm) setToolAxis(norm.map((n) => n.toFixed(3)).join(','))
                      }}
                    >
                      取当前点选
                    </button>
                  )}
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>目标紧固件/零件</span>
                    <select value={toolPart} onChange={(e) => setToolPart(e.target.value)}>
                      {parts.map((p) => (
                        <option key={p.key} value={p.key}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="dmu-field">
                    <span>工具包络类型</span>
                    <select
                      value={toolKind}
                      onChange={(e) => setToolKind(e.target.value as 'wrench_sector' | 'socket')}
                    >
                      <option value="wrench_sector">开口扳手扇形摆角</option>
                      <option value="socket">轴向套筒通道</option>
                    </select>
                  </label>
                </div>
                <div className="dmu-grid-2">
                  <label className="dmu-field">
                    <span>作业原点 (x,y,z)</span>
                    <input type="text" value={toolOrigin} onChange={(e) => setToolOrigin(e.target.value)} />
                  </label>
                  <label className="dmu-field">
                    <span>轴向向量 (dx,dy,dz)</span>
                    <input type="text" value={toolAxis} onChange={(e) => setToolAxis(e.target.value)} />
                  </label>
                </div>
                <div className="dmu-grid-3">
                  <label className="dmu-field">
                    <span>头半径 mm</span>
                    <input type="number" value={toolRadius} onChange={(e) => setToolRadius(Number(e.target.value))} />
                  </label>
                  <label className="dmu-field">
                    <span>杆长 mm</span>
                    <input type="number" value={toolLength} onChange={(e) => setToolLength(Number(e.target.value))} />
                  </label>
                  <label className="dmu-field">
                    <span>摆角 °</span>
                    <input type="number" value={toolSweep} onChange={(e) => setToolSweep(Number(e.target.value))} />
                  </label>
                </div>
                <button
                  type="button"
                  className="dmu-btn run"
                  disabled={!toolPart || checkingTool}
                  onClick={() =>
                    void dmu.checkToolAccess({
                      target_part: toolPart,
                      origin: parseVec3(toolOrigin, [0, 0, 0]),
                      axis: parseVec3(toolAxis, [0, 0, 1]),
                      tool_kind: toolKind,
                      head_radius_mm: toolRadius,
                      tool_length_mm: toolLength,
                      tool_thickness_mm: 10,
                      sweep_deg: toolSweep,
                    })
                  }
                >
                  {checkingTool ? <LoaderCircle className="spin" style={{ width: 12, height: 12 }} /> : null}
                  执行工具可达性核验
                </button>
                {toolAccessResult && (
                  <div className={'dmu-event-item ' + (toolAccessResult.accessible ? 'info' : 'critical')}>
                    <strong>
                      {toolAccessResult.accessible ? '工具空间可达 · 无阻挡' : `工具空间受阻 (${toolAccessResult.blockers.length} 件)`}
                    </strong>
                    {!toolAccessResult.accessible && (
                      <small>
                        阻挡件：
                        {toolAccessResult.blockers
                          .map((b) => `${partLabel(b.part)} (${b.overlap_mm3.toFixed(1)}mm³)`)
                          .join('、')}
                      </small>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* TAB 2: RESULTS, EVENTS, RULES & CROSS-RUN COMPARISON */}
        {rightTab === 'results' && (
          <div className="dmu-scroll" data-dmu-results-tab="">
            {!runDetail ? (
              <div style={{ padding: 14, color: 'var(--muted)', display: 'grid', gap: 8 }}>
                <p>当前尚未执行 DMU 算例。点击上方「运行算例」即可生成全行程计量结果、传感器曲线、规则判定与独立报告。</p>
                <button
                  type="button"
                  className="dmu-btn run"
                  disabled={!selectedStudy || dmu.executing}
                  onClick={() => void dmu.executeStudy(true)}
                >
                  立即运行算例
                </button>
              </div>
            ) : (
              <>
                {/* Stale warning + fast re-eval */}
                {runDetail.validity_status !== 'valid' && (
                  <div className="dmu-event-item warning">
                    <strong style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
                      <AlertTriangle style={{ width: 13, height: 13 }} />
                      {VALIDITY_LABELS[runDetail.validity_status]}
                    </strong>
                    {!!runDetail.stale_reasons?.length && (
                      <small>{runDetail.stale_reasons.join('；')}</small>
                    )}
                    <button
                      type="button"
                      className="dmu-btn run"
                      style={{ marginTop: 4 }}
                      onClick={() => void dmu.executeStudy(true)}
                    >
                      {runDetail.validity_status === 'partially_stale' ? '秒级重评规则与传感器' : '重新计算新 Run'}
                    </button>
                  </div>
                )}

                {/* 6-Cell Engineering Telemetry */}
                <div className="dmu-telemetry-grid">
                  <div className="dmu-stat-cell">
                    <small>工程结论</small>
                    <strong className={runDetail.engineering_status}>
                      {ENGINEERING_LABELS[runDetail.engineering_status]}
                    </strong>
                  </div>
                  <div className="dmu-stat-cell">
                    <small>规则通过</small>
                    <strong>
                      {runDetail.counts?.rules_passed ?? 0}/{runDetail.counts?.rules_total ?? 0}
                    </strong>
                  </div>
                  <div className="dmu-stat-cell">
                    <small>检出问题</small>
                    <strong>{runDetail.issues?.length ?? 0}</strong>
                  </div>
                  <div className="dmu-stat-cell">
                    <small>静态硬干涉</small>
                    <strong>{runDetail.counts?.static_clashes ?? 0}</strong>
                  </div>
                  <div className="dmu-stat-cell">
                    <small>动态碰撞</small>
                    <strong>{runDetail.counts?.dynamic_clashes ?? 0}</strong>
                  </div>
                  <div className="dmu-stat-cell">
                    <small>求解帧数</small>
                    <strong>
                      {runDetail.counts?.solved_frames ?? 0}
                      {(runDetail.counts?.unsolved_frames ?? 0) > 0
                        ? ` / 缺${runDetail.counts?.unsolved_frames}`
                        : ''}
                    </strong>
                  </div>
                </div>

                {/* Issues list */}
                {!!runDetail.issues?.length && (
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span>工程问题清单 ({runDetail.issues.length})</span>
                    </div>
                    {runDetail.issues.map((iss) => (
                      <div
                        key={iss.id}
                        className={'dmu-event-item ' + iss.severity}
                        style={{
                          borderColor: selectedIssue?.id === iss.id ? 'var(--accent)' : undefined,
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                          <strong>
                            [{iss.rule_code || (iss.kind === 'unsolved_case' ? 'KIN-UNSOLVED' : 'DMU')}]{' '}
                            {iss.parts.length ? iss.parts.map(partLabel).join(' ↔ ') : '运动学未闭合姿态'}
                          </strong>
                        </div>
                        <small>{formatPartText(iss.summary)}</small>
                        <div style={{ display: 'flex', gap: 5, marginTop: 4 }}>
                          <button
                            type="button"
                            className="dmu-btn outlined"
                            style={{ height: 22 }}
                            onClick={() => jumpToIssue(iss)}
                          >
                            <Crosshair style={{ width: 11, height: 11 }} />
                            定位姿态
                          </button>
                          <button
                            type="button"
                            className="dmu-btn run"
                            style={{ height: 22 }}
                            onClick={() => sendIssueToAi(iss)}
                          >
                            <Sparkles style={{ width: 11, height: 11 }} />
                            交给 AI 修复
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Active Case Events */}
                {!!activeCase?.events?.length && (
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span>关键事件 ({activeCase.events.length})</span>
                    </div>
                    {activeCase.events.map((ev) => (
                      <button
                        key={ev.id}
                        type="button"
                        className={'dmu-event-item ' + ev.severity}
                        onClick={() => {
                          if (ev.parts.length) onFocusParts(ev.parts)
                          dmu.seekFrame(ev.frame_index)
                        }}
                      >
                        <strong>
                          {ev.title} · F{ev.frame_index + 1}
                        </strong>
                        <small>{formatPartText(ev.detail)}</small>
                      </button>
                    ))}
                  </div>
                )}

                {/* Rule Verdicts */}
                {!!runDetail.rule_verdicts?.length && (
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span>规则判定 ({runDetail.rule_verdicts.length})</span>
                    </div>
                    {runDetail.rule_verdicts.map((v) => (
                      <div key={v.rule_id} className="dmu-row">
                        <span className="dmu-row-main">
                          {v.code} · {v.name}
                        </span>
                        <span className={'dmu-pill ' + v.status}>{v.status}</span>
                      </div>
                    ))}
                  </div>
                )}

                {/* DFA summary */}
                {runDetail.disassembly && (
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span>DFA 可拆装性</span>
                      <button
                        type="button"
                        className="dmu-btn outlined"
                        style={{ height: 21 }}
                        onClick={() => setVisibleDfa(!visibleDfa)}
                      >
                        <Eye style={{ width: 11, height: 11 }} />
                        {visibleDfa ? '隐藏箭头' : '显示通道'}
                      </button>
                    </div>
                    <div className="dmu-row">
                      <span className="dmu-row-main">
                        {runDetail.disassembly.all_extractable
                          ? '全部零件具备无碰撞多步拆解通道'
                          : `锁死零件：${runDetail.disassembly.trapped_parts.map(partLabel).join('、')}`}
                      </span>
                    </div>
                  </div>
                )}

                {/* L1 Quasi-Static Dynamics summary */}
                {!!runDetail.dynamics?.length && (
                  <div className="dmu-sec" data-dmu-dynamics-section="">
                    <div className="dmu-sec-head">
                      <span>L1 准静态载荷估算 ({runDetail.dynamics.length})</span>
                    </div>
                    {runDetail.dynamics.map((dyn, idx) => (
                      <div key={`${dyn.joint}-${idx}`} className={'dmu-event-item ' + (dyn.error ? 'warning' : 'info')}>
                        <strong>
                          J{dyn.joint} · {dyn.label ? dyn.label.replace(/\s*[（(].*$/, '') : '驱动副'}
                        </strong>
                        {dyn.error ? (
                          <small>未收敛：{dyn.error}</small>
                        ) : (
                          <small>
                            {dyn.kind === 'slider'
                              ? `峰值推力 ${Math.abs(dyn.peak_force_n ?? 0).toFixed(2)} N @ ${dyn.peak_force_at ?? 0} mm`
                              : `峰值力矩 ${Math.abs(dyn.peak_torque_nm ?? (dyn.peak_torque_nmm ?? 0) * 1e-3).toFixed(3)} N·m @ ${dyn.peak_torque_at ?? 0}°`}
                            {dyn.peak_bearing_force_n != null || dyn.peak_reaction_force_n != null
                              ? ` · 支反力 ${(dyn.peak_bearing_force_n ?? dyn.peak_reaction_force_n ?? 0).toFixed(2)} N`
                              : ''}
                          </small>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                {/* Cross-Run Compare & Anti-Cheating Audit */}
                {runs.length >= 2 && (
                  <div className="dmu-sec" data-dmu-compare-section="">
                    <div className="dmu-sec-head">
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <GitCompareArrows style={{ width: 12, height: 12 }} />
                        跨版本对比与护栏审计
                      </span>
                    </div>
                    <div className="dmu-grid-2">
                      <select
                        className="dmu-select"
                        aria-label="基准 Run"
                        value={cmpBase}
                        onChange={(e) => setCmpBase(e.target.value)}
                      >
                        {runs.map((r) => (
                          <option key={r.id} value={r.id}>
                            基线 {r.seq_label}
                          </option>
                        ))}
                      </select>
                      <select
                        className="dmu-select"
                        aria-label="目标 Run"
                        value={cmpTarget}
                        onChange={(e) => setCmpTarget(e.target.value)}
                      >
                        {runs.map((r) => (
                          <option key={r.id} value={r.id}>
                            复验 {r.seq_label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      className="dmu-btn outlined"
                      disabled={!cmpBase || !cmpTarget || cmpBase === cmpTarget || comparing}
                      onClick={() => void dmu.compareRuns(cmpBase, cmpTarget)}
                    >
                      {comparing ? <LoaderCircle className="spin" style={{ width: 12, height: 12 }} /> : null}
                      执行对比审计
                    </button>

                    {comparison && (
                      <div style={{ display: 'grid', gap: 6 }} data-dmu-compare-result="">
                        {!comparison.guardrail_clean && (
                          <div className="dmu-guardrail-alert" data-dmu-guardrail-alert="">
                            <strong style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                              <ShieldAlert style={{ width: 13, height: 13 }} />
                              护栏违规（禁止靠缩行程/改规则掩盖干涉）
                            </strong>
                            {comparison.guardrail_violations.map((g, idx) => (
                              <small key={idx}>• {g.detail}</small>
                            ))}
                          </div>
                        )}
                        <div className="dmu-telemetry-grid">
                          <div className="dmu-stat-cell">
                            <small>已闭环</small>
                            <strong style={{ color: 'var(--emerald)' }}>{comparison.summary.resolved_count}</strong>
                          </div>
                          <div className="dmu-stat-cell">
                            <small>仍遗留</small>
                            <strong style={{ color: 'var(--amber)' }}>{comparison.summary.remaining_count}</strong>
                          </div>
                          <div className="dmu-stat-cell">
                            <small>新引入</small>
                            <strong style={{ color: 'var(--danger)' }}>{comparison.summary.introduced_count}</strong>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Engineering Artifacts Export */}
                {runDetail.report_files && (
                  <div className="dmu-sec">
                    <div className="dmu-sec-head">
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Download style={{ width: 12, height: 12 }} />
                        工程报告与数据导出
                      </span>
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                      {runDetail.report_files.html && (
                        <a
                          className="dmu-btn outlined"
                          href={artifactUrl(runDetail.report_files.html) || '#'}
                          target="_blank"
                          rel="noreferrer"
                          style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                        >
                          HTML 报告
                        </a>
                      )}
                      {runDetail.report_files.cases_csv && (
                        <a
                          className="dmu-btn outlined"
                          href={artifactUrl(runDetail.report_files.cases_csv) || '#'}
                          download
                          style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                        >
                          工况 CSV
                        </a>
                      )}
                      {activeCase && runDetail.report_files.curve_csvs?.[activeCase.case_id] && (
                        <a
                          className="dmu-btn outlined"
                          href={artifactUrl(runDetail.report_files.curve_csvs[activeCase.case_id]) || '#'}
                          download
                          style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                        >
                          曲线 CSV
                        </a>
                      )}
                    </div>
                  </div>
                )}

                {/* Disclosures */}
                {!!runDetail.disclosures?.length && (
                  <div style={{ fontSize: 10.5, color: 'var(--muted)', lineHeight: 1.5 }}>
                    {runDetail.disclosures.map((d, idx) => (
                      <div key={idx}>注：{d}</div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* TAB 3: PERSISTENT AI COPILOT WITH DMU CONTEXT BAR */}
        <div
          className="dmu-ai-host"
          style={{ display: rightTab === 'ai' ? 'flex' : 'none' }}
          data-dmu-ai-tab=""
        >
          <div className="dmu-ai-context-bar" data-dmu-ai-context="">
            <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--muted)' }}>
              已挂载 DMU 上下文：
              {selectedStudy?.name || '默认算例'}
              {runDetail ? ` · ${runDetail.seq_label}` : ''}
              {activeCase ? ` · ${activeCase.name} F${activeFrameIndex + 1}` : ''}
            </div>
            <div className="dmu-ai-chips">
              <button
                type="button"
                className="dmu-ai-quick"
                onClick={() =>
                  onSendQuickPrompt(
                    `请基于当前挂载的 DMU 上下文（${runDetail?.seq_label || '最新算例'}，姿态 ${formatDriverPose(currentFrame?.drivers, activeCase?.driver_labels, activeCase?.units)}），分析干涉/近距成因并在不破坏设计锁定护栏的前提下给出最小几何修改方案。`,
                    currentFrame?.min_pair || [],
                  )
                }
              >
                诊断当前姿态
              </button>
              <button
                type="button"
                className="dmu-ai-quick"
                onClick={() =>
                  onSendQuickPrompt(
                    `请使用 easycad dmu 核验当前算例的所有未通过工程规则，修改受影响零件并在保持行程范围与安装硬点不变的前提下完成复验对比。`,
                  )
                }
              >
                闭环修复规则
              </button>
              <button
                type="button"
                className="dmu-ai-quick"
                onClick={() =>
                  onSendQuickPrompt(
                    '请通过 easycad sim 编写自定义 Python 仿真脚本（可自由调用 exudyn / casadi / coal / scipy）补充分析本机构的高级非线性载荷与灵敏度。',
                  )
                }
              >
                自由调库仿真
              </button>
            </div>
          </div>
          {aiHost}
        </div>
      </div>
    </aside>
  )
}

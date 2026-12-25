/** Workbench coordinates the full-bleed 3D stage, floating resizable docks, references and measurement. */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { Tooltip } from 'radix-ui'
import { Toaster, toast } from 'sonner'
import {
  Box,
  Boxes,
  ChevronsLeft,
  Eye,
  Focus,
  LoaderCircle,
  Lock,
  MousePointer2,
  Palette,
  PanelLeftOpen,
  RotateCcw,
  Scan,
  View,
  X,
} from 'lucide-react'
import { SegmentedPill, ViewCubeOverlay } from '../shared/controls'
import { CommandPalette, DockResizer, useDockWidth } from '../shared/PrecisionUI'
import { indexTree, geometryPicks, explosionScope, type TreeItem } from '../assembly/tree'
import { useSelection } from './useSelection'
import { useViewport } from './useViewport'
import { Header } from './Header'
import { filters, HitIcon, sectionMiddle } from '../shared/inspect'
import { MeasurePanel } from '../measurement/measure'
import {
  identity,
  describe,
  json,
  reference,
  type Hit,
  type Mode,
  type Part,
  type Report,
  type Section,
  type Style,
  type Orientation,
} from '../shared/types'
import './style.css'

import { AssemblyPanel, type Inspection } from '../assembly/assembly'
import { MotionScrubber } from '../assembly/MotionScrubber'
import type { DmuReport, DmuRunOptions, InferredAssembly } from '../assembly/dmuTypes'
import { DmuBottomDeck } from '../dmu/DmuBottomDeck'
import { DmuCommandBar } from '../dmu/DmuCommandBar'
import { DmuLeftDock } from '../dmu/DmuLeftDock'
import { DmuRightDock } from '../dmu/DmuRightDock'
import type { WorkspaceMode } from '../dmu/types'
import { buildDmuContextPayload, useDmuWorkspace } from '../dmu/useDmuWorkspace'
import '../dmu/dmu.css'
import { DesignPanel } from '../design/DesignPanel'
import { EvolutionPlayer, type PlaybackSpeed } from '../design/EvolutionPlayer'
import { useSession, type Model } from '../design/session'
import { ModelTree } from '../assembly/ModelTree'
import { ChecksPanel, type ExemptionRequest } from '../checks/ChecksPanel'
import type { Pair, SelectedIssue, TriagedIssue } from '../checks/results'
import { Tool } from '../shared/Tool'
import { AppearancePanel } from '../viewport/AppearancePanel'
import type { RenderSettings } from '../viewport/viewport'
import {
  captureEvolutionFramesAndExport,
  nextPlaybackIndex,
  playbackIntervalMs,
} from '../viewport/videoExport'

type Fit = Orientation | 'fit' | 'normal' | 'focus'
const modeName = (mode: Mode) => filters.find((f) => f.value === mode)?.label
const empty: Model = { id: '', name: '正在打开', parts: [], roots: [], complete: false }

export function Workbench() {
  const [model, setModel] = useState<Model>(empty)
  const [theme, setThemeState] = useState<'light' | 'studio'>(() => {
    try {
      const saved = localStorage.getItem('easycad.theme')
      if (saved === 'light' || saved === 'studio') return saved
    } catch {
      /* ignore */
    }
    return 'studio'
  })
  const setTheme = (next: 'light' | 'studio') => {
    setThemeState(next)
    try {
      localStorage.setItem('easycad.theme', next)
    } catch {
      /* ignore */
    }
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  const [leftW, setLeftW, resetLeftW] = useDockWidth('easycad.leftW', 256, 208, 420)
  const [rightW, setRightW, resetRightW] = useDockWidth('easycad.rightW', 356, 300, 500)
  const [palette, setPalette] = useState(false)

  const [tree, setTree] = useState(innerWidth >= 960)
  const [list, setList] = useState<'assembly' | 'selection'>('assembly')
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [menu, setMenu] = useState('')
  const [hidden, setHidden] = useState<string[]>([])
  const [prior, setPrior] = useState<string[] | null>(null)
  const [style, setStyle] = useState<Style>('edges')
  const [grid, setGrid] = useState(true)
  const [ghost, setGhost] = useState(false)
  const [expansion, setExpansion] = useState({ key: '', amount: 0 })
  const [cut, setCut] = useState<Section | null>(null)
  const [perspective, setPerspective] = useState(false)
  const [loading, setLoading] = useState(true)

  const notifyError = (msg: string) => {
    if (msg) toast.error(msg)
  }
  const notifyInfo = (msg: string) => {
    if (msg) toast(msg)
  }

  const session = useSession(notifyError)
  const { state, act, busy, pending, head } = session
  const [panel, setPanel] = useState(innerWidth >= 960)
  const [followLive, setFollowLive] = useState(true)

  useEffect(() => {
    if (state?.job?.id) setFollowLive(true)
  }, [state?.job?.id])

  useEffect(() => {
    const width = matchMedia('(max-width: 960px)')
    const adapt = () => setTree(!width.matches)
    width.addEventListener('change', adapt)
    return () => width.removeEventListener('change', adapt)
  }, [])

  const [frame, setFrame] = useState(false)
  const { parts, id } = model
  const { roots, byKey, partLabel } = useMemo(() => indexTree(model), [model])
  const assembly = roots.some((root) => root.children.length)
  const [checksOpen, setChecksOpen] = useState(false)
  const [issueRef, setIssue] = useState<SelectedIssue>()
  const [inspection, inspect] = useState<Inspection | null>(null)
  const locked = state?.project.locked || []

  const selection = useSelection({
    byKey,
    parts,
    hidden,
    setHidden,
    setMenu,
    setNote: notifyInfo,
    setTree,
    setChecksOpen,
    clearLink: () => {
      setIssue(undefined)
      inspect(null)
    },
  })
  const {
    selected,
    setSelected,
    refs,
    picks,
    filter,
    setFilter,
    multi,
    setMulti,
    measuring,
    command,
    preset,
    select,
    changeTool,
    clear,
    drop,
    begin,
  } = selection

  const scope = useMemo(
    () => (inspection ? null : explosionScope(byKey, selected, hidden)),
    [inspection, byKey, selected, hidden],
  )
  const explode = scope && scope.key === expansion.key ? expansion.amount : 0
  const setExplode = (amount: number) => setExpansion({ key: scope?.key || '', amount })
  useEffect(() => {
    if (scope?.key !== expansion.key && expansion.amount) setExpansion({ key: '', amount: 0 })
    if (!scope) setMenu((open) => (open === 'explode' ? '' : open))
  }, [scope?.key, expansion])

  const keys = new Set(picks.map((h) => h.key))
  const geometry = useMemo(() => geometryPicks(byKey, picks), [byKey, picks])
  const title = (key: string) => byKey.get(key)?.label || ''
  const describeHit = (hit: Hit) => (byKey.get(hit.key)?.children.length ? '装配' : describe(hit))
  const canAlign = picks.length === 1 && !!(picks[0].surface?.normal || picks[0].surface?.axis)
  const choose = (name: string) => setMenu(menu === name ? '' : name)

  async function open(file: File) {
    if (busy) return
    setMenu('')
    setLoading(true)
    await act('view/open?name=' + encodeURIComponent(file.name), {}, file)
    setLoading(false)
  }

  async function reimport(file: File) {
    if (busy || !state?.active) return
    setMenu('')
    setLoading(true)
    try {
      const res = await json<{ ok: boolean; revision_audit?: Model['revision_audit'] }>(
        '/api/view/reimport?project=' +
          encodeURIComponent(state.active) +
          '&name=' +
          encodeURIComponent(file.name),
        {
          method: 'POST',
          headers: { 'X-EasyCAD': '1' },
          body: file,
        },
      )
      const audit = res.revision_audit
      if (audit) {
        toast.success(
          `换版导入完成：未变 ${audit.unchanged.length} / 修改 ${audit.modified.length} / 新增 ${audit.added.length} / 移除 ${audit.removed.length}，已自动继承 ${audit.inherited_joints} 条装配关系`,
        )
        setChecksOpen(true)
      }
    } catch (e) {
      notifyError((e as Error).message || '换版导入 STEP 失败')
    } finally {
      setLoading(false)
    }
  }

  const [priorDraft, showPriorDraft] = useState('')
  const [renderSettings, setRenderSettings] = useState<RenderSettings>({
    exposure: 1.08,
    envIntensity: 0.72,
    shadows: true,
  })
  const [appearanceDismissed, setAppearanceDismissed] = useState('')
  const [evolutionOpen, setEvolutionOpen] = useState(false)
  const [playbackIndex, setPlaybackIndex] = useState(0)
  const [playbackPlaying, setPlaybackPlaying] = useState(false)
  const [playbackSpeed, setPlaybackSpeed] = useState<PlaybackSpeed>(1)
  const [playbackModel, setPlaybackModel] = useState<Model | null>(null)
  const [exportingVideo, setExportingVideo] = useState(false)
  const [exportProgress, setExportProgress] = useState<{ current: number; total: number } | null>(null)
  const [dmuRunning, setDmuRunning] = useState(false)
  const [dmuReportLocal, setDmuReportLocal] = useState<DmuReport | null>(null)
  const [dmuEnvelopeVisible, setDmuEnvelopeVisible] = useState(false)
  const [dmuDfaVisible, setDmuDfaVisible] = useState(false)
  const [draftInsert, setDraftInsert] = useState('')
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>('design')
  const loadedRevWaiters = useRef<Array<{ rev: string; resolve: () => void }>>([])
  const modelIdRef = useRef(model.id)
  modelIdRef.current = model.id

  const evolutionSteps = state?.project.evolution || []
  const playbackRevision =
    evolutionOpen && evolutionSteps.length > 0
      ? evolutionSteps[Math.max(0, Math.min(evolutionSteps.length - 1, playbackIndex))]?.revision || null
      : null

  useEffect(() => {
    setEvolutionOpen(false)
    setPlaybackPlaying(false)
    setPlaybackModel(null)
    setPlaybackIndex(0)
  }, [state?.active])

  const activeProjectName =
    state?.projects.find((p) => p.id === state.active)?.name || state?.model.name || model.name

  useEffect(() => {
    if (!playbackRevision || !state) {
      setPlaybackModel(null)
      return
    }
    let cancelled = false
    void json<Report & { exchange?: Model['exchange'] }>(
      '/geometry/' + encodeURIComponent(playbackRevision) + '/report.json',
    )
      .then((report) => {
        if (cancelled) return
        const rParts = report.parts || []
        const rRoots = report.roots?.length
          ? report.roots
          : rParts.length < 2
            ? rParts.map((p) => ({ key: p.key, children: [] }))
            : [{ key: '@root', label: activeProjectName, children: rParts.map((p) => ({ key: p.key, children: [] })) }]
        setPlaybackModel({
          id: playbackRevision,
          name: activeProjectName,
          parts: rParts,
          roots: rRoots,
          assembly: report.assembly,
          exchange: report.exchange,
          complete: report.complete ?? true,
        })
      })
      .catch((e) => {
        if (!cancelled) notifyError((e as Error).message)
      })
    return () => {
      cancelled = true
    }
  }, [playbackRevision, state?.active, activeProjectName])

  useEffect(() => {
    if (!evolutionOpen || !playbackPlaying || evolutionSteps.length < 2) return
    const timer = window.setInterval(() => {
      setPlaybackIndex((idx) => nextPlaybackIndex(idx, evolutionSteps.length, 1, true))
    }, playbackIntervalMs(playbackSpeed))
    return () => window.clearInterval(timer)
  }, [evolutionOpen, playbackPlaying, playbackSpeed, evolutionSteps.length])

  const reviewing = !!state?.before && priorDraft === state.model.id
  const liveTarget = reviewing
    ? state?.before
    : state?.job && !followLive && state?.stable
      ? state.stable
      : state?.model
  const target = playbackRevision && playbackModel ? playbackModel : liveTarget
  const { host, view, loadedProject, meshVersion, getMesh } = useViewport({
    model,
    target,
    state,
    select,
    explode,
    setError: notifyError,
    setPerspective,
    setLoading,
    setModel,
    reset: (next, same) => {
      inspect(null)
      selection.reset(same)
      setMenu('')
      setHidden([])
      setPrior(null)
      setCut(null)
      setExpansion({ key: '', amount: 0 })
      setExpanded(new Set(next.roots.map((n) => n.key)))
      setIssue(undefined)
      setList('assembly')
      if (!same) setChecksOpen(false)
    },
    preserveUpdate: (next) => {
      const validKeys = new Set(next.parts.map((p) => p.key))
      setHidden((old) => old.filter((k) => validKeys.has(k)))
      setPrior((old) => (old ? old.filter((k) => validKeys.has(k)) : null))
      setSelected((old) =>
        old.filter(
          (h) =>
            validKeys.has(h.key) &&
            (next.id === model.id || (h.face == null && h.edge == null && h.vertex == null && h.solid == null)),
        ),
      )
      if (inspection && (!validKeys.has(inspection.link.a) || (inspection.link.b && !validKeys.has(inspection.link.b)))) {
        inspect(null)
      }
      setExpanded((old) => new Set([...old, ...next.roots.map((n) => n.key)]))
    },
  })

  useEffect(() => {
    if (!model.id) return
    const remaining: Array<{ rev: string; resolve: () => void }> = []
    for (const waiter of loadedRevWaiters.current) {
      if (waiter.rev === model.id) waiter.resolve()
      else remaining.push(waiter)
    }
    loadedRevWaiters.current = remaining
  }, [model.id, meshVersion])

  function handleChangeRenderSettings(patch: Partial<RenderSettings>) {
    setRenderSettings((prev) => {
      const next = { ...prev, ...patch }
      view.current?.setRenderSettings(patch)
      return next
    })
  }

  async function handleExportRenderImage() {
    const scene = view.current
    if (!scene || !parts.length) return
    try {
      const { blob, filename } = await scene.exportRenderImage({ dark: theme === 'studio' })
      const href = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = href
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(href), 1000)
      toast.success(`已导出渲染图：${filename}`)
    } catch (e) {
      notifyError((e as Error).message || '导出渲染图失败')
    }
  }

  function waitForRevision(rev: string): Promise<void> {
    if (modelIdRef.current === rev) return Promise.resolve()
    return new Promise((resolve) => {
      const done = () => {
        clearTimeout(timeout)
        resolve()
      }
      const timeout = window.setTimeout(done, 4500)
      loadedRevWaiters.current.push({ rev, resolve: done })
    })
  }

  async function handleExportVideo() {
    const scene = view.current
    if (!scene || !state?.active || !evolutionSteps.length || exportingVideo) return
    setPlaybackPlaying(false)
    setExportingVideo(true)
    setExportProgress({ current: 0, total: evolutionSteps.length })
    try {
      const result = await captureEvolutionFramesAndExport({
        project: state.active,
        steps: evolutionSteps,
        selectRevision: (rev) => {
          const idx = evolutionSteps.findIndex((s) => s.revision === rev)
          if (idx >= 0) setPlaybackIndex(idx)
        },
        waitForRevision,
        exportRenderImage: (opts) => scene.exportRenderImage(opts),
        dark: theme === 'studio',
        onProgress: (current, total) => setExportProgress({ current, total }),
      })
      toast.success(`已导出演化视频：${result.filename}（${result.frameCount} 帧）`)
    } catch (e) {
      notifyError((e as Error).message || '导出视频失败')
    } finally {
      setExportingVideo(false)
      setExportProgress(null)
    }
  }

  useEffect(() => {
    setDmuReportLocal(null)
    setDmuEnvelopeVisible(false)
    setDmuDfaVisible(false)
  }, [id, state?.active])

  const serverDmu = target?.dmu ?? model.dmu ?? null
  const activeDmu: DmuReport | null =
    serverDmu?.status === 'running'
      ? serverDmu
      : dmuReportLocal?.version === id
        ? dmuReportLocal
        : serverDmu
  const isDmuRunning = dmuRunning || activeDmu?.status === 'running'

  async function handleRunDmu(opts: DmuRunOptions) {
    if (!state?.active || !id || isDmuRunning) return
    setDmuRunning(true)
    toast('已开始运动仿真计算…')
    try {
      const res = await json<{ ok: boolean; cancelled?: boolean; report?: DmuReport }>('/api/dmu/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({
          project: state.active,
          version: id,
          joint: opts.joint ?? null,
          sweep: opts.sweep ?? true,
          find_stop: opts.find_stop ?? true,
          envelope: opts.envelope ?? false,
          disassembly: opts.disassembly ?? false,
          dynamics: opts.dynamics ?? null,
          min_gap_mm: opts.min_gap_mm ?? 0,
          ...(opts.max_step ? { max_step: opts.max_step } : {}),
          ...(opts.coupled_joints && opts.coupled_joints.length >= 2 ? { coupled_joints: opts.coupled_joints } : {}),
        }),
      })
      if (res.cancelled) {
        toast('已停止运动仿真')
      } else if (res.report) {
        setDmuReportLocal(res.report)
        const sweeps = res.report.sweeps || []
        if (sweeps.length && model.assembly?.joints.length) {
          const hitSw = sweeps.find((s) => s.has_collision) || sweeps[0]
          const jObj = model.assembly.joints[hitSw.joint]
          if (jObj) {
            setExpansion({ key: '', amount: 0 })
            inspect({ id: 'j' + hitSw.joint, link: jObj, value: 0 })
          }
          if (opts.envelope && hitSw.envelope_mesh) {
            setDmuEnvelopeVisible(true)
          }
        }
        if (res.report.disassembly && !sweeps.length) {
          setChecksOpen(true)
        }
        const hitCount = sweeps.filter((s) => s.has_collision).length
        const summary = sweeps.length
          ? hitCount > 0
            ? `运动仿真完成：${hitCount}/${sweeps.length} 个运动副检出碰撞`
            : `运动仿真完成：${sweeps.length} 个运动副全行程无碰撞`
          : '运动仿真与拆装检查完成'
        toast.success(summary)
      }
    } catch (e) {
      notifyError((e as Error).message || '运动仿真失败')
    } finally {
      setDmuRunning(false)
    }
  }

  async function handleCancelDmu() {
    if (!state?.active || !id) return
    try {
      await json('/api/dmu/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project: state.active, version: id }),
      })
      toast('正在停止 DMU 求解…')
    } catch (e) {
      notifyError((e as Error).message || '停止 DMU 失败')
    }
  }

  async function handleInferDmu(): Promise<InferredAssembly | null> {
    if (!state?.active || !id) return null
    try {
      const res = await json<{ ok: boolean; inferred: InferredAssembly }>('/api/dmu/infer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project: state.active, version: id }),
      })
      toast.success(
        `识别到 ${res.inferred.joints.length} 条候选配合` +
          (res.inferred.preview_diagnosis
            ? `（预计自由度 ${res.inferred.preview_diagnosis.dof} · 过约束 ${res.inferred.preview_diagnosis.over_constrained}）`
            : ''),
      )
      setTree(true)
      return res.inferred
    } catch (e) {
      notifyError((e as Error).message || '自动识别配合失败')
      return null
    }
  }

  async function handleConfirmDmuRelations(payload: {
    grounded: string[]
    joints: InferredAssembly['joints']
    constraints: InferredAssembly['constraints']
  }): Promise<boolean> {
    if (!state?.active || !id) return false
    try {
      await json('/api/dmu/confirm_relations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({
          project: state.active,
          version: id,
          grounded: payload.grounded,
          joints: payload.joints,
          constraints: payload.constraints,
        }),
      })
      toast.success('已确认并启用装配关系')
      return true
    } catch (e) {
      notifyError((e as Error).message || '保存配合关系失败')
      return false
    }
  }

  async function handleResetDmuRelations(): Promise<boolean> {
    if (!state?.active || !id) return false
    try {
      await json('/api/dmu/reset_relations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project: state.active, version: id }),
      })
      toast.success('已恢复模型原始装配关系')
      return true
    } catch (e) {
      notifyError((e as Error).message || '恢复原始配合失败')
      return false
    }
  }

  async function handleAiInferRelations(inferredSnap?: InferredAssembly | null) {
    if (!state?.active) return
    const movingHint = (inferredSnap?.joints || [])
      .filter((j) => j.kind !== 'rigid' || j.ambiguity)
      .slice(0, 18)
      .map((j) => `- ${partLabel(j.a)} ↔ ${partLabel(j.b)}：几何初判 ${j.kind}${j.ambiguity ? `（${j.ambiguity}）` : ''}`)
      .join('\n')
    const promptText =
      '请在不修改任何现有三维零件几何的前提下，结合当前模型的接触图（easycad contacts / easycad dmu --infer）、多视角渲染图（easycad render）以及装配层级结构，完整识别这套机构的固定件、运动件、运动副（含合理行程限位）与可能存在的联动耦合关系，通过 easycad relations set 挂载并使用 easycad dmu --diagnose 核验（确保 0 过约束、可正常驱动），最后明确列出不唯一或需我确认的假设。' +
      (movingHint ? `\n\n几何引擎初筛重点接口供复核：\n${movingHint}` : '')

    setPanel(true)
    if (!canSend || state.job?.changing || !view.current) {
      setDraftInsert(promptText + '\n')
      toast('已将 AI 运动语义识别任务填入右侧对话输入框')
      return
    }
    const pose = view.current.nav.pose
    const ok = await act('design/send', {
      text: promptText,
      task: state.job?.id,
      reference: null,
      project: state.active,
      version: id || null,
      picks: [],
      issue: null,
      issues: [],
      hidden,
      view: {
        projection: pose.perspective ? 'perspective' : 'orthographic',
        style,
        eye: pose.eye,
        target: pose.target,
        zoom: pose.zoom,
        scale: pose.scale,
        relation: null,
        drive_value: 0,
        section: cut,
        transparent: ghost,
        explode,
        scope: scope?.key || null,
      },
      image: parts.length ? view.current.snapshot(theme === 'studio') : null,
    })
    if (ok) toast.success('已交由 AI 结合三维图像与结构深度补全运动关系')
  }

  async function handleUpdateJointKind(index: number, kind: string): Promise<boolean> {
    if (!state?.active || !id) return false
    try {
      await json('/api/dmu/update_joint', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({
          project: state.active,
          version: id,
          index,
          kind,
        }),
      })
      toast.success('已更新运动副类型并重新计算自由度')
      return true
    } catch (e) {
      notifyError((e as Error).message || '切换运动副类型失败')
      return false
    }
  }

  const liveAssembly = target?.assembly ?? model.assembly ?? null

  async function jumpToJointPose(jointIndex: number, value: number) {
    if (!state?.active || !id || !liveAssembly?.joints?.[jointIndex]) return
    const link = liveAssembly.joints[jointIndex]
    setExpansion({ key: '', amount: 0 })
    setMenu('')
    if (Math.abs(value) < 1e-6) {
      inspect({ id: 'j' + jointIndex, link, value: 0 })
      return
    }
    try {
      const data = await json<{ poses: Record<string, number[]> }>('/api/assembly/drive', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project: state.active, version: id, index: jointIndex, value }),
      })
      inspect({ id: 'j' + jointIndex, link, value, poses: data.poses })
    } catch (e) {
      notifyError((e as Error).message || '驱动姿态失败')
    }
  }

  const activeJointIdx =
    inspection && inspection.id.startsWith('j') ? Number(inspection.id.slice(1)) : -1
  const activeSweep =
    activeJointIdx >= 0 ? activeDmu?.sweeps?.find((s) => s.joint === activeJointIdx) || null : null
  const activeDynamics =
    activeJointIdx >= 0 ? activeDmu?.dynamics?.find((d) => d.joint === activeJointIdx) || null : null

  const dmuWs = useDmuWorkspace({
    enabled: workspaceMode === 'dmu',
    project: state?.active || '',
    version: id,
    onError: notifyError,
    onNotice: (msg) => toast.success(msg),
  })

  function switchWorkspaceMode(next: WorkspaceMode) {
    if (next === workspaceMode) return
    if (next === 'dmu') {
      if (measuring) changeTool(false)
      setEvolutionOpen(false)
      setPlaybackPlaying(false)
      inspect(null)
      setTree(true)
      setPanel(true)
    } else {
      dmuWs.setPlaying(false)
    }
    setWorkspaceMode(next)
  }

  // Sync 3D DMU overlays (both Design-mode quick scrubber AND DMU Workspace V2)
  useEffect(() => {
    const scene = view.current
    if (!scene || !id) return
    if (workspaceMode === 'dmu') {
      const proj = state?.active || ''
      const run = dmuWs.runDetail
      const frame = dmuWs.currentFrame
      const actCase = dmuWs.activeCase
      const art = (fname?: string | null) =>
        proj && run?.id && fname
          ? `/api/dmu/runs/artifact/${encodeURIComponent(proj)}/${encodeURIComponent(run.id)}/${encodeURIComponent(fname)}`
          : null

      const extraEnvelopeUrls = (run?.envelopes || [])
        .filter((e) => dmuWs.visibleEnvelopeIds.includes(e.id) && e.mesh_file)
        .map((e) => art(e.mesh_file))
        .filter((u): u is string => !!u)

      const hitEv = actCase?.events?.find(
        (ev) => ev.mesh && Math.abs(ev.frame_index - dmuWs.activeFrameIndex) <= 1,
      )
      const overlapUrl = frame?.has_collision ? art(hitEv?.mesh) : null

      const trajectories =
        actCase && run?.sensors_by_case?.[actCase.case_id]
          ? run.sensors_by_case[actCase.case_id]
              .filter(
                (s) =>
                  s.kind === 'point_trajectory' &&
                  dmuWs.visibleTrajectoryIds.includes(s.id) &&
                  s.trajectory_mm?.length,
              )
              .map((s) => ({
                points: (s.trajectory_mm || []).filter((p): p is [number, number, number] => Array.isArray(p)),
                color: 0x38bdf8,
              }))
          : null

      const dfaArrows =
        dmuWs.visibleDfa && run?.disassembly?.parts?.length
          ? run.disassembly.parts.map((p) => ({
              origin: p.origin,
              direction: p.best_direction,
              extractable: p.extractable,
              travel: p.clearance_travel_mm,
            }))
          : null

      const clearanceLabel =
        frame && (frame.has_collision || frame.min_distance_mm != null)
          ? {
              text: frame.has_collision
                ? `干涉 ${frame.overlap_mm3.toFixed(2)} mm³`
                : `d_min = ${frame.min_distance_mm!.toFixed(2)} mm`,
              collision: frame.has_collision,
            }
          : null

      scene.showDmuOverlay({
        extraEnvelopeUrls,
        overlapUrl,
        nearestPoints: frame?.nearest_points_mm || null,
        clearanceLabel,
        trajectories,
        dfaArrows,
      })
      return
    }
    const closestSample =
      activeSweep && inspection
        ? activeSweep.spectrum.reduce(
            (best, cur) =>
              !best || Math.abs(cur.value - inspection.value) < Math.abs(best.value - inspection.value)
                ? cur
                : best,
            activeSweep.spectrum[0],
          )
        : null
    const overlapEntry =
      closestSample?.has_collision && activeSweep?.overlap_meshes?.[0]
        ? activeSweep.overlap_meshes[0]
        : null
    const envelopeUrl =
      dmuEnvelopeVisible && activeSweep?.envelope_mesh
        ? `/api/dmu/mesh/${encodeURIComponent(id)}/${encodeURIComponent(activeSweep.envelope_mesh)}`
        : null
    const overlapUrl = overlapEntry
      ? `/api/dmu/mesh/${encodeURIComponent(id)}/${encodeURIComponent(overlapEntry.mesh)}`
      : null
    const dfaArrows =
      dmuDfaVisible && activeDmu?.disassembly?.parts?.length
        ? activeDmu.disassembly.parts.map((p) => ({
            origin: p.origin,
            direction: p.best_direction,
            extractable: p.extractable,
            travel: p.clearance_travel_mm,
          }))
        : null
    const jointGizmo =
      inspection &&
      activeJointIdx >= 0 &&
      (inspection.link.kind === 'revolute' || inspection.link.kind === 'slider') &&
      inspection.link.origin &&
      inspection.link.axis
        ? {
            kind: inspection.link.kind as 'revolute' | 'slider',
            origin: inspection.link.origin,
            axis: inspection.link.axis,
            limits:
              inspection.link.limits ||
              (inspection.link.kind === 'revolute' ? ([-90, 90] as [number, number]) : ([-25, 25] as [number, number])),
            value: inspection.value,
            hardStops: activeSweep?.hard_stops?.map((h) => h.value) || [],
          }
        : null
    const clearanceLabel =
      closestSample && (closestSample.has_collision || closestSample.min_distance_mm != null)
        ? {
            text: closestSample.has_collision
              ? `干涉 ${closestSample.overlaps[0]?.overlap_mm3?.toFixed(2) ?? ''} mm³`
              : `d_min = ${closestSample.min_distance_mm!.toFixed(2)} mm`,
            collision: closestSample.has_collision,
            point: closestSample.has_collision
              ? activeSweep?.hard_stops?.[0]?.contact_point_mm || closestSample.nearest_points_mm?.[0]
              : undefined,
          }
        : null
    scene.showDmuOverlay({
      envelopeUrl,
      overlapUrl,
      nearestPoints: closestSample?.nearest_points_mm || null,
      clearanceLabel,
      jointGizmo,
      dfaArrows,
    })
  }, [
    id,
    state?.active,
    workspaceMode,
    dmuWs.runDetail,
    dmuWs.activeCase,
    dmuWs.activeFrameIndex,
    dmuWs.currentFrame,
    dmuWs.visibleEnvelopeIds,
    dmuWs.visibleTrajectoryIds,
    dmuWs.visibleDfa,
    inspection?.id,
    inspection?.value,
    activeJointIdx,
    activeSweep,
    activeDmu,
    dmuEnvelopeVisible,
    dmuDfaVisible,
  ])

  const singleSelectedLeaf: Part | null =
    picks.length === 1 && !byKey.get(picks[0].key)?.children.length
      ? parts.find((p) => p.key === picks[0].key) || null
      : null
  const showAppearance =
    !!singleSelectedLeaf &&
    !measuring &&
    !reviewing &&
    !playbackRevision &&
    appearanceDismissed !== singleSelectedLeaf.key

  const canSend =
    !!state &&
    !reviewing &&
    !playbackRevision &&
    !loading &&
    (id === state.model.id || id === state.stable?.id) &&
    loadedProject.current === state.active
  const ready = !!state && !reviewing && !playbackRevision && !loading && (id || null) === head && model.complete
  const showChecks = !!(id && target?.complete && !measuring)
  const checks = target?.id === id ? target.checks : null
  const issue =
    issueRef &&
    issueRef.token === checks?.token &&
    !inspection &&
    !measuring &&
    selected.some((h) => h.key === issueRef.a) &&
    selected.some((h) => h.key === issueRef.b)
      ? issueRef
      : undefined

  function toggleLock(partKey: string) {
    if (pending || reviewing) return
    const next = locked.includes(partKey) ? locked.filter((k) => k !== partKey) : [...locked, partKey]
    void act('design/lock', { keys: next }).then((ok) => {
      if (ok) toast(locked.includes(partKey) ? `已解除锁定：${partLabel(partKey)}` : `已锁定保护：${partLabel(partKey)}`)
    })
  }

  async function handleExemptCheck(req: ExemptionRequest) {
    if (!state?.active || pending || reviewing) return
    const ok = await act('checks/exempt', { ...req, project: state.active, version: id || null })
    if (!ok) return
    if (req.mode === 'flexible_part') {
      toast.success(
        req.action === 'add'
          ? `已将「${partLabel(req.key)}」标为柔性件，关联接触已自动豁免`
          : `已取消「${partLabel(req.key)}」的柔性件标记`,
      )
    } else {
      toast.success(
        req.action === 'add'
          ? `已豁免 ${partLabel(req.a)} ↔ ${partLabel(req.b)}（${req.reason || '允许过盈'}）`
          : `已撤销 ${partLabel(req.a)} ↔ ${partLabel(req.b)} 的豁免`,
      )
    }
  }

  async function handleBatchFixIssues(issuesList: TriagedIssue[]) {
    if (!issuesList.length || !state?.active) return
    const uniqueKeys = Array.from(new Set(issuesList.flatMap((it) => it.keys)))
    inspect(null)
    setMenu('')
    setCut(null)
    setExpansion({ key: '', amount: 0 })
    setPrior(null)
    setHidden((old) => old.filter((k) => !uniqueKeys.includes(k)))
    setSelected(uniqueKeys.map((key) => ({ key })))
    setIssue(undefined)
    setPanel(true)
    if (innerWidth < 920) setTree(false)
    requestAnimationFrame(() => view.current?.fit('focus'))

    const lines = issuesList.slice(0, 15).map((it, i) => {
      const names = it.keys.map(partLabel).join(' ↔ ')
      return `${i + 1}. ${names}：${it.summaryText}`
    })
    const extra = issuesList.length > 15 ? `\n（其余 ${issuesList.length - 15} 项已随结构化清单附上）` : ''
    const promptText =
      `请批量修复以下 ${issuesList.length} 项工程检查问题，优先按退让向量与装配接口最小改动修正，保持其余无关零件与已确认豁免不变：\n` +
      lines.join('\n') +
      extra

    if (!canSend || state.job?.changing || !view.current) {
      setDraftInsert(promptText + '\n')
      toast('已将问题清单填入右侧对话输入框')
      return
    }
    const pose = view.current.nav.pose
    const ok = await act('design/send', {
      text: promptText,
      task: state.job?.id,
      reference: null,
      project: state.active,
      version: id || null,
      picks: uniqueKeys.map((key) => ({ key })),
      issue: null,
      issues: issuesList.map((it) => it.payload),
      hidden,
      view: {
        projection: pose.perspective ? 'perspective' : 'orthographic',
        style,
        eye: pose.eye,
        target: pose.target,
        zoom: pose.zoom,
        scale: pose.scale,
        relation: null,
        drive_value: 0,
        section: cut,
        transparent: ghost,
        explode,
        scope: scope?.key || null,
      },
      image: parts.length ? view.current.snapshot(theme === 'studio') : null,
    })
    if (ok) toast.success(`已将 ${issuesList.length} 项问题交给 AI 批量修复`)
  }

  function referenceCheck(members: string[], pair?: Pair) {
    inspect(null)
    setMenu('')
    setCut(null)
    setExpansion({ key: '', amount: 0 })
    setPrior(null)
    setHidden((old) => old.filter((k) => !members.includes(k)))
    setSelected(members.map((key) => ({ key })))
    setIssue(pair && checks?.token ? { ...pair, token: checks.token } : undefined)
    setPanel(true)
    if (innerWidth < 920) setTree(false)
    requestAnimationFrame(() => {
      view.current?.fit('focus')
      document.querySelector<HTMLTextAreaElement>('.entry textarea')?.focus()
    })
  }

  async function send(
    text: string,
    includeView: boolean,
    attachment: string,
    instanceScope?: 'shared' | 'fork',
  ) {
    const scene = view.current
    if (!scene || !canSend || !state || state.job?.changing) return false
    const pose = scene.nav.pose
    const dmuContext =
      workspaceMode === 'dmu'
        ? buildDmuContextPayload({
            study: dmuWs.selectedStudy,
            run: dmuWs.runDetail,
            activeCase: dmuWs.activeCase,
            frameIndex: dmuWs.activeFrameIndex,
            currentFrame: dmuWs.currentFrame,
            focusedParts: selected.map((s) => s.key),
            selectedIssue: dmuWs.selectedIssue,
          })
        : null
    return act('design/send', {
      text,
      task: state.job?.id,
      reference: attachment ? attachment.split(',')[1] : null,
      project: state.active,
      version: id || null,
      picks: selected.map(reference),
      instance_scope: instanceScope || null,
      issue: issue ? { token: issue.token, a: issue.a, b: issue.b } : null,
      dmu_context: dmuContext,
      hidden,
      view: {
        projection: pose.perspective ? 'perspective' : 'orthographic',
        style,
        eye: pose.eye,
        target: pose.target,
        zoom: pose.zoom,
        scale: pose.scale,
        relation: inspection?.id || null,
        drive_value: inspection?.value || 0,
        section: cut,
        transparent: ghost,
        explode,
        scope: scope?.key || null,
      },
      image: includeView && parts.length ? scene.snapshot(theme === 'studio') : null,
    })
  }

  useEffect(() => {
    view.current?.update({
      mode: filter,
      hidden,
      inspection,
      dmuPoses: workspaceMode === 'dmu' ? dmuWs.currentFrame?.cluster_poses || null : null,
      picks: inspection ? [] : geometry,
      scope,
      style,
      grid,
      ghost,
      cut,
      dark: theme === 'studio',
      explode,
    })
  }, [
    filter,
    hidden,
    geometry,
    scope,
    style,
    grid,
    ghost,
    cut,
    theme,
    explode,
    id,
    inspection,
    workspaceMode,
    dmuWs.currentFrame,
  ])

  useEffect(() => {
    const scene = view.current
    if (!scene) return
    return scene.showOverlap(issue?.mesh)
  }, [id, issue?.mesh])

  useEffect(() => {
    if (frame) {
      view.current?.fit('fit', false)
      setFrame(false)
    }
  }, [frame])

  function go(v: Fit) {
    view.current?.fit(v)
    setMenu('')
  }

  function hide(node: TreeItem) {
    inspect(null)
    const branch = new Set(node.leaves)
    const others = hidden.filter((key) => !branch.has(key))
    const show = node.leaves.every((key) => hidden.includes(key))
    setHidden(show ? others : [...others, ...node.leaves])
    if (!show) {
      setSelected((old) => old.filter((h) => !byKey.get(h.key)?.leaves.every((k) => branch.has(k))))
      if (refs.some((h) => branch.has(h.key))) begin(command, preset)
    }
  }

  function isolate() {
    inspect(null)
    if (prior) {
      setHidden(prior)
      setPrior(null)
    } else if (picks.length) {
      setPrior(hidden)
      const members = new Set(geometry.map((g) => g.key))
      setHidden(parts.filter((p) => !members.has(p.key)).map((p) => p.key))
    }
    setFrame(true)
  }

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPalette((v) => !v)
        return
      }
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes((e.target as HTMLElement).tagName)) return
      if (e.key === 'Tab') {
        e.preventDefault()
        const anyOpen = tree || panel
        setTree(!anyOpen)
        setPanel(!anyOpen)
        return
      }
      if (e.key === 'Escape') {
        if (palette) setPalette(false)
        else if (menu) setMenu('')
        else if (measuring) changeTool(false)
        else {
          clear()
          setMulti(false)
        }
        return
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return
      if (/^[0-4]$/.test(e.key)) setFilter(filters[Number(e.key)].value)
      if (e.key.toLowerCase() === 'f') go('fit')
      if (e.key === 'End' || e.key === 'Home') {
        e.preventDefault()
        go(e.key === 'End' ? 'iso' : 'tri')
      }
      if (e.key.toLowerCase() === 'm') changeTool(!measuring)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })

  const showAll = () => {
    setPrior(null)
    setHidden([])
    setFrame(true)
  }

  const rightOpen = workspaceMode === 'dmu' ? !!state : measuring || (!!state && panel)
  useEffect(() => {
    const narrow = innerWidth <= 820
    view.current?.setInsets(tree && !narrow ? leftW + 18 : 0, rightOpen && !narrow ? rightW + 18 : 0)
  }, [tree, rightOpen, leftW, rightW, view])
  const dockStyle = {
    '--left-w': `${leftW}px`,
    '--right-w': `${rightW}px`,
    '--left-offset': tree ? `${leftW + 10}px` : '0px',
    '--right-offset': rightOpen ? `${rightW + 10}px` : '0px',
  } as CSSProperties

  const focusPartsInViewport = (partKeys: string[]) => {
    if (!partKeys.length) return
    setHidden((old) => old.filter((k) => !partKeys.includes(k)))
    setSelected(partKeys.map((key) => ({ key })))
    requestAnimationFrame(() => view.current?.fit('focus'))
  }

  const persistentDesignPanel = state ? (
    <DesignPanel
      key={state.active}
      issue={issue}
      clearIssue={clear}
      session={session}
      relation={
        inspection
          ? inspection.link.label ||
            title(inspection.link.a) +
              (inspection.link.b ? ' ↔ ' + title(inspection.link.b) : ' · 固定基准')
          : ''
      }
      clearRelation={() => inspect(null)}
      picks={selected}
      label={(h) => (issue ? partLabel(h.key) : partLabel(h.key) + ' · ' + describeHit(h))}
      drop={drop}
      ready={ready}
      displayedId={id}
      canSend={canSend}
      reviewing={reviewing}
      choosePart={(key) => {
        inspect(null)
        setIssue(undefined)
        setSelected([{ key }])
        setHidden((old) => old.filter((k) => k !== key))
        requestAnimationFrame(() => view.current?.fit('focus'))
      }}
      onPinCandidate={() => setFollowLive(false)}
      onRunDmu={(opts) => void handleRunDmu(opts)}
      onInferDmu={() => void handleInferDmu()}
      onSelectPose={(poseLabel, val) => {
        const joints = model.assembly?.joints || []
        let idx = joints.findIndex(
          (j) =>
            j.label &&
            (j.label === poseLabel || j.label.includes(poseLabel) || poseLabel.includes(j.label)),
        )
        if (idx < 0) idx = joints.findIndex((j) => j.kind === 'revolute' || j.kind === 'slider')
        if (idx >= 0) void jumpToJointPose(idx, val)
      }}
      draftInsert={draftInsert}
      onConsumeDraftInsert={() => setDraftInsert('')}
      switchView={() => showPriorDraft(reviewing ? '' : state.model.id)}
      close={() => setPanel(false)}
      send={send}
    />
  ) : null

  return (
    <Tooltip.Provider delayDuration={240}>
      <main
        style={dockStyle}
        className={
          theme +
          (workspaceMode === 'dmu' ? ' dmu-mode' : '') +
          (workspaceMode === 'dmu' && dmuWs.bottomCollapsed ? ' dmu-deck-collapsed' : '') +
          (measuring ? ' measuring' : panel ? ' designing' : '')
        }
        onPointerDown={(e) => {
          if (!(e.target as Element).closest('[data-menu]')) setMenu('')
        }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const file = e.dataTransfer.files[0]
          if (file && !loading && !busy) open(file)
        }}
      >
        {/* Full-bleed 100vw x 100vh 3D Stage */}
        <section className="model">
          <div ref={host} className="canvas" />
          {!tree && (
            <Tool title="展开零件树" shortcut="Tab" className="treeBtn chrome-bar" onClick={() => setTree(true)}>
              <PanelLeftOpen />
            </Tool>
          )}
          {(cut || explode > 0 || prior || inspection) && !menu && (
            <div className="effects">
              {inspection && (
                <button onClick={() => inspect(null)}>
                  退出关系预览
                  <X />
                </button>
              )}
              {cut && (
                <button onClick={() => setCut(null)}>
                  结束剖切
                  <X />
                </button>
              )}
              {explode > 0 && (
                <button onClick={() => setExplode(0)}>
                  收回爆炸
                  <RotateCcw />
                </button>
              )}
              {prior && (
                <button onClick={isolate}>
                  结束隔离
                  <X />
                </button>
              )}
            </div>
          )}
          {reviewing && !measuring && (
            <div className="effects">
              <button onClick={() => showPriorDraft('')}>
                上一稿 · 返回候选
                <X />
              </button>
            </div>
          )}
          {!loading && !parts.length && !state?.job && (
            <div className="empty-model">
              <Box />
              <strong>空白工程画布</strong>
              <button
                onClick={() => {
                  setPanel(true)
                  changeTool(false)
                  requestAnimationFrame(() =>
                    document.querySelector<HTMLTextAreaElement>('.entry textarea')?.focus(),
                  )
                }}
              >
                在设计副驾描述需求，或按 ⌘K 打开示例
              </button>
            </div>
          )}
          {state?.job && !panel && (
            <button className="notice" onClick={() => setPanel(true)}>
              <LoaderCircle className="spin" />
              {state.job.status}
            </button>
          )}
          {loading && (
            <div className="notice">
              <LoaderCircle className="spin" />
              正在读取 STEP 几何
            </div>
          )}
          {!!picks.length && !measuring && !inspection && (
            <div className="selectionBar">
              <HitIcon hit={picks[0]} />
              <span>
                {picks.length > 1
                  ? '已选择 ' + picks.length + ' 项'
                  : title(picks[0].key) + ' · ' + describeHit(picks[0])}
              </span>
              {canAlign && (
                <Tool title="对正所选面" onClick={() => go('normal')}>
                  <View />
                </Tool>
              )}
              <Tool title="聚焦所选" onClick={() => go('focus')}>
                <Focus />
              </Tool>
              {parts.length > 1 && (
                <Tool title={prior ? '结束隔离' : '隔离所选'} onClick={isolate}>
                  <Scan />
                </Tool>
              )}
              {singleSelectedLeaf && !reviewing && !playbackRevision && (
                <Tool
                  title="编辑零件材质与颜色"
                  active={showAppearance}
                  onClick={() =>
                    setAppearanceDismissed(showAppearance ? singleSelectedLeaf.key : '')
                  }
                >
                  <Palette />
                </Tool>
              )}
              <Tool title="清除选择" shortcut="Esc" onClick={clear}>
                <X />
              </Tool>
            </div>
          )}
          {showAppearance && singleSelectedLeaf && state?.active && id && (
            <div
              style={{
                position: 'absolute',
                left: 'calc(var(--left-offset, 0px) + 12px)',
                bottom: 42,
                zIndex: 15,
                width: 272,
                maxWidth: 'calc(100vw - 24px)',
              }}
            >
              <AppearancePanel
                part={singleSelectedLeaf}
                project={state.active}
                version={id}
                disabled={pending || reviewing || !!playbackRevision}
                onApplied={(updatedPart) => {
                  const nextParts = model.parts.map((p) => (p.key === updatedPart.key ? updatedPart : p))
                  view.current?.syncPartAppearances(nextParts)
                  setModel((prev) => ({ ...prev, parts: nextParts }))
                }}
                onClose={() => setAppearanceDismissed(singleSelectedLeaf.key)}
                onError={notifyError}
              />
            </div>
          )}
          {measuring && inspection && Math.abs(inspection.value) > 1e-4 && (
            <div className="effects">
              <button
                onClick={() => {
                  if (activeJointIdx >= 0) void jumpToJointPose(activeJointIdx, 0)
                }}
              >
                当前测量姿态：{inspection.value >= 0 ? '+' : ''}
                {inspection.value.toFixed(2)}
                {inspection.link.kind === 'revolute' ? '°' : ' mm'} · 切回零位 0
                <RotateCcw />
              </button>
            </div>
          )}
          {workspaceMode === 'design' &&
            inspection &&
            activeJointIdx >= 0 &&
            (inspection.link.kind === 'revolute' || inspection.link.kind === 'slider') &&
            !evolutionOpen && (
              <MotionScrubber
                jointLabel={inspection.link.label || `运动副 #${activeJointIdx}`}
                unit={inspection.link.kind === 'revolute' ? 'deg' : 'mm'}
                range={
                  inspection.link.limits ||
                  (inspection.link.kind === 'revolute' ? [-90, 90] : [-25, 25])
                }
                value={inspection.value}
                sweep={activeSweep}
                dynamics={activeDynamics}
                runningDmu={isDmuRunning}
                envelopeVisible={dmuEnvelopeVisible}
                partLabel={partLabel}
                onChangeValue={(val) => void jumpToJointPose(activeJointIdx, val)}
                onToggleEnvelope={() => setDmuEnvelopeVisible((v) => !v)}
                onRunSweep={() =>
                  void handleRunDmu({
                    joint: activeJointIdx,
                    sweep: true,
                    find_stop: true,
                    envelope: true,
                    dynamics: { rpm: 30 },
                  })
                }
                onCitePoseIssue={(chipText, pairKeys) => {
                  if (pairKeys) {
                    setSelected(pairKeys.map((k) => ({ key: k })))
                  }
                  setDraftInsert(chipText)
                  setPanel(true)
                  requestAnimationFrame(() =>
                    document.querySelector<HTMLTextAreaElement>('.entry textarea')?.focus(),
                  )
                }}
                onClose={() => inspect(null)}
              />
            )}
          {evolutionOpen && evolutionSteps.length > 0 && (
            <EvolutionPlayer
              steps={evolutionSteps}
              activeIndex={playbackIndex}
              playing={playbackPlaying}
              speed={playbackSpeed}
              exporting={exportingVideo}
              exportProgress={exportProgress}
              onSelectIndex={(idx) => {
                setPlaybackPlaying(false)
                setPlaybackIndex(idx)
              }}
              onTogglePlay={() => setPlaybackPlaying((v) => !v)}
              onChangeSpeed={setPlaybackSpeed}
              onExportVideo={() => void handleExportVideo()}
              onExit={() => {
                setPlaybackPlaying(false)
                setEvolutionOpen(false)
              }}
            />
          )}
          <ViewCubeOverlay go={go} back={() => view.current?.nav.back()} />
          <footer className="statusbar">
            <span className="status-hints">
              <MousePointer2 />
              {measuring ? '测量 · 选择' + modeName(filter) : '左键旋转 · 右键平移 · 滚轮缩放'}
              <span>
                <kbd>Shift</kbd> 多选
              </span>
              <span>
                <kbd>Tab</kbd> 纯净视口
              </span>
              <span>
                <kbd>⌘K</kbd> 命令
              </span>
            </span>
            <i />
            <span className="status-telemetry">
              {locked.length > 0 && (
                <span className="locked-pill">
                  <Lock style={{ width: 11, height: 11 }} />
                  锁定 {locked.length}
                </span>
              )}
              <span>
                {parts.length - hidden.length} / {parts.length} 件
              </span>
              <em />
              <span>mm</span>
            </span>
          </footer>
        </section>

        {/* Single Unified Precision Top Header */}
        <Header
          {...{
            model,
            session,
            menu,
            choose,
            setMenu,
            reviewing,
            selection,
            theme,
            setTheme,
            ghost,
            setGhost,
            grid,
            setGrid,
            panel,
            setPanel,
            setTree,
            loading,
            open,
            reimport,
            parts,
            cut,
            setCut,
            scope,
            explode,
            setExplode,
            style,
            setStyle,
            perspective,
          }}
          toggleProjection={() => view.current?.nav.toggle()}
          fit={() => go('fit')}
          openPalette={() => setPalette(true)}
          renderSettings={renderSettings}
          onChangeRenderSettings={handleChangeRenderSettings}
          onExportRenderImage={() => void handleExportRenderImage()}
          evolutionCount={evolutionSteps.length}
          evolutionOpen={evolutionOpen}
          onToggleEvolution={() => {
            if (evolutionOpen) {
              setPlaybackPlaying(false)
              setEvolutionOpen(false)
            } else if (evolutionSteps.length > 0) {
              setPlaybackIndex(evolutionSteps.length - 1)
              setEvolutionOpen(true)
            }
          }}
          workspaceMode={workspaceMode}
          onChangeWorkspaceMode={switchWorkspaceMode}
        />

        {workspaceMode === 'dmu' && state?.active && (
          <DmuCommandBar
            project={state.active}
            dmu={dmuWs}
            onExitDmu={() => switchWorkspaceMode('design')}
          />
        )}

        {workspaceMode === 'dmu' && state?.active && (
          <DmuBottomDeck dmu={dmuWs} partLabel={partLabel} />
        )}

        {/* Floating Resizable Left Dock (Design Tree OR DMU 4-Tab Dock) */}
        {tree && workspaceMode === 'dmu' && (
          <DmuLeftDock
            project={state?.active || ''}
            dmu={dmuWs}
            leftW={leftW}
            setLeftW={setLeftW}
            resetLeftW={resetLeftW}
            partLabel={partLabel}
            assemblyTreeNode={
              <ModelTree
                {...{
                  roots,
                  parts,
                  assembly: liveAssembly || undefined,
                  getMesh,
                  meshVersion,
                  expanded,
                  setExpanded,
                  hidden,
                  locked,
                  onToggleLock: !reviewing ? toggleLock : undefined,
                  keys,
                  select,
                  hide,
                  multi,
                  setTree,
                }}
              />
            }
            hiddenCount={hidden.length}
            priorActive={!!prior}
            hasPicks={!!picks.length}
            partsCount={parts.length}
            onShowAll={showAll}
            onIsolate={isolate}
            onCollapse={() => setTree(false)}
            onFocusParts={focusPartsInViewport}
            onInferDmu={handleInferDmu}
            onConfirmRelations={handleConfirmDmuRelations}
            onResetRelations={handleResetDmuRelations}
            onAiInferRelations={(snap) => void handleAiInferRelations(snap)}
            onUpdateJointKind={handleUpdateJointKind}
          />
        )}
        {tree && workspaceMode === 'design' && (
          <aside className="dock">
            <div className="dock-inner">
              <div className="treehead">
                <SegmentedPill
                  value={list}
                  onChange={(next) => {
                    setChecksOpen(false)
                    setList(next)
                  }}
                  ariaLabel="模型面板"
                  options={[
                    {
                      value: 'assembly',
                      label: assembly ? '装配' : '零件',
                      icon: assembly ? <Boxes /> : <Box />,
                    },
                    { value: 'selection', label: '已选 ' + picks.length, icon: <MousePointer2 /> },
                  ]}
                />
                <Tool title="收起零件树" shortcut="Tab" onClick={() => setTree(false)}>
                  <ChevronsLeft />
                </Tool>
              </div>
              {showChecks && target && (
                <ChecksPanel
                  model={activeDmu ? { ...target, dmu: activeDmu } : target}
                  beforeChecks={!reviewing ? state?.before?.checks : null}
                  open={checksOpen}
                  active={issue}
                  busy={pending || reviewing}
                  canFix={canSend && !state?.job?.changing}
                  toggle={() => setChecksOpen(!checksOpen)}
                  run={() => void act('geometry/check')}
                  choose={referenceCheck}
                  label={partLabel}
                  onExempt={(req) => void handleExemptCheck(req)}
                  onBatchFix={(list) => void handleBatchFixIssues(list)}
                  dmuRunning={isDmuRunning}
                  onRunDmu={(opts) => void handleRunDmu(opts)}
                  onCancelDmu={() => void handleCancelDmu()}
                  onJumpPose={(jIdx, val) => void jumpToJointPose(jIdx, val)}
                  dfaOverlayVisible={dmuDfaVisible}
                  onToggleDfaOverlay={() => setDmuDfaVisible((v) => !v)}
                />
              )}
              {!(showChecks && checksOpen) && (
                <>
                  <div className="rows">
                    {list === 'assembly' ? (
                      <ModelTree
                        {...{
                          roots,
                          parts,
                          assembly: model.assembly,
                          getMesh,
                          meshVersion,
                          expanded,
                          setExpanded,
                          hidden,
                          locked,
                          onToggleLock: !reviewing ? toggleLock : undefined,
                          keys,
                          select,
                          hide,
                          multi,
                          setTree,
                        }}
                      />
                    ) : (
                      <>
                        {!picks.length && <p>尚未选择对象</p>}
                        {picks.map((h, i) => (
                          <button key={identity(h)} className="choice" onClick={() => drop(i)}>
                            <HitIcon hit={h} />
                            {title(h.key)} · {describeHit(h)}
                            <i />
                            <X />
                          </button>
                        ))}
                      </>
                    )}
                  </div>
                  <AssemblyPanel
                    key={id}
                    project={state?.active || ''}
                    version={id}
                    assembly={liveAssembly}
                    parts={parts}
                    members={new Set(geometry.map((h) => h.key))}
                    active={inspection}
                    inspect={(v) => {
                      setIssue(undefined)
                      inspect(v)
                      if (v) {
                        setExpansion({ key: '', amount: 0 })
                        setMenu('')
                        setHidden((old) => old.filter((k) => k !== v.link.a && k !== v.link.b))
                      }
                    }}
                    disabled={measuring || pending || !model.complete || reviewing}
                    dmuRunning={isDmuRunning}
                    dmuReport={activeDmu}
                    onOpenDmuReport={() => setChecksOpen(true)}
                    onRunDmu={(opts) => void handleRunDmu(opts)}
                    onCancelDmu={() => void handleCancelDmu()}
                    onInferDmu={handleInferDmu}
                    onConfirmRelations={handleConfirmDmuRelations}
                    onResetRelations={handleResetDmuRelations}
                    onAiInferRelations={(snap) => void handleAiInferRelations(snap)}
                    onUpdateJointKind={handleUpdateJointKind}
                  />
                </>
              )}
              <div className="treeFoot">
                <button onClick={showAll} disabled={!hidden.length}>
                  <Eye />
                  全部显示
                </button>
                {parts.length > 1 && (
                  <button onClick={isolate} disabled={!prior && !picks.length}>
                    <Scan />
                    {prior ? '结束隔离' : '隔离所选'}
                  </button>
                )}
              </div>
            </div>
            <DockResizer side="right" width={leftW} onResize={setLeftW} onReset={resetLeftW} />
          </aside>
        )}

        {/* Floating Resizable Right Dock (DMU 3-Tab Dock OR Design Copilot Dock) */}
        {state && workspaceMode === 'dmu' && (
          <DmuRightDock
            project={state.active}
            dmu={dmuWs}
            parts={parts}
            picks={picks}
            partLabel={partLabel}
            rightW={rightW}
            setRightW={setRightW}
            resetRightW={resetRightW}
            aiHost={persistentDesignPanel}
            onFocusParts={focusPartsInViewport}
            onUpdateJointKind={handleUpdateJointKind}
            onSendQuickPrompt={(text, focus) => {
              if (focus?.length) focusPartsInViewport(focus)
              dmuWs.setRightTab('ai')
              if (canSend && !state.job?.changing) {
                void send(text, true, '')
              } else {
                setDraftInsert(text + '\n')
              }
            }}
          />
        )}
        {state && workspaceMode === 'design' && (
          <div hidden={!panel || measuring} className="assistant-dock">
            <DockResizer side="left" width={rightW} onResize={setRightW} onReset={resetRightW} />
            {persistentDesignPanel}
          </div>
        )}

        {/* Floating Resizable Right Measurement Panel */}
        {measuring && (
          <div className="assistant-dock">
            <DockResizer side="left" width={rightW} onResize={setRightW} onReset={resetRightW} />
            <MeasurePanel
              project={state?.active || ''}
              version={id}
              parts={parts}
              hits={refs}
              command={command}
              change={begin}
              preset={preset}
              drop={drop}
              close={() => changeTool(false)}
              viewer={view.current}
              exploded={explode > 0}
            />
          </div>
        )}

        <CommandPalette
          open={palette}
          onOpenChange={setPalette}
          parts={parts}
          focusPart={(key) => {
            inspect(null)
            setIssue(undefined)
            setHidden((old) => old.filter((k) => k !== key))
            setSelected([{ key }])
            requestAnimationFrame(() => view.current?.fit('focus'))
          }}
          goView={go}
          onMeasure={() => changeTool(!measuring)}
          onSection={() => {
            if (!parts.length) return
            if (cut) setCut(null)
            else {
              setCut({ axis: 'Z', offset: sectionMiddle('Z', parts), flip: false })
              setMenu('section')
            }
          }}
          onCheck={() => {
            if (showChecks) {
              setTree(true)
              setChecksOpen(true)
              void act('geometry/check')
            }
          }}
          onToggleTheme={() => setTheme(theme === 'studio' ? 'light' : 'studio')}
          theme={theme}
          onToggleGrid={() => setGrid(!grid)}
          onToggleGhost={() => setGhost(!ghost)}
          onToggleCopilot={() => {
            if (measuring) changeTool(false)
            setPanel(measuring || !panel)
          }}
          onOpenStep={() => document.querySelector<HTMLInputElement>('header input[type="file"]')?.click()}
          onToggleDmuWorkspace={() => switchWorkspaceMode(workspaceMode === 'dmu' ? 'design' : 'dmu')}
          onDmuInfer={parts.length >= 2 && id ? () => void handleInferDmu() : undefined}
          onDmuSweep={
            model.assembly?.joints?.length && id
              ? () => {
                  setTree(true)
                  setChecksOpen(true)
                  void handleRunDmu({ sweep: true, find_stop: true, envelope: true })
                }
              : undefined
          }
          onDmuDisassembly={
            parts.length >= 2 && id
              ? () => {
                  setTree(true)
                  setChecksOpen(true)
                  void handleRunDmu({ sweep: false, disassembly: true })
                }
              : undefined
          }
          onDmuDynamics={
            model.assembly?.joints?.length && id
              ? () => {
                  setTree(true)
                  setChecksOpen(true)
                  void handleRunDmu({ sweep: false, dynamics: { rpm: 30 } })
                }
              : undefined
          }
        />

        <Toaster position="bottom-center" theme={theme === 'studio' ? 'dark' : 'light'} richColors closeButton />
      </main>
    </Tooltip.Provider>
  )
}

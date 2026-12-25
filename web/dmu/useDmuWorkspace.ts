/** State hook & pure helpers for the EasyCAD Studio DMU Professional Workspace V2. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { json, type Point } from '../shared/types'
import type {
  DmuBottomTab,
  DmuCaseResult,
  DmuComparison,
  DmuContextPayload,
  DmuEventRecord,
  DmuInspectorTarget,
  DmuIssueRecord,
  DmuLeftTab,
  DmuRightTab,
  DmuRunDetail,
  DmuRunSummary,
  DmuSpectrumFrame,
  DmuStudy,
  DmuToolAccessResult,
  MechanismGraphData,
} from './types'

export type DmuKeepout = {
  key: string
  envelope_id: string
  run_id: string
  study_id?: string
  level: string
  source_parts: string[]
  safety_margin_mm: number
  bounds_mm?: [Point, Point] | null
  mesh_file?: string | null
  step_file?: string | null
  source_version_id?: string | null
  source_geometry_hash?: string | null
}

type WorkspacePayload = {
  ok: boolean
  project: string
  version: string
  mechanism: MechanismGraphData
  studies: DmuStudy[]
  runs: DmuRunSummary[]
  latest_run: DmuRunDetail | null
  keepouts: DmuKeepout[]
}

type FrameSliceResponse = {
  ok: boolean
  case_id: string
  frame_count: number
  offset: number
  limit: number
  frames: DmuSpectrumFrame[]
}

export function formatDriverPose(
  drivers: Record<string, number> | null | undefined,
  labels?: string[],
  units?: string[],
): string {
  if (!drivers) return '零位'
  const entries = Object.entries(drivers)
  if (!entries.length) return '零位'
  return entries
    .map(([k, v], idx) => {
      const rawLbl = labels?.[idx] || `J${k}`
      const lbl = rawLbl.length > 12 ? rawLbl.replace(/\s*[（(].*$/, '').trim() || rawLbl : rawLbl
      const u = units?.[idx] === 'mm' ? ' mm' : '°'
      return `${lbl}=${Number(v).toFixed(2)}${u}`
    })
    .join(' · ')
}

export function pickDefaultCaseId(cases?: DmuCaseResult[] | null): string {
  if (!cases?.length) return ''
  const firstSolved = cases.find((c) => (c.solved_count ?? 0) > 0)
  return (firstSolved || cases[0]).case_id || ''
}

export function classifyClearanceLevel(
  solved: boolean,
  hasCollision: boolean,
  minDist: number | null | undefined,
  warnMm = 2.0,
): 'unsolved' | 'clash' | 'warn' | 'safe' {
  if (!solved) return 'unsolved'
  if (hasCollision) return 'clash'
  if (minDist != null && minDist < warnMm) return 'warn'
  return 'safe'
}

export function pickNearestEvent(
  events: DmuEventRecord[],
  frameIndex: number,
): DmuEventRecord | null {
  if (!events.length) return null
  let best: DmuEventRecord | null = null
  let bestDelta = Infinity
  for (const ev of events) {
    const d = Math.abs(ev.frame_index - frameIndex)
    if (d < bestDelta) {
      bestDelta = d
      best = ev
    }
  }
  return bestDelta <= 1 ? best : null
}

export function buildDmuContextPayload(args: {
  study: DmuStudy | null
  run: DmuRunDetail | null
  activeCase: DmuCaseResult | null
  frameIndex: number
  currentFrame: DmuSpectrumFrame | null
  focusedParts: string[]
  selectedIssue: DmuIssueRecord | null
}): DmuContextPayload {
  const { study, run, activeCase, frameIndex, currentFrame, focusedParts, selectedIssue } = args
  return {
    workspace_mode: 'dmu',
    study_id: study?.id,
    study_name: study?.name,
    run_id: run?.id,
    run_seq_label: run?.seq_label,
    validity_status: run?.validity_status,
    engineering_status: run?.engineering_status,
    case_id: activeCase?.case_id,
    case_name: activeCase?.name,
    frame_index: frameIndex,
    driver_values: currentFrame?.drivers,
    min_distance_mm: currentFrame?.min_distance_mm ?? null,
    focused_parts: focusedParts,
    selected_issue: selectedIssue,
    design_locks: study?.design_locks ?? null,
  }
}

export function useDmuWorkspace({
  enabled,
  project,
  version,
  onError,
  onNotice,
}: {
  enabled: boolean
  project: string
  version: string
  onError: (msg: string) => void
  onNotice: (msg: string) => void
}) {
  const onErrorRef = useRef(onError)
  const onNoticeRef = useRef(onNotice)
  onErrorRef.current = onError
  onNoticeRef.current = onNotice

  const [loading, setLoading] = useState(false)
  const [executing, setExecuting] = useState(false)
  const [mechanism, setMechanism] = useState<MechanismGraphData | null>(null)
  const [studies, setStudies] = useState<DmuStudy[]>([])
  const [selectedStudyId, setSelectedStudyId] = useState('')
  const [runs, setRuns] = useState<DmuRunSummary[]>([])
  const [selectedRunId, setSelectedRunId] = useState('')
  const [runDetail, setRunDetail] = useState<DmuRunDetail | null>(null)
  const [keepouts, setKeepouts] = useState<DmuKeepout[]>([])

  const [activeCaseId, setActiveCaseId] = useState('')
  const [activeFrameIndex, setActiveFrameIndex] = useState(0)
  const [framesByCase, setFramesByCase] = useState<Record<string, Record<number, DmuSpectrumFrame>>>({})
  const fetchedChunksRef = useRef<Set<string>>(new Set())
  const pendingStudySaveRef = useRef<Promise<unknown>>(Promise.resolve())

  const [playing, setPlaying] = useState(false)
  const [playSpeed, setPlaySpeed] = useState<number>(1)

  const [leftTab, setLeftTab] = useState<DmuLeftTab>('mechanism')
  const [rightTab, setRightTab] = useState<DmuRightTab>('results')
  const [bottomTab, setBottomTab] = useState<DmuBottomTab>('timeline')
  const [bottomCollapsed, setBottomCollapsed] = useState(false)
  const [inspectorTarget, setInspectorTarget] = useState<DmuInspectorTarget>({ kind: 'study' })
  const [selectedIssue, setSelectedIssue] = useState<DmuIssueRecord | null>(null)

  const [comparison, setComparison] = useState<DmuComparison | null>(null)
  const [comparing, setComparing] = useState(false)
  const [generatingEnvelope, setGeneratingEnvelope] = useState(false)
  const [checkingTool, setCheckingTool] = useState(false)
  const [toolAccessResult, setToolAccessResult] = useState<DmuToolAccessResult | null>(null)

  const [visibleEnvelopeIds, setVisibleEnvelopeIds] = useState<string[]>([])
  const [visibleTrajectoryIds, setVisibleTrajectoryIds] = useState<string[]>([])
  const [visibleDfa, setVisibleDfa] = useState(false)

  const refresh = useCallback(
    async (preferRunId?: string) => {
      if (!project) return
      setLoading(true)
      try {
        const qs = new URLSearchParams({ project, ...(version ? { version } : {}) })
        const res = await json<WorkspacePayload>(`/api/dmu/workspace?${qs.toString()}`)
        setMechanism(res.mechanism)
        setStudies(res.studies || [])
        setRuns(res.runs || [])
        setKeepouts(res.keepouts || [])
        setSelectedStudyId((prev) => {
          if (prev && res.studies.some((s) => s.id === prev)) return prev
          return res.studies[0]?.id || ''
        })
        const nextRunId =
          preferRunId && res.runs.some((r) => r.id === preferRunId)
            ? preferRunId
            : res.latest_run?.id || res.runs[0]?.id || ''
        setSelectedRunId(nextRunId)
        if (nextRunId && res.latest_run && res.latest_run.id === nextRunId) {
          setRunDetail(res.latest_run)
          setActiveCaseId((prev) => {
            const matched = res.latest_run?.cases?.find((c) => c.case_id === prev)
            if (matched && ((matched.solved_count ?? 0) > 0 || !res.latest_run?.cases?.some((c) => (c.solved_count ?? 0) > 0))) {
              return prev
            }
            return pickDefaultCaseId(res.latest_run?.cases)
          })
        } else if (nextRunId) {
          const dqs = new URLSearchParams({ project, run_id: nextRunId, ...(version ? { version } : {}) })
          const det = await json<{ ok: boolean; run: DmuRunDetail }>(`/api/dmu/runs/detail?${dqs.toString()}`)
          setRunDetail(det.run)
          setActiveCaseId(pickDefaultCaseId(det.run.cases))
        } else {
          setRunDetail(null)
          setActiveCaseId('')
        }
      } catch (e) {
        onErrorRef.current((e as Error).message || '加载 DMU 工作区失败')
      } finally {
        setLoading(false)
      }
    },
    [project, version],
  )

  useEffect(() => {
    setInspectorTarget({ kind: 'study' })
    setSelectedIssue(null)
    setComparison(null)
    setToolAccessResult(null)
    setVisibleEnvelopeIds([])
    setVisibleTrajectoryIds([])
    setVisibleDfa(false)
  }, [project])

  useEffect(() => {
    if (!enabled || !project) return
    fetchedChunksRef.current.clear()
    setFramesByCase({})
    setActiveFrameIndex(0)
    setPlaying(false)
    void refresh()
  }, [enabled, project, version, refresh])

  const selectedStudy = useMemo(
    () => studies.find((s) => s.id === selectedStudyId) || studies[0] || null,
    [studies, selectedStudyId],
  )

  const activeCase = useMemo(
    () => runDetail?.cases?.find((c) => c.case_id === activeCaseId) || runDetail?.cases?.[0] || null,
    [runDetail, activeCaseId],
  )

  const frameCount = useMemo(() => {
    if (!activeCase) return 0
    return activeCase.frame_cache?.frame_count ?? activeCase.spectrum?.length ?? activeCase.samples_count ?? 0
  }, [activeCase])

  const ensureFrameChunk = useCallback(
    async (runId: string, caseId: string, frameIndex: number) => {
      if (!project || !runId || !caseId) return
      const chunkSize = 180
      const chunkOffset = Math.floor(Math.max(0, frameIndex) / chunkSize) * chunkSize
      const cacheKey = `${runId}:${caseId}:${chunkOffset}`
      if (fetchedChunksRef.current.has(cacheKey)) return
      fetchedChunksRef.current.add(cacheKey)
      try {
        const qs = new URLSearchParams({
          project,
          run_id: runId,
          case_id: caseId,
          offset: String(chunkOffset),
          limit: String(chunkSize),
          expand: 'true',
        })
        const slice = await json<FrameSliceResponse>(`/api/dmu/runs/frames?${qs.toString()}`)
        setFramesByCase((prev) => {
          const nextCase = { ...(prev[cacheKey.split(':').slice(0, 2).join(':')] || {}) }
          for (const fr of slice.frames || []) {
            if (fr.index != null) nextCase[fr.index] = fr
          }
          return { ...prev, [`${runId}:${caseId}`]: nextCase }
        })
      } catch {
        fetchedChunksRef.current.delete(cacheKey)
      }
    },
    [project],
  )

  useEffect(() => {
    if (!enabled || !runDetail?.id || !activeCase?.case_id || frameCount <= 0) return
    void ensureFrameChunk(runDetail.id, activeCase.case_id, activeFrameIndex)
  }, [enabled, runDetail?.id, activeCase?.case_id, activeFrameIndex, frameCount, ensureFrameChunk])

  useEffect(() => {
    if (!playing || frameCount < 2) return
    const ms = Math.max(25, Math.round(90 / Math.max(0.25, playSpeed)))
    const id = window.setInterval(() => {
      setActiveFrameIndex((prev) => (prev + 1 >= frameCount ? 0 : prev + 1))
    }, ms)
    return () => window.clearInterval(id)
  }, [playing, frameCount, playSpeed])

  const currentFrame: DmuSpectrumFrame | null = useMemo(() => {
    if (!activeCase || !runDetail) return null
    const cached = framesByCase[`${runDetail.id}:${activeCase.case_id}`]?.[activeFrameIndex]
    if (cached) return cached
    return activeCase.spectrum?.[activeFrameIndex] || null
  }, [activeCase, runDetail, framesByCase, activeFrameIndex])

  const selectRun = useCallback(
    async (runId: string) => {
      if (!project || !runId) return
      setSelectedRunId(runId)
      setPlaying(false)
      try {
        const qs = new URLSearchParams({ project, run_id: runId, ...(version ? { version } : {}) })
        const res = await json<{ ok: boolean; run: DmuRunDetail }>(`/api/dmu/runs/detail?${qs.toString()}`)
        setRunDetail(res.run)
        const nextCid = pickDefaultCaseId(res.run.cases)
        setActiveCaseId(nextCid)
        setActiveFrameIndex(0)
        setSelectedIssue(null)
      } catch (e) {
        onErrorRef.current((e as Error).message || '读取计算记录失败')
      }
    },
    [project, version],
  )

  const selectCase = useCallback((caseId: string, frameIndex = 0) => {
    setPlaying(false)
    setActiveCaseId(caseId)
    setActiveFrameIndex(Math.max(0, frameIndex))
  }, [])

  const seekFrame = useCallback(
    (frameIndex: number) => {
      const clamped = Math.max(0, Math.min(Math.max(0, frameCount - 1), Math.round(frameIndex)))
      setActiveFrameIndex(clamped)
    },
    [frameCount],
  )

  const createStudy = useCallback(
    async (name: string, description = '') => {
      if (!project) return null
      try {
        const res = await json<{ ok: boolean; study: DmuStudy }>('/api/dmu/studies/create', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
          body: JSON.stringify({ project, version: version || null, name, description }),
        })
        setStudies((prev) => [res.study, ...prev])
        setSelectedStudyId(res.study.id)
        setInspectorTarget({ kind: 'study' })
        setRightTab('properties')
        onNoticeRef.current(`已新建算例「${res.study.name}」`)
        return res.study
      } catch (e) {
        onErrorRef.current((e as Error).message || '新建算例失败')
        return null
      }
    },
    [project, version],
  )

  const updateStudy = useCallback(
    async (studyId: string, patch: Record<string, unknown>) => {
      if (!project || !studyId) return null
      const task = pendingStudySaveRef.current
        .catch(() => null)
        .then(async () => {
          const res = await json<{ ok: boolean; study: DmuStudy }>('/api/dmu/studies/update', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
            body: JSON.stringify({ project, study_id: studyId, patch }),
          })
          setStudies((prev) => prev.map((s) => (s.id === studyId ? res.study : s)))
          void refresh(selectedRunId || undefined)
          return res.study
        })
      pendingStudySaveRef.current = task
      try {
        return await task
      } catch (e) {
        onErrorRef.current((e as Error).message || '更新算例配置失败')
        return null
      }
    },
    [project, refresh, selectedRunId],
  )

  const duplicateStudy = useCallback(
    async (studyId: string, name?: string) => {
      if (!project || !studyId) return null
      try {
        const res = await json<{ ok: boolean; study: DmuStudy }>('/api/dmu/studies/duplicate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
          body: JSON.stringify({ project, study_id: studyId, name: name || null }),
        })
        setStudies((prev) => [res.study, ...prev])
        setSelectedStudyId(res.study.id)
        onNoticeRef.current(`已复制算例「${res.study.name}」`)
        return res.study
      } catch (e) {
        onErrorRef.current((e as Error).message || '复制算例失败')
        return null
      }
    },
    [project],
  )

  const deleteStudy = useCallback(
    async (studyId: string) => {
      if (!project || !studyId) return false
      try {
        await json('/api/dmu/studies/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
          body: JSON.stringify({ project, study_id: studyId }),
        })
        setStudies((prev) => {
          const next = prev.filter((s) => s.id !== studyId)
          if (selectedStudyId === studyId) setSelectedStudyId(next[0]?.id || '')
          return next
        })
        onNoticeRef.current('已删除算例')
        return true
      } catch (e) {
        onErrorRef.current((e as Error).message || '删除算例失败')
        return false
      }
    },
    [project, selectedStudyId],
  )

  const executeStudy = useCallback(
    async (incremental = true) => {
      if (!project || !version || !selectedStudy?.id || executing) return null
      setExecuting(true)
      setPlaying(false)
      try {
        // Ensure any in-flight precision/mode/driver/case update finishes before execution reads the study
        await pendingStudySaveRef.current.catch(() => null)
        const res = await json<{ ok: boolean; run: DmuRunDetail }>('/api/dmu/runs/execute', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
          body: JSON.stringify({
            project,
            version,
            study_id: selectedStudy.id,
            incremental,
          }),
        })
        const run = res.run
        if (run.execution_status === 'cancelled') {
          onNoticeRef.current(`算例 ${run.seq_label} 已中止`)
        } else {
          setRunDetail(run)
          setSelectedRunId(run.id)
          setActiveCaseId(pickDefaultCaseId(run.cases))
          setActiveFrameIndex(0)
          setRightTab('results')
          fetchedChunksRef.current.clear()
          setFramesByCase({})
          if (run.envelopes?.length) {
            setVisibleEnvelopeIds(run.envelopes.map((e) => e.id))
          }
          onNoticeRef.current(
            run.reused_frames_from
              ? `${run.seq_label} 秒级重评完成（复用缓存帧）`
              : `${run.seq_label} 计算完成 · ${run.engineering_status === 'pass' ? '工程通过' : run.engineering_status === 'warning' ? '存在预警' : '检出问题'}`,
          )
        }
        await refresh(run.id)
        return run
      } catch (e) {
        onErrorRef.current((e as Error).message || '执行 DMU 算例失败')
        return null
      } finally {
        setExecuting(false)
      }
    },
    [project, version, selectedStudy?.id, executing, refresh],
  )

  const cancelExecution = useCallback(async () => {
    if (!project || !version) return
    try {
      await json('/api/dmu/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({ project, version }),
      })
      onNoticeRef.current('正在中止 DMU 算例计算…')
    } catch (e) {
      onErrorRef.current((e as Error).message || '中止计算失败')
    }
  }, [project, version])

  const compareRunsAction = useCallback(
    async (baseRunId: string, targetRunId: string) => {
      if (!project || !baseRunId || !targetRunId) return null
      setComparing(true)
      try {
        const res = await json<{ ok: boolean; comparison: DmuComparison }>('/api/dmu/runs/compare', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
          body: JSON.stringify({ project, base_run_id: baseRunId, target_run_id: targetRunId }),
        })
        setComparison(res.comparison)
        setRightTab('results')
        return res.comparison
      } catch (e) {
        onErrorRef.current((e as Error).message || '跨 Run 对比失败')
        return null
      } finally {
        setComparing(false)
      }
    },
    [project],
  )

  const generateEnvelope = useCallback(
    async (opts: {
      level: 'L1' | 'L2' | 'L3'
      parts: string[]
      safety_margin_mm: number
      mount_keepout: boolean
    }) => {
      if (!project || !version || !runDetail?.id || !opts.parts.length) return null
      setGeneratingEnvelope(true)
      try {
        const res = await json<{ ok: boolean; envelope: NonNullable<DmuRunDetail['envelopes']>[number] }>(
          '/api/dmu/runs/envelope',
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
            body: JSON.stringify({
              project,
              version,
              run_id: runDetail.id,
              case_id: activeCase?.case_id || null,
              ...opts,
            }),
          },
        )
        setVisibleEnvelopeIds((prev) => (prev.includes(res.envelope.id) ? prev : [...prev, res.envelope.id]))
        await refresh(runDetail.id)
        onNoticeRef.current(`已生成 ${res.envelope.level} 运动包络体${opts.mount_keepout ? '并挂载为防撞禁区' : ''}`)
        return res.envelope
      } catch (e) {
        onErrorRef.current((e as Error).message || '生成运动包络失败')
        return null
      } finally {
        setGeneratingEnvelope(false)
      }
    },
    [project, version, runDetail?.id, activeCase?.case_id, refresh],
  )

  const checkToolAccess = useCallback(
    async (opts: {
      target_part: string
      origin: Point
      axis: Point
      tool_kind: 'wrench_sector' | 'socket'
      head_radius_mm: number
      tool_length_mm: number
      tool_thickness_mm: number
      sweep_deg: number
    }) => {
      if (!project || !version) return null
      setCheckingTool(true)
      try {
        const res = await json<{ ok: boolean; result: DmuToolAccessResult }>(
          '/api/dmu/reachability/tool_access',
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
            body: JSON.stringify({ project, version, ...opts }),
          },
        )
        setToolAccessResult(res.result)
        onNoticeRef.current(res.result.accessible ? '工具空间可达（无障碍）' : `工具旋转受阻（${res.result.blockers.length} 件阻挡）`)
        return res.result
      } catch (e) {
        onErrorRef.current((e as Error).message || '工具空间可达性检查失败')
        return null
      } finally {
        setCheckingTool(false)
      }
    },
    [project, version],
  )

  const toggleEnvelopeVisibility = useCallback((envId: string) => {
    setVisibleEnvelopeIds((prev) => (prev.includes(envId) ? prev.filter((x) => x !== envId) : [...prev, envId]))
  }, [])

  const toggleTrajectoryVisibility = useCallback((sensorId: string) => {
    setVisibleTrajectoryIds((prev) => (prev.includes(sensorId) ? prev.filter((x) => x !== sensorId) : [...prev, sensorId]))
  }, [])

  return {
    loading,
    executing,
    mechanism,
    studies,
    selectedStudy,
    selectedStudyId,
    setSelectedStudyId,
    runs,
    selectedRunId,
    runDetail,
    keepouts,
    activeCase,
    activeCaseId,
    activeFrameIndex,
    frameCount,
    currentFrame,
    playing,
    setPlaying,
    playSpeed,
    setPlaySpeed,
    leftTab,
    setLeftTab,
    rightTab,
    setRightTab,
    bottomTab,
    setBottomTab,
    bottomCollapsed,
    setBottomCollapsed,
    inspectorTarget,
    setInspectorTarget,
    selectedIssue,
    setSelectedIssue,
    comparison,
    comparing,
    generatingEnvelope,
    checkingTool,
    toolAccessResult,
    visibleEnvelopeIds,
    toggleEnvelopeVisibility,
    visibleTrajectoryIds,
    toggleTrajectoryVisibility,
    visibleDfa,
    setVisibleDfa,
    refresh,
    selectRun,
    selectCase,
    seekFrame,
    createStudy,
    updateStudy,
    duplicateStudy,
    deleteStudy,
    executeStudy,
    cancelExecution,
    compareRuns: compareRunsAction,
    generateEnvelope,
    checkToolAccess,
  }
}

export type DmuWorkspaceControl = ReturnType<typeof useDmuWorkspace>

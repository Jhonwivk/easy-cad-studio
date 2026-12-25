/** Bottom 4-Mode Metrological Analysis Deck (Timeline, XY Curves, 2D Parameter Heatmap, Load Cases Table). */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ChevronDown,
  ChevronUp,
  Grid,
  LineChart,
  Pause,
  Play,
  RotateCcw,
  SkipBack,
  SkipForward,
  SlidersHorizontal,
  Table2,
} from 'lucide-react'
import type { DmuBottomTab } from './types'
import { classifyClearanceLevel, formatDriverPose, type DmuWorkspaceControl } from './useDmuWorkspace'

const TABS: Array<{ id: DmuBottomTab; label: string; icon: typeof SlidersHorizontal }> = [
  { id: 'timeline', label: '时间轴', icon: SlidersHorizontal },
  { id: 'charts', label: '工程曲线', icon: LineChart },
  { id: 'heatmap', label: '参数热图', icon: Grid },
  { id: 'cases', label: '工况矩阵', icon: Table2 },
]

export function DmuBottomDeck({
  dmu,
  partLabel,
}: {
  dmu: DmuWorkspaceControl
  partLabel: (key: string) => string
}) {
  const {
    runDetail,
    activeCase,
    activeFrameIndex,
    frameCount,
    currentFrame,
    playing,
    setPlaying,
    playSpeed,
    setPlaySpeed,
    bottomTab,
    setBottomTab,
    bottomCollapsed,
    setBottomCollapsed,
    selectCase,
    seekFrame,
  } = dmu

  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [selectedSensorId, setSelectedSensorId] = useState('')
  const [draggingTimeline, setDraggingTimeline] = useState(false)

  const cases = runDetail?.cases || []
  const spectrum = activeCase?.spectrum || []
  const events = activeCase?.events || []
  const sensors = activeCase ? runDetail?.sensors_by_case?.[activeCase.case_id] || [] : []
  const scalarSensors = useMemo(
    () => sensors.filter((s) => s.values?.some((v) => v != null)),
    [sensors],
  )
  const activeSensor = useMemo(
    () => scalarSensors.find((s) => s.id === selectedSensorId) || scalarSensors[0] || null,
    [scalarSensors, selectedSensorId],
  )

  // Paint metrological timeline canvas (clearance band + unsolved hatching + events + playhead)
  useEffect(() => {
    if (bottomCollapsed || bottomTab !== 'timeline') return
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const W = Math.max(240, Math.round(rect.width || 600))
    const H = Math.max(80, Math.round(rect.height || 140))
    const dpr = Math.min(2, window.devicePixelRatio || 1)
    canvas.width = W * dpr
    canvas.height = H * dpr
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, W, H)

    const padL = 44
    const padR = 16
    const padT = 18
    const padB = 26
    const plotW = Math.max(40, W - padL - padR)
    const plotH = Math.max(30, H - padT - padB)
    const n = Math.max(1, frameCount)
    const xOf = (idx: number) => padL + (n <= 1 ? 0 : (idx / (n - 1)) * plotW)

    // Subtle grid lines
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.18)'
    ctx.lineWidth = 1
    for (let g = 0; g <= 4; g++) {
      const y = padT + (plotH * g) / 4
      ctx.beginPath()
      ctx.moveTo(padL, y)
      ctx.lineTo(padL + plotW, y)
      ctx.stroke()
    }

    if (spectrum.length) {
      const dists = spectrum.map((f) => (f.min_distance_mm != null ? Math.min(f.min_distance_mm, 30) : null))
      const maxD = Math.max(4, ...dists.filter((d): d is number => d != null))
      const yOf = (d: number) => padT + plotH - (Math.max(0, Math.min(maxD, d)) / maxD) * plotH

      // Bottom status ribbon (10px strip)
      const stripY = padT + plotH + 6
      const cellW = Math.max(2, plotW / Math.max(1, spectrum.length))
      for (let i = 0; i < spectrum.length; i++) {
        const f = spectrum[i]
        const lvl = classifyClearanceLevel(f.solved, f.has_collision, f.min_distance_mm)
        ctx.fillStyle =
          lvl === 'clash'
            ? '#ef4444'
            : lvl === 'warn'
              ? '#f59e0b'
              : lvl === 'unsolved'
                ? '#64748b'
                : '#10b981'
        ctx.fillRect(xOf(i) - cellW / 2, stripY, cellW + 0.5, 8)
      }

      // Clearance sparkline curve
      ctx.strokeStyle = '#38bdf8'
      ctx.lineWidth = 1.8
      ctx.beginPath()
      let started = false
      for (let i = 0; i < spectrum.length; i++) {
        const d = dists[i]
        if (!spectrum[i].solved || d == null) {
          started = false
          continue
        }
        const x = xOf(i)
        const y = yOf(d)
        if (!started) {
          ctx.moveTo(x, y)
          started = true
        } else {
          ctx.lineTo(x, y)
        }
      }
      ctx.stroke()

      // Y-axis tick labels
      ctx.fillStyle = '#94a3b8'
      ctx.font = '10px ui-monospace, SFMono-Regular, Menlo, monospace'
      ctx.textAlign = 'right'
      ctx.textBaseline = 'middle'
      ctx.fillText(`${maxD.toFixed(0)}mm`, padL - 5, padT + 2)
      ctx.fillText('0mm', padL - 5, padT + plotH)
    }

    // Event diamonds
    for (const ev of events) {
      const ex = xOf(ev.frame_index)
      const ey = padT + 7
      ctx.fillStyle =
        ev.severity === 'critical' ? '#ef4444' : ev.severity === 'warning' ? '#f59e0b' : '#22d3ee'
      ctx.beginPath()
      ctx.moveTo(ex, ey - 5)
      ctx.lineTo(ex + 5, ey)
      ctx.lineTo(ex, ey + 5)
      ctx.lineTo(ex - 5, ey)
      ctx.closePath()
      ctx.fill()
    }

    // Playhead cursor
    if (frameCount > 0) {
      const px = xOf(activeFrameIndex)
      ctx.strokeStyle = '#f59e0b'
      ctx.lineWidth = 1.8
      ctx.beginPath()
      ctx.moveTo(px, padT - 6)
      ctx.lineTo(px, padT + plotH + 15)
      ctx.stroke()

      ctx.fillStyle = '#f59e0b'
      ctx.beginPath()
      ctx.arc(px, padT - 6, 3.5, 0, Math.PI * 2)
      ctx.fill()
    }
  }, [bottomCollapsed, bottomTab, spectrum, events, frameCount, activeFrameIndex])

  function scrubFromPointer(clientX: number) {
    const canvas = canvasRef.current
    if (!canvas || frameCount <= 0) return
    const rect = canvas.getBoundingClientRect()
    const padL = 44
    const padR = 16
    const plotW = Math.max(40, rect.width - padL - padR)
    const frac = Math.max(0, Math.min(1, (clientX - rect.left - padL) / plotW))
    setPlaying(false)
    seekFrame(Math.round(frac * Math.max(0, frameCount - 1)))
  }

  // Build XY SVG curve data
  const chartData = useMemo(() => {
    const W = 680
    const H = 132
    const padL = 48
    const padR = 16
    const padT = 12
    const padB = 22
    const plotW = W - padL - padR
    const plotH = H - padT - padB

    if (activeSensor && activeSensor.values?.length) {
      const vals = activeSensor.values
      const valid = vals.filter((v): v is number => v != null && Number.isFinite(v))
      if (!valid.length) return null
      const vmin = Math.min(...valid)
      const vmax = Math.max(...valid)
      const span = Math.max(1e-6, vmax - vmin)
      const pts: string[] = []
      const n = Math.max(1, vals.length)
      for (let i = 0; i < vals.length; i++) {
        const v = vals[i]
        if (v == null || !Number.isFinite(v)) continue
        const x = padL + (n <= 1 ? 0 : (i / (n - 1)) * plotW)
        const y = padT + plotH - ((v - vmin) / span) * plotH
        pts.push(`${x.toFixed(1)},${y.toFixed(1)}`)
      }
      const curX = padL + (n <= 1 ? 0 : (activeFrameIndex / (n - 1)) * plotW)
      return {
        W,
        H,
        padL,
        padT,
        plotW,
        plotH,
        pts: pts.join(' '),
        vmin,
        vmax,
        unit: activeSensor.unit,
        label: activeSensor.name,
        curX,
        count: n,
      }
    }
    if (!spectrum.length) return null
    const valid = spectrum
      .map((s) => s.min_distance_mm)
      .filter((v): v is number => v != null && Number.isFinite(v))
    if (!valid.length) return null
    const vmin = 0
    const vmax = Math.max(2, ...valid)
    const n = Math.max(1, spectrum.length)
    const pts = spectrum
      .map((s, i) => {
        if (!s.solved || s.min_distance_mm == null) return null
        const x = padL + (n <= 1 ? 0 : (i / (n - 1)) * plotW)
        const y = padT + plotH - ((s.min_distance_mm - vmin) / (vmax - vmin)) * plotH
        return `${x.toFixed(1)},${y.toFixed(1)}`
      })
      .filter((p): p is string => !!p)
      .join(' ')
    const curX = padL + (n <= 1 ? 0 : (activeFrameIndex / (n - 1)) * plotW)
    return {
      W,
      H,
      padL,
      padT,
      plotW,
      plotH,
      pts,
      vmin,
      vmax,
      unit: 'mm',
      label: '最小动态间隙',
      curX,
      count: n,
    }
  }, [activeSensor, spectrum, activeFrameIndex])

  // Build 2D parameter grid for heatmap tab (supports both canonical backend `heatmap.cells` and legacy `grid_cells`)
  const heatmapGrid = useMemo(() => {
    const hm = activeCase?.heatmap
    const hmCells = hm?.cells || []
    const legacyCells = activeCase?.grid_cells || []
    const dKeys = (hm?.drivers || activeCase?.drivers || []).map(String)
    if (dKeys.length < 2) return null

    type UnifiedCell = {
      frame_index: number
      v0: number
      v1: number
      solved: boolean
      has_collision: boolean
      min_distance_mm?: number | null
      min_pair?: [string, string] | null
      overlap_mm3: number
    }

    const normalized: UnifiedCell[] = []
    if (hmCells.length > 0) {
      for (const c of hmCells) {
        if (!Array.isArray(c.values) || c.values.length < 2) continue
        normalized.push({
          frame_index: c.frame_index,
          v0: Number(c.values[0]),
          v1: Number(c.values[1]),
          solved: c.solved,
          has_collision: c.has_collision,
          min_distance_mm: c.min_distance_mm,
          min_pair: c.min_pair,
          overlap_mm3: c.overlap_mm3,
        })
      }
    } else if (legacyCells.length > 0) {
      for (const c of legacyCells) {
        normalized.push({
          frame_index: c.frame_index,
          v0: Number(c.drivers[dKeys[0]]),
          v1: Number(c.drivers[dKeys[1]]),
          solved: c.solved,
          has_collision: c.has_collision,
          min_distance_mm: c.min_distance_mm,
          min_pair: c.min_pair,
          overlap_mm3: c.overlap_mm3,
        })
      }
    }
    if (!normalized.length) return null

    const rowVals = Array.from(new Set(normalized.map((c) => c.v0))).sort((a, b) => a - b)
    const colVals = Array.from(new Set(normalized.map((c) => c.v1))).sort((a, b) => a - b)
    const byCoord = new Map<string, UnifiedCell>()
    for (const c of normalized) {
      byCoord.set(`${c.v0}|${c.v1}`, c)
    }
    const rawL0 = hm?.labels?.[0] || activeCase?.driver_labels?.[0] || `J${dKeys[0]}`
    const rawL1 = hm?.labels?.[1] || activeCase?.driver_labels?.[1] || `J${dKeys[1]}`
    const baseL0 = rawL0.replace(/\s*[（(].*$/, '').trim() || rawL0
    const baseL1 = rawL1.replace(/\s*[（(].*$/, '').trim() || rawL1
    const sameLabel = baseL0 === baseL1
    const u0 = (hm?.units?.[0] || activeCase?.units?.[0]) === 'mm' ? 'mm' : '°'
    const u1 = (hm?.units?.[1] || activeCase?.units?.[1]) === 'mm' ? 'mm' : '°'
    return {
      rowLabel: sameLabel ? `J${dKeys[0]} · ${baseL0.slice(0, 10)}` : baseL0.slice(0, 12),
      colLabel: sameLabel ? `J${dKeys[1]} · ${baseL1.slice(0, 10)}` : baseL1.slice(0, 12),
      u0,
      u1,
      rowVals,
      colVals,
      byCoord,
    }
  }, [activeCase])

  return (
    <section
      className={'dmu-bottom-deck chrome-bar' + (bottomCollapsed ? ' collapsed' : '')}
      data-dmu-bottom-deck=""
      aria-label="DMU 底部四模式计量分析台"
    >
      <div className="dmu-bottom-head">
        <button
          type="button"
          className="dmu-btn outlined"
          aria-label={bottomCollapsed ? '展开底部计量台' : '折叠底部计量台'}
          onClick={() => setBottomCollapsed(!bottomCollapsed)}
        >
          {bottomCollapsed ? <ChevronUp style={{ width: 13, height: 13 }} /> : <ChevronDown style={{ width: 13, height: 13 }} />}
        </button>

        {/* 4 Mode Tabs */}
        <div className="dmu-cmd-group">
          {TABS.map((t) => {
            const Icon = t.icon
            return (
              <button
                key={t.id}
                type="button"
                className={'dmu-dock-tab' + (bottomTab === t.id ? ' on' : '')}
                data-dmu-bottom-tab={t.id}
                onClick={() => {
                  setBottomTab(t.id)
                  if (bottomCollapsed) setBottomCollapsed(false)
                }}
              >
                <Icon style={{ width: 12, height: 12 }} />
                {t.label}
              </button>
            )
          })}
        </div>

        {/* Case selector */}
        {cases.length > 0 && (
          <select
            className="dmu-select"
            aria-label="切换工况"
            style={{ maxWidth: 142 }}
            value={activeCase?.case_id || ''}
            onChange={(e) => selectCase(e.target.value, 0)}
          >
            {cases.map((c) => (
              <option key={c.case_id} value={c.case_id}>
                {c.name} ({c.solved_count}/{c.samples_count})
              </option>
            ))}
          </select>
        )}

        {/* Transport controls */}
        <div className="dmu-cmd-group">
          <button
            type="button"
            className="dmu-btn outlined"
            disabled={frameCount <= 1}
            title="上一帧"
            onClick={() => {
              setPlaying(false)
              seekFrame(activeFrameIndex - 1)
            }}
          >
            <SkipBack style={{ width: 12, height: 12 }} />
          </button>
          <button
            type="button"
            className="dmu-btn outlined"
            data-dmu-play-toggle=""
            disabled={frameCount <= 1}
            title={playing ? '暂停回放' : '播放回放'}
            onClick={() => setPlaying(!playing)}
          >
            {playing ? <Pause style={{ width: 12, height: 12 }} /> : <Play style={{ width: 12, height: 12 }} />}
          </button>
          <button
            type="button"
            className="dmu-btn outlined"
            disabled={frameCount <= 1}
            title="下一帧"
            onClick={() => {
              setPlaying(false)
              seekFrame(activeFrameIndex + 1)
            }}
          >
            <SkipForward style={{ width: 12, height: 12 }} />
          </button>
          <button
            type="button"
            className="dmu-btn outlined"
            disabled={frameCount <= 0}
            title="回到首帧"
            onClick={() => {
              setPlaying(false)
              seekFrame(0)
            }}
          >
            <RotateCcw style={{ width: 12, height: 12 }} />
          </button>
          <select
            className="dmu-select"
            aria-label="回放倍率"
            style={{ width: 64 }}
            value={String(playSpeed)}
            onChange={(e) => setPlaySpeed(Number(e.target.value))}
          >
            <option value="0.5">0.5×</option>
            <option value="1">1×</option>
            <option value="2">2×</option>
          </select>
        </div>

        {/* Compact frame counter on header */}
        <span
          className="dmu-row-sub"
          style={{ marginLeft: 'auto', flexShrink: 0 }}
          data-dmu-frame-counter=""
        >
          {frameCount > 0 ? `F ${activeFrameIndex + 1}/${frameCount}` : '待运行算例'}
        </span>
      </div>

      {/* Dedicated full-width live telemetry bar so current pose & clearance never truncate */}
      {!bottomCollapsed && frameCount > 0 && (
        <div className="dmu-telemetry-bar" data-dmu-frame-readout="">
          <span className="dmu-telemetry-pose">
            {formatDriverPose(currentFrame?.drivers, activeCase?.driver_labels, activeCase?.units)}
          </span>
          <span
            className={
              'dmu-telemetry-metric' +
              (currentFrame?.has_collision ? ' clash' : currentFrame?.min_distance_mm != null && currentFrame.min_distance_mm < 1.0 ? ' warn' : ' safe')
            }
          >
            {currentFrame?.has_collision
              ? `干涉 ${currentFrame.overlap_mm3.toFixed(2)} mm³`
              : currentFrame?.min_distance_mm != null
                ? `d_min = ${currentFrame.min_distance_mm.toFixed(2)} mm`
                : currentFrame?.solved === false
                  ? '不可达姿态'
                  : '安全'}
          </span>
          {currentFrame?.min_pair && (
            <span className="dmu-telemetry-pair">
              {partLabel(currentFrame.min_pair[0])} ↔ {partLabel(currentFrame.min_pair[1])}
            </span>
          )}
        </div>
      )}

      {!bottomCollapsed && (
        <div className="dmu-bottom-body">
          {bottomTab === 'timeline' && (
            <div className="dmu-timeline-wrap">
              <canvas
                ref={canvasRef}
                className="dmu-timeline-canvas"
                onPointerDown={(e) => {
                  setDraggingTimeline(true)
                  e.currentTarget.setPointerCapture(e.pointerId)
                  scrubFromPointer(e.clientX)
                }}
                onPointerMove={(e) => {
                  if (draggingTimeline) scrubFromPointer(e.clientX)
                }}
                onPointerUp={() => setDraggingTimeline(false)}
              />
            </div>
          )}

          {bottomTab === 'charts' && (
            <div className="dmu-chart-layout">
              <div className="dmu-chart-toolbar">
                <span>曲线变量：</span>
                <select
                  className="dmu-select"
                  aria-label="选择传感器曲线"
                  value={activeSensor?.id || ''}
                  onChange={(e) => setSelectedSensorId(e.target.value)}
                >
                  {!scalarSensors.length && <option value="">最小动态间隙 (mm)</option>}
                  {scalarSensors.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.unit})
                    </option>
                  ))}
                </select>
                {activeSensor && (
                  <span className="dmu-row-sub">
                    Min: {activeSensor.min?.toFixed(3) ?? '—'} {activeSensor.unit} · Max:{' '}
                    {activeSensor.max?.toFixed(3) ?? '—'} {activeSensor.unit} · Span:{' '}
                    {activeSensor.span?.toFixed(3) ?? '—'} {activeSensor.unit}
                  </span>
                )}
              </div>
              {chartData ? (
                <svg
                  className="dmu-chart-svg"
                  viewBox={`0 0 ${chartData.W} ${chartData.H}`}
                  preserveAspectRatio="none"
                  onClick={(e) => {
                    const rect = e.currentTarget.getBoundingClientRect()
                    const relX = ((e.clientX - rect.left) / Math.max(1, rect.width)) * chartData.W
                    const frac = Math.max(0, Math.min(1, (relX - chartData.padL) / chartData.plotW))
                    setPlaying(false)
                    seekFrame(Math.round(frac * Math.max(0, chartData.count - 1)))
                  }}
                >
                  <line
                    x1={chartData.padL}
                    x2={chartData.padL + chartData.plotW}
                    y1={chartData.padT + chartData.plotH}
                    y2={chartData.padT + chartData.plotH}
                    stroke="rgba(148,163,184,0.35)"
                  />
                  <polyline fill="none" stroke="#38bdf8" strokeWidth="2" points={chartData.pts} />
                  <line
                    x1={chartData.curX}
                    x2={chartData.curX}
                    y1={chartData.padT}
                    y2={chartData.padT + chartData.plotH}
                    stroke="#f59e0b"
                    strokeWidth="1.5"
                    strokeDasharray="3,2"
                  />
                  <text x={chartData.padL - 4} y={chartData.padT + 8} textAnchor="end" fontSize="9.5" fill="#94a3b8">
                    {chartData.vmax.toFixed(2)}
                  </text>
                  <text
                    x={chartData.padL - 4}
                    y={chartData.padT + chartData.plotH}
                    textAnchor="end"
                    fontSize="9.5"
                    fill="#94a3b8"
                  >
                    {chartData.vmin.toFixed(2)}
                  </text>
                </svg>
              ) : (
                <div className="dmu-scroll" style={{ justifyContent: 'center', alignItems: 'center', color: 'var(--muted)' }}>
                  暂无可绘制曲线数据
                </div>
              )}
            </div>
          )}

          {bottomTab === 'heatmap' && (
            <div className="dmu-heatmap-wrap" data-dmu-heatmap-panel="">
              {heatmapGrid ? (
                <table className="dmu-table" data-dmu-heatmap-grid="">
                  <thead>
                    <tr>
                      <th>
                        {heatmapGrid.rowLabel} ({heatmapGrid.u0}) \ {heatmapGrid.colLabel} ({heatmapGrid.u1})
                      </th>
                      {heatmapGrid.colVals.map((cv) => (
                        <th key={cv} style={{ textAlign: 'center' }}>
                          {cv.toFixed(1)}{heatmapGrid.u1}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {heatmapGrid.rowVals.map((rv) => (
                      <tr key={rv}>
                        <th style={{ position: 'static' }}>{rv.toFixed(1)}{heatmapGrid.u0}</th>
                        {heatmapGrid.colVals.map((cv) => {
                          const cell = heatmapGrid.byCoord.get(`${rv}|${cv}`)
                          if (!cell) return <td key={cv} className="dmu-hm-cell unsolved">—</td>
                          const lvl = classifyClearanceLevel(cell.solved, cell.has_collision, cell.min_distance_mm)
                          const isAct = cell.frame_index === activeFrameIndex
                          const pairStr = cell.min_pair
                            ? ` · ${partLabel(cell.min_pair[0])} ↔ ${partLabel(cell.min_pair[1])}`
                            : ''
                          const cellTitle = `${heatmapGrid.rowLabel}=${rv.toFixed(1)}${heatmapGrid.u0}, ${heatmapGrid.colLabel}=${cv.toFixed(1)}${heatmapGrid.u1} · ${
                            !cell.solved
                              ? '不可达'
                              : cell.has_collision
                                ? `干涉 ${cell.overlap_mm3.toFixed(2)} mm³`
                                : cell.min_distance_mm != null
                                  ? `d_min=${cell.min_distance_mm.toFixed(2)} mm`
                                  : '安全'
                          }${pairStr}`
                          return (
                            <td
                              key={cv}
                              className={`dmu-hm-cell ${lvl}${isAct ? ' active' : ''}`}
                              data-heatmap-frame={cell.frame_index}
                              title={cellTitle}
                              onClick={() => {
                                setPlaying(false)
                                seekFrame(cell.frame_index)
                              }}
                            >
                              {!cell.solved
                                ? '无解'
                                : cell.has_collision
                                  ? `碰 ${cell.overlap_mm3.toFixed(1)}`
                                  : cell.min_distance_mm != null
                                    ? `${cell.min_distance_mm.toFixed(1)}`
                                    : 'OK'}
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : spectrum.length > 0 ? (
                <table className="dmu-table">
                  <thead>
                    <tr>
                      <th>帧</th>
                      <th>驱动姿态</th>
                      <th>最小间隙 (mm)</th>
                      <th>最近零件对</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {spectrum.slice(0, 60).map((f, idx) => {
                      const lvl = classifyClearanceLevel(f.solved, f.has_collision, f.min_distance_mm)
                      return (
                        <tr
                          key={idx}
                          style={{
                            cursor: 'pointer',
                            background: idx === activeFrameIndex ? 'var(--active)' : undefined,
                          }}
                          onClick={() => {
                            setPlaying(false)
                            seekFrame(idx)
                          }}
                        >
                          <td className="mono">#{idx + 1}</td>
                          <td className="mono">{formatDriverPose(f.drivers, activeCase?.driver_labels, activeCase?.units)}</td>
                          <td className="mono">{f.min_distance_mm != null ? f.min_distance_mm.toFixed(3) : '—'}</td>
                          <td>{f.min_pair ? `${partLabel(f.min_pair[0])} ↔ ${partLabel(f.min_pair[1])}` : '—'}</td>
                          <td>
                            <span className={'dmu-pill ' + (lvl === 'clash' ? 'fail' : lvl === 'warn' ? 'warn' : lvl === 'safe' ? 'pass' : '')}>
                              {lvl === 'clash' ? '干涉' : lvl === 'warn' ? '近距' : lvl === 'unsolved' ? '无解' : '安全'}
                            </span>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              ) : (
                <div style={{ padding: 14, color: 'var(--muted)' }}>
                  暂无参数空间热图数据（支持单自由度行程谱与多自由度 2D 网格工况）。
                </div>
              )}
            </div>
          )}

          {bottomTab === 'cases' && (
            <div className="dmu-heatmap-wrap" data-dmu-cases-table="">
              {cases.length > 0 ? (
                <table className="dmu-table">
                  <thead>
                    <tr>
                      <th>工况</th>
                      <th>类型</th>
                      <th>求解帧数</th>
                      <th>最小间隙</th>
                      <th>峰值重叠</th>
                      <th>结论</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cases.map((c) => (
                      <tr
                        key={c.case_id}
                        style={{
                          cursor: 'pointer',
                          background: c.case_id === activeCase?.case_id ? 'var(--active)' : undefined,
                        }}
                        onClick={() => selectCase(c.case_id, 0)}
                      >
                        <td><strong>{c.name}</strong></td>
                        <td>{c.kind === 'multi_grid' ? '多自由度网格' : c.kind === 'discrete_pose' ? '离散位姿' : '单轴扫掠'}</td>
                        <td className="mono">
                          {c.solved_count}/{c.samples_count}
                          {c.unsolved_count > 0 ? ` (无解 ${c.unsolved_count})` : ''}
                        </td>
                        <td className="mono">
                          {c.min_clearance_mm != null ? `${c.min_clearance_mm.toFixed(3)} mm` : '—'}
                        </td>
                        <td className="mono">
                          {c.peak_overlap_mm3 ? `${c.peak_overlap_mm3.toFixed(2)} mm³` : '0'}
                        </td>
                        <td>
                          <span
                            className={
                              'dmu-pill ' +
                              (c.has_collision || c.unsolved_count > 0 ? 'fail' : 'pass')
                            }
                          >
                            {c.unsolved_count > 0 ? '含无解姿态' : c.has_collision ? '检出碰撞' : '通过'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div style={{ padding: 14, color: 'var(--muted)' }}>当前计算记录尚未生成工况矩阵。</div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

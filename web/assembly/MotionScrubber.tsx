/** Floating bottom DMU Motion Scrubber with clearance/torque sparkline, heatmap track & magnetic hard-stop snap. */
import { useEffect, useMemo, useState, type CSSProperties } from 'react'
import {
  Activity,
  Box,
  Crosshair,
  Gauge,
  LoaderCircle,
  Magnet,
  Pause,
  Play,
  RotateCcw,
  ScanSearch,
  X,
} from 'lucide-react'
import {
  applyHardStopSnap,
  buildHeatmapSegments,
  formatPoseIssueChip,
  type DmuDynamicsResult,
  type DmuHardStop,
  type DmuSweepResult,
} from './dmuTypes'

export type MotionScrubberProps = {
  jointLabel: string
  unit: 'deg' | 'mm'
  range: [number, number]
  value: number
  sweep?: DmuSweepResult | null
  dynamics?: DmuDynamicsResult | null
  runningDmu?: boolean
  envelopeVisible: boolean
  partLabel: (key: string) => string
  onChangeValue: (val: number) => void
  onToggleEnvelope: () => void
  onRunSweep: () => void
  onCitePoseIssue?: (chipText: string, pairKeys?: [string, string] | null) => void
  onClose: () => void
}

const wrapStyle: CSSProperties = {
  position: 'absolute',
  bottom: 42,
  left: 'calc(50% + (var(--left-offset, 0px) - var(--right-offset, 0px)) / 2)',
  transform: 'translateX(-50%)',
  zIndex: 17,
  width: 'min(640px, calc(100vw - var(--left-offset, 0px) - var(--right-offset, 0px) - 32px))',
  minWidth: 320,
  padding: '8px 12px',
  borderRadius: 'var(--r-lg, 10px)',
  background: 'var(--panel, rgba(20, 23, 30, 0.92))',
  border: '1px solid var(--rule-strong, rgba(255,255,255,0.16))',
  boxShadow: 'var(--float, 0 12px 32px rgba(0,0,0,0.45))',
  backdropFilter: 'blur(18px) saturate(1.3)',
  WebkitBackdropFilter: 'blur(18px) saturate(1.3)',
  display: 'grid',
  gap: 6,
  fontSize: 12,
  color: 'var(--ink, #eef1f6)',
}

const LEVEL_COLORS = {
  safe: '#10b981',
  warn: '#f59e0b',
  collision: '#ef4444',
} as const

export function MotionScrubber({
  jointLabel,
  unit,
  range,
  value,
  sweep,
  dynamics,
  runningDmu = false,
  envelopeVisible,
  partLabel,
  onChangeValue,
  onToggleEnvelope,
  onRunSweep,
  onCitePoseIssue,
  onClose,
}: MotionScrubberProps) {
  const [playing, setPlaying] = useState(false)
  const [snapEnabled, setSnapEnabled] = useState(true)
  const [altHeld, setAltHeld] = useState(false)
  const [showLoadCurve, setShowLoadCurve] = useState(false)
  const [snappedStop, setSnappedStop] = useState<DmuHardStop | null>(null)

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Alt') setAltHeld(true)
    }
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.key === 'Alt') setAltHeld(false)
    }
    const onBlur = () => setAltHeld(false)
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    window.addEventListener('blur', onBlur)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('keyup', onKeyUp)
      window.removeEventListener('blur', onBlur)
    }
  }, [])

  const [lo, hi] = range
  const span = Math.max(1e-6, hi - lo)
  const unitSuffix = unit === 'deg' ? '°' : ' mm'
  const stepSize = unit === 'deg' ? 0.5 : 0.1
  const hardStops = sweep?.hard_stops || []
  const spectrum = sweep?.spectrum || []
  const segments = useMemo(() => buildHeatmapSegments(spectrum, range), [spectrum, range])

  // Find closest sampled reading for current pose
  const currentReading = useMemo(() => {
    if (!spectrum.length) return null
    let best = spectrum[0]
    let bestDiff = Math.abs(best.value - value)
    for (const s of spectrum) {
      const d = Math.abs(s.value - value)
      if (d < bestDiff) {
        best = s
        bestDiff = d
      }
    }
    return best
  }, [spectrum, value])

  const currentLoad = useMemo(() => {
    const curve = dynamics?.curve
    if (!curve?.length) return null
    let best = curve[0]
    let bestDiff = Math.abs(best.value - value)
    for (const pt of curve) {
      const d = Math.abs(pt.value - value)
      if (d < bestDiff) {
        best = pt
        bestDiff = d
      }
    }
    return best
  }, [dynamics?.curve, value])

  useEffect(() => {
    if (!playing) return
    const dirRef = { dir: 1 }
    const id = window.setInterval(() => {
      const nextRaw = value + dirRef.dir * (span / 60)
      if (nextRaw >= hi) {
        dirRef.dir = -1
        onChangeValue(hi)
      } else if (nextRaw <= lo) {
        dirRef.dir = 1
        onChangeValue(lo)
      } else {
        const { value: snapped, snappedStop: hit } = applyHardStopSnap(nextRaw, hardStops, snapEnabled, false)
        setSnappedStop(hit)
        if (hit) {
          setPlaying(false)
        }
        onChangeValue(Number(snapped.toFixed(3)))
      }
    }, 90)
    return () => window.clearInterval(id)
  }, [playing, value, lo, hi, span, hardStops, snapEnabled, onChangeValue])

  // Build SVG sparkline points (clearance mm or torque N*mm)
  const sparkline = useMemo(() => {
    const W = 400
    const H = 20
    if (showLoadCurve && dynamics?.curve?.length) {
      const vals = dynamics.curve.map((c) =>
        dynamics.kind === 'revolute' ? Math.abs(c.drive_torque_nmm) : Math.abs(c.drive_force_n),
      )
      const vmax = Math.max(1e-3, ...vals)
      const pts = dynamics.curve
        .map((c, idx) => {
          const x = ((c.value - lo) / span) * W
          const y = H - 2 - (vals[idx] / vmax) * (H - 4)
          return `${x.toFixed(1)},${y.toFixed(1)}`
        })
        .join(' ')
      return { pts, color: '#a78bfa' }
    }
    if (!spectrum.length) return null
    const dists = spectrum.map((s) => (s.min_distance_mm != null ? Math.min(s.min_distance_mm, 20) : 20))
    const dmax = Math.max(2.0, ...dists)
    const pts = spectrum
      .map((s, idx) => {
        const x = ((s.value - lo) / span) * W
        const y = H - 2 - (dists[idx] / dmax) * (H - 4)
        return `${x.toFixed(1)},${y.toFixed(1)}`
      })
      .join(' ')
    return { pts, color: '#38bdf8' }
  }, [showLoadCurve, dynamics, spectrum, lo, span])

  const cursorPct = Math.max(0, Math.min(100, ((value - lo) / span) * 100))

  function handleSliderInput(rawVal: number, altKey: boolean) {
    setPlaying(false)
    const { value: nextVal, snappedStop: hit } = applyHardStopSnap(rawVal, hardStops, snapEnabled, altKey)
    setSnappedStop(hit)
    onChangeValue(Number(nextVal.toFixed(3)))
  }

  return (
    <section
      className="dmu-scrubber chrome-bar"
      data-motion-scrubber=""
      aria-label="DMU 运动时间轴与间隙热力谱"
      style={wrapStyle}
    >
      {/* Top telemetry + sparkline row */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontWeight: 600 }}>
          <Activity style={{ width: 14, height: 14, color: 'var(--accent, #3b82f6)' }} />
          <span>{jointLabel}</span>
        </span>
        <span
          className="mono"
          data-dmu-readout=""
          style={{
            fontFamily: 'var(--font-mono)',
            fontSize: 11.5,
            padding: '1px 6px',
            borderRadius: 4,
            background: 'var(--slot, rgba(255,255,255,0.06))',
          }}
        >
          {unit === 'deg' ? 'θ' : 's'} = {value.toFixed(2)}
          {unitSuffix}
          {currentReading?.min_distance_mm != null && (
            <>
              {' | '}d_min = {currentReading.min_distance_mm.toFixed(2)} mm
            </>
          )}
          {currentLoad && (
            <>
              {' | '}
              {dynamics?.kind === 'revolute'
                ? `τ = ${currentLoad.drive_torque_nmm.toFixed(1)} N·mm`
                : `F = ${currentLoad.drive_force_n.toFixed(2)} N`}
            </>
          )}
        </span>
        {snappedStop && (
          <span
            data-dmu-hardstop-badge=""
            style={{
              fontSize: 11,
              fontFamily: 'var(--font-mono)',
              padding: '1px 6px',
              borderRadius: 999,
              background: 'rgba(6, 182, 212, 0.2)',
              color: '#22d3ee',
              fontWeight: 600,
            }}
          >
            止挡接触 · {(snappedStop.clearance_mm ?? 0).toFixed(3)} mm
          </span>
        )}
        {currentReading?.has_collision && (
          <span
            style={{
              fontSize: 11,
              padding: '1px 6px',
              borderRadius: 999,
              background: 'rgba(239, 68, 68, 0.22)',
              color: '#f87171',
              fontWeight: 600,
            }}
          >
            干涉 {currentReading.overlaps[0]?.overlap_mm3?.toFixed(2) ?? ''} mm³
          </span>
        )}
        <i style={{ flex: 1 }} />
        {onCitePoseIssue && currentReading && (currentReading.has_collision || (currentReading.min_distance_mm != null && currentReading.min_distance_mm < 3.0)) && (
          <button
            type="button"
            data-dmu-cite=""
            onClick={() => {
              const pair = currentReading.min_pair
              const chip = formatPoseIssueChip({
                jointLabel,
                value,
                unit,
                pairLabels: pair ? [partLabel(pair[0]), partLabel(pair[1])] : null,
                clearanceMm: currentReading.min_distance_mm,
                hasCollision: currentReading.has_collision,
              })
              onCitePoseIssue(chip, pair)
            }}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              height: 22,
              padding: '0 8px',
              fontSize: 11,
              fontWeight: 600,
              borderRadius: 4,
              background: 'var(--accent, #3b82f6)',
              color: '#fff',
            }}
          >
            <Crosshair style={{ width: 12, height: 12 }} />
            引用此工况修改
          </button>
        )}
        <button
          type="button"
          title="关闭 DMU 时间轴"
          aria-label="关闭 DMU 时间轴"
          onClick={onClose}
          style={{ width: 22, height: 22, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}
        >
          <X style={{ width: 13, height: 13 }} />
        </button>
      </div>

      {/* Mini sparkline curve (18px) */}
      {sparkline && (
        <div style={{ position: 'relative', height: 20, width: '100%', overflow: 'hidden' }}>
          <svg
            viewBox="0 0 400 20"
            preserveAspectRatio="none"
            style={{ width: '100%', height: 20, display: 'block' }}
          >
            <polyline fill="none" stroke={sparkline.color} strokeWidth="1.6" points={sparkline.pts} />
            {hardStops.map((hs, idx) => {
              const x = ((hs.value - lo) / span) * 400
              return (
                <line
                  key={idx}
                  x1={x}
                  x2={x}
                  y1={0}
                  y2={20}
                  stroke="#22d3ee"
                  strokeWidth="1.5"
                  strokeDasharray="2,2"
                />
              )
            })}
            <line
              x1={(cursorPct / 100) * 400}
              x2={(cursorPct / 100) * 400}
              y1={0}
              y2={20}
              stroke="#ffffff"
              strokeOpacity="0.65"
              strokeWidth="1.2"
            />
          </svg>
        </div>
      )}

      {/* Controls + Heatmap scrubber track */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <button
          type="button"
          data-dmu-play=""
          aria-label={playing ? '暂停试动' : '播放试动'}
          onClick={() => setPlaying((p) => !p)}
          style={{
            width: 26,
            height: 26,
            borderRadius: 6,
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'var(--slot, rgba(255,255,255,0.08))',
            border: '1px solid var(--rule, rgba(255,255,255,0.12))',
          }}
        >
          {playing ? <Pause style={{ width: 13, height: 13 }} /> : <Play style={{ width: 13, height: 13 }} />}
        </button>
        <button
          type="button"
          aria-label="回到零位"
          title="回到零位"
          onClick={() => {
            setPlaying(false)
            setSnappedStop(null)
            onChangeValue(0)
          }}
          style={{
            width: 26,
            height: 26,
            borderRadius: 6,
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'var(--slot, rgba(255,255,255,0.08))',
            border: '1px solid var(--rule, rgba(255,255,255,0.12))',
          }}
        >
          <RotateCcw style={{ width: 13, height: 13 }} />
        </button>

        {/* Heatmap track + range slider */}
        <div style={{ position: 'relative', flex: 1, height: 22, display: 'flex', alignItems: 'center' }}>
          <div
            data-dmu-heatmap=""
            style={{
              position: 'absolute',
              left: 0,
              right: 0,
              height: 6,
              borderRadius: 999,
              background: 'var(--slot, rgba(255,255,255,0.12))',
              overflow: 'hidden',
              pointerEvents: 'none',
            }}
          >
            {segments.map((seg, i) => (
              <div
                key={i}
                style={{
                  position: 'absolute',
                  left: `${seg.startPct}%`,
                  width: `${Math.max(0.5, seg.endPct - seg.startPct)}%`,
                  top: 0,
                  bottom: 0,
                  background: LEVEL_COLORS[seg.level],
                  opacity: 0.85,
                }}
              />
            ))}
          </div>
          <input
            type="range"
            aria-label="DMU 行程滑块"
            min={lo}
            max={hi}
            step={stepSize}
            value={value}
            onChange={(e) => handleSliderInput(Number(e.target.value), altHeld)}
            onMouseMove={(e) => {
              if (e.buttons === 1 && (e.altKey || altHeld)) {
                handleSliderInput(Number((e.target as HTMLInputElement).value), true)
              }
            }}
            style={{ width: '100%', position: 'relative', zIndex: 2, background: 'transparent', cursor: 'pointer' }}
          />
        </div>

        <input
          type="number"
          aria-label="精确驱动值"
          step={unit === 'deg' ? 0.1 : 0.05}
          min={lo}
          max={hi}
          value={Number(value.toFixed(2))}
          onChange={(e) => {
            const n = Number(e.target.value)
            if (Number.isFinite(n)) handleSliderInput(Math.max(lo, Math.min(hi, n)), true)
          }}
          style={{
            width: 58,
            height: 24,
            padding: '0 4px',
            fontFamily: 'var(--font-mono)',
            fontSize: 11.5,
            textAlign: 'right',
            borderRadius: 4,
            background: 'var(--slot, rgba(255,255,255,0.08))',
            border: '1px solid var(--rule, rgba(255,255,255,0.14))',
            color: 'var(--ink, #eef1f6)',
          }}
        />

        {!sweep ? (
          <button
            type="button"
            data-dmu-scan=""
            disabled={runningDmu}
            onClick={onRunSweep}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              height: 26,
              padding: '0 8px',
              fontSize: 11,
              fontWeight: 600,
              borderRadius: 6,
              background: 'var(--accent, #3b82f6)',
              color: '#fff',
            }}
          >
            {runningDmu ? (
              <LoaderCircle className="spin" style={{ width: 12, height: 12 }} />
            ) : (
              <ScanSearch style={{ width: 12, height: 12 }} />
            )}
            扫描全行程间隙谱
          </button>
        ) : (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <button
              type="button"
              title="撞停阻尼吸附（按住 Alt 可强推越界）"
              aria-pressed={snapEnabled}
              onClick={() => setSnapEnabled((v) => !v)}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: 3,
                height: 24,
                padding: '0 6px',
                fontSize: 11,
                borderRadius: 5,
                background: snapEnabled ? 'rgba(6,182,212,0.2)' : 'var(--slot)',
                color: snapEnabled ? '#22d3ee' : 'var(--muted)',
              }}
            >
              <Magnet style={{ width: 11, height: 11 }} />
              {altHeld ? 'Alt 越界' : '吸附'}
            </button>
            {sweep.envelope_mesh && (
              <button
                type="button"
                title="显示全行程扫掠包络体"
                aria-pressed={envelopeVisible}
                onClick={onToggleEnvelope}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 3,
                  height: 24,
                  padding: '0 6px',
                  fontSize: 11,
                  borderRadius: 5,
                  background: envelopeVisible ? 'rgba(56,189,248,0.2)' : 'var(--slot)',
                  color: envelopeVisible ? '#38bdf8' : 'var(--muted)',
                }}
              >
                <Box style={{ width: 11, height: 11 }} />
                包络
              </button>
            )}
            {dynamics?.curve?.length ? (
              <button
                type="button"
                title="切换 Exudyn 载荷曲线"
                aria-pressed={showLoadCurve}
                onClick={() => setShowLoadCurve((v) => !v)}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 3,
                  height: 24,
                  padding: '0 6px',
                  fontSize: 11,
                  borderRadius: 5,
                  background: showLoadCurve ? 'rgba(167,139,250,0.22)' : 'var(--slot)',
                  color: showLoadCurve ? '#c4b5fd' : 'var(--muted)',
                }}
              >
                <Gauge style={{ width: 11, height: 11 }} />
                载荷
              </button>
            ) : null}
          </div>
        )}
      </div>
    </section>
  )
}

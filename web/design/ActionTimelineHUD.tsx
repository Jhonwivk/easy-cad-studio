/** Translucent live-refreshing Engineering Action Timeline HUD column inside the main 3D viewport. */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Box,
  Brain,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Compass,
  Eye,
  Hammer,
  Pin,
  Ruler,
  ScanSearch,
  ShieldCheck,
  Wrench,
  X,
} from 'lucide-react'
import type { Part } from '../shared/types'
import type { ActionStep, JobState, TimelineSnapshot } from './session'

function StepKindIcon({ kind }: { kind: ActionStep['kind'] }) {
  switch (kind) {
    case 'think':
      return <Brain />
    case 'code':
      return <Code2 />
    case 'preview':
      return <Box />
    case 'build':
      return <Hammer />
    case 'check':
      return <ShieldCheck />
    case 'drive':
      return <Compass />
    case 'measure':
      return <Ruler />
    case 'inspect':
      return <ScanSearch />
    case 'render':
      return <Camera />
    case 'tool':
      return <Wrench />
    default:
      return <Activity />
  }
}

function formatDuration(ms?: number | null): string {
  if (ms == null || ms <= 0) return ''
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

export function ActionTimelineHUD({
  job,
  timeline,
  parts,
  followLive,
  canToggleFollow,
  onToggleFollow,
  onFocusPart,
}: {
  job: JobState | null
  timeline?: TimelineSnapshot | null
  parts: Part[]
  followLive: boolean
  canToggleFollow: boolean
  onToggleFollow: () => void
  onFocusPart: (key: string) => void
}) {
  const [collapsed, setCollapsed] = useState(false)
  const [dismissedKey, setDismissedKey] = useState('')
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000)
  const listRef = useRef<HTMLDivElement>(null)

  const runKey = job ? `job:${job.id}` : timeline ? `done:${timeline.version || ''}:${timeline.steps.length}` : ''
  const steps = job?.steps?.length ? job.steps : !job && timeline?.steps?.length ? timeline.steps : []
  const isRunning = Boolean(job)

  useEffect(() => {
    if (isRunning) {
      setDismissedKey('')
      setCollapsed(false)
    }
  }, [job?.id, isRunning])

  useEffect(() => {
    if (!isRunning) return
    setNowSec(Date.now() / 1000)
    const id = window.setInterval(() => setNowSec(Date.now() / 1000), 120)
    return () => window.clearInterval(id)
  }, [isRunning])

  const lastStepSignature = steps.length
    ? `${steps.length}:${steps[steps.length - 1].id}:${steps[steps.length - 1].state}:${steps[steps.length - 1].detail || ''}`
    : ''

  useEffect(() => {
    const el = listRef.current
    if (el && !collapsed) {
      el.scrollTop = el.scrollHeight
    }
  }, [lastStepSignature, collapsed])

  const partMap = useMemo(() => {
    const m = new Map<string, Part>()
    for (const p of parts) m.set(p.key, p)
    return m
  }, [parts])

  if (!isRunning && (!steps.length || dismissedKey === runKey)) {
    return null
  }

  const totalMs = isRunning
    ? job?.started_at
      ? Math.max(100, Math.round((nowSec - job.started_at) * 1000))
      : null
    : timeline?.elapsed_ms ?? null

  const activeStep = [...steps].reverse().find((s) => s.state === 'running') || steps[steps.length - 1]
  const hasWarn = steps.some((s) => s.state === 'warn' || s.state === 'error')

  return (
    <aside
      className={
        'hud-timeline' +
        (isRunning ? ' live' : ' finished') +
        (collapsed ? ' collapsed' : '')
      }
      aria-label="实时工程动作时间轴"
    >
      <div className="hud-shell">
        <div className="hud-head">
          <span
            className={
              'hud-dot' +
              (isRunning ? ' pulse' : hasWarn ? ' warn' : ' ok')
            }
          />
          <span className="hud-title">
            {isRunning ? '工程动作' : '本轮工程记录'}
          </span>
          {collapsed && activeStep && (
            <span className="hud-mini-status" title={activeStep.title}>
              {activeStep.title}
            </span>
          )}
          <i />
          {canToggleFollow && (
            <button
              type="button"
              className={'hud-follow' + (followLive ? ' on' : ' pinned')}
              title={followLive ? '正在实时跟随新生成的三维预览，点击固定查看原版本' : '已固定查看稳定版本，点击切回实时建模预览'}
              onClick={onToggleFollow}
            >
              {followLive ? <Eye /> : <Pin />}
              {followLive ? '实时' : '已钉住'}
            </button>
          )}
          {totalMs != null && <span className="hud-clock mono">{formatDuration(totalMs)}</span>}
          <button
            type="button"
            className="hud-icon-btn"
            title={collapsed ? '展开动作时间轴' : '收起为迷你条'}
            onClick={() => setCollapsed((v) => !v)}
          >
            {collapsed ? <ChevronDown /> : <ChevronUp />}
          </button>
          {!isRunning && (
            <button
              type="button"
              className="hud-icon-btn"
              title="隐藏本轮动作记录"
              onClick={() => setDismissedKey(runKey)}
            >
              <X />
            </button>
          )}
        </div>

        {!collapsed && (
          <div className="hud-list" ref={listRef} role="log" aria-live="polite">
            {steps.length === 0 && isRunning && (
              <div className="hud-step running">
                <div className="hud-rail">
                  <span className="hud-node running" />
                </div>
                <div className="hud-card">
                  <div className="hud-row">
                    <span className="hud-kind">
                      <Activity />
                    </span>
                    <span className="hud-step-title">{job?.status || '正在启动设计会话'}</span>
                  </div>
                </div>
              </div>
            )}
            {steps.map((step, idx) => {
              const liveMs =
                step.state === 'running' && step.ts
                  ? Math.max(100, Math.round((nowSec - step.ts) * 1000))
                  : step.duration_ms
              const isLatest = idx === steps.length - 1
              return (
                <div
                  key={`${step.id}-${idx}`}
                  className={`hud-step ${step.state}` + (isLatest ? ' latest' : '')}
                >
                  <div className="hud-rail">
                    <span className={`hud-node ${step.state}`}>
                      {step.state === 'done' ? (
                        <Check />
                      ) : step.state === 'warn' || step.state === 'error' ? (
                        <AlertTriangle />
                      ) : null}
                    </span>
                  </div>
                  <div className="hud-card">
                    <div className="hud-row">
                      <span className="hud-kind">
                        <StepKindIcon kind={step.kind} />
                      </span>
                      <span className="hud-step-title">{step.title}</span>
                      {liveMs != null && liveMs > 0 && (
                        <span className="hud-dur mono">{formatDuration(liveMs)}</span>
                      )}
                    </div>
                    {step.detail && (
                      <div key={step.detail} className="hud-detail">
                        {step.detail}
                      </div>
                    )}
                    {!!step.parts?.length && (
                      <div className="hud-parts">
                        {step.parts.map((pkey) => {
                          const part = partMap.get(pkey)
                          return (
                            <button
                              key={pkey}
                              type="button"
                              className="hud-part-tag"
                              title={`定位零件：${part?.label || pkey}`}
                              onClick={() => onFocusPart(pkey)}
                            >
                              {part && (
                                <span
                                  className="hud-swatch"
                                  style={{ backgroundColor: part.color }}
                                />
                              )}
                              <span>{part?.label || pkey}</span>
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </aside>
  )
}

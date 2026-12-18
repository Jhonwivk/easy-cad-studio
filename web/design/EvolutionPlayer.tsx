import type { CSSProperties } from 'react'
import { Download, Film, LoaderCircle, Pause, Play, SkipBack, SkipForward, X } from 'lucide-react'
import type { EvolutionStep } from './session'

const SPEEDS = [0.5, 1, 2] as const
export type PlaybackSpeed = (typeof SPEEDS)[number]

const KIND_LABELS: Record<EvolutionStep['kind'], string> = {
  import: '导入',
  preview: '草图',
  build: '建模',
  candidate: '候选',
  accepted: '采纳',
}

export type EvolutionPlayerProps = {
  steps: EvolutionStep[]
  activeIndex: number
  playing: boolean
  speed: PlaybackSpeed
  exporting?: boolean
  exportProgress?: { current: number; total: number } | null
  onSelectIndex: (index: number) => void
  onSelectRevision?: (revision: string) => void
  onTogglePlay: () => void
  onChangeSpeed: (speed: PlaybackSpeed) => void
  onExportVideo: () => void
  onExit: () => void
}

const barStyle: CSSProperties = {
  position: 'absolute',
  bottom: 42,
  left: 'calc(50% + (var(--left-offset, 0px) - var(--right-offset, 0px)) / 2)',
  transform: 'translateX(-50%)',
  zIndex: 16,
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  padding: '6px 10px',
  borderRadius: 'var(--r-lg, 10px)',
  background: 'var(--panel, rgba(20, 23, 30, 0.9))',
  border: '1px solid var(--rule-strong, rgba(255,255,255,0.15))',
  boxShadow: 'var(--float, 0 12px 32px rgba(0,0,0,0.45))',
  backdropFilter: 'blur(18px) saturate(1.3)',
  WebkitBackdropFilter: 'blur(18px) saturate(1.3)',
  maxWidth: 'calc(100vw - 32px)',
  flexWrap: 'wrap',
  fontSize: 12,
  color: 'var(--ink, #eef1f6)',
}

const iconBtnStyle: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 28,
  height: 28,
  borderRadius: 'var(--r-md, 6px)',
  background: 'var(--slot, rgba(255,255,255,0.06))',
  border: '1px solid var(--rule, rgba(255,255,255,0.1))',
}

export function EvolutionPlayer({
  steps,
  activeIndex,
  playing,
  speed,
  exporting = false,
  exportProgress = null,
  onSelectIndex,
  onSelectRevision,
  onTogglePlay,
  onChangeSpeed,
  onExportVideo,
  onExit,
}: EvolutionPlayerProps) {
  const total = steps.length
  const safeIndex = total > 0 ? Math.max(0, Math.min(total - 1, Math.trunc(activeIndex))) : 0
  const current = steps[safeIndex]

  const jumpTo = (nextIndex: number) => {
    if (total <= 0) return
    const clamped = Math.max(0, Math.min(total - 1, nextIndex))
    onSelectIndex(clamped)
    const rev = steps[clamped]?.revision
    if (rev) onSelectRevision?.(rev)
  }

  const prevIndex = total > 0 ? (safeIndex - 1 + total) % total : 0
  const nextIndex = total > 0 ? (safeIndex + 1) % total : 0

  return (
    <section
      className="evolution-player chrome-bar"
      data-evolution-player=""
      aria-label="建模演化回放"
      style={barStyle}
    >
      <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
        <Film size={15} style={{ color: 'var(--accent, #3b82f6)', flex: 'none' }} />
        <span
          className="mono"
          data-evo-counter=""
          style={{
            fontFamily: 'var(--font-mono)',
            fontSize: 11.5,
            fontWeight: 600,
            fontVariantNumeric: 'tabular-nums',
            padding: '2px 6px',
            borderRadius: 'var(--r-sm, 4px)',
            background: 'var(--slot, rgba(255,255,255,0.06))',
          }}
        >
          {total > 0 ? `${safeIndex + 1} / ${total}` : '0 / 0'}
        </span>
        {current && (
          <>
            <span
              data-evo-kind={current.kind}
              style={{
                fontSize: 10.5,
                fontWeight: 600,
                padding: '1px 6px',
                borderRadius: 999,
                background: 'var(--active, rgba(59,130,246,0.18))',
                color: 'var(--accent, #60a5fa)',
                flex: 'none',
              }}
            >
              {KIND_LABELS[current.kind] ?? current.kind}
            </span>
            <strong
              data-evo-title=""
              title={current.title}
              style={{
                fontSize: 12,
                fontWeight: 600,
                maxWidth: 168,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {current.title}
            </strong>
          </>
        )}
      </div>

      <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
        <button
          type="button"
          data-evo-prev=""
          aria-label="上一步"
          title="上一步"
          disabled={total <= 1}
          onClick={() => jumpTo(prevIndex)}
          style={iconBtnStyle}
        >
          <SkipBack size={14} />
        </button>
        <button
          type="button"
          data-evo-play=""
          aria-label={playing ? '暂停回放' : '播放演化'}
          title={playing ? '暂停回放' : '播放演化'}
          disabled={total <= 1}
          onClick={onTogglePlay}
          style={{
            ...iconBtnStyle,
            background: playing ? 'var(--accent, #3b82f6)' : 'var(--active, rgba(59,130,246,0.18))',
            color: playing ? 'var(--inverse, #fff)' : 'var(--accent, #60a5fa)',
            borderColor: 'var(--accent, #3b82f6)',
          }}
        >
          {playing ? <Pause size={14} /> : <Play size={14} />}
        </button>
        <button
          type="button"
          data-evo-next=""
          aria-label="下一步"
          title="下一步"
          disabled={total <= 1}
          onClick={() => jumpTo(nextIndex)}
          style={iconBtnStyle}
        >
          <SkipForward size={14} />
        </button>
      </div>

      {total > 0 && (
        <div
          className="evo-dots"
          role="tablist"
          aria-label="演化步骤进度"
          style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '0 4px' }}
        >
          {steps.map((step, idx) => {
            const active = idx === safeIndex
            return (
              <button
                key={step.id || `${step.revision}-${idx}`}
                type="button"
                role="tab"
                aria-selected={active}
                aria-label={`第 ${idx + 1} 步：${step.title}`}
                title={`${idx + 1}. ${step.title}`}
                data-evo-dot={idx}
                onClick={() => jumpTo(idx)}
                style={{
                  width: active ? 18 : 8,
                  height: 8,
                  borderRadius: 999,
                  background: active ? 'var(--accent, #3b82f6)' : 'var(--rule-strong, rgba(255,255,255,0.24))',
                  transition: 'width 0.15s ease, background-color 0.15s ease',
                }}
              />
            )
          })}
        </div>
      )}

      <div
        role="group"
        aria-label="回放倍速"
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 2,
          padding: 2,
          borderRadius: 'var(--r-md, 6px)',
          background: 'var(--slot, rgba(255,255,255,0.06))',
          border: '1px solid var(--rule, rgba(255,255,255,0.1))',
        }}
      >
        {SPEEDS.map((opt) => {
          const active = speed === opt
          return (
            <button
              key={opt}
              type="button"
              data-evo-speed={opt}
              aria-pressed={active}
              onClick={() => onChangeSpeed(opt)}
              style={{
                padding: '2px 6px',
                fontSize: 11,
                fontFamily: 'var(--font-mono)',
                borderRadius: 'var(--r-sm, 4px)',
                background: active ? 'var(--active, rgba(59,130,246,0.2))' : 'transparent',
                color: active ? 'var(--accent, #60a5fa)' : 'var(--muted, #8f98a8)',
                fontWeight: active ? 600 : 500,
              }}
            >
              {opt}x
            </button>
          )
        })}
      </div>

      <button
        type="button"
        data-evo-export=""
        disabled={exporting || total === 0}
        onClick={onExportVideo}
        style={{
          height: 28,
          padding: '0 10px',
          fontSize: 11.5,
          fontWeight: 600,
          borderRadius: 'var(--r-md, 6px)',
          background: 'var(--accent, #3b82f6)',
          color: '#ffffff',
          opacity: exporting || total === 0 ? 0.65 : 1,
        }}
      >
        {exporting ? <LoaderCircle size={13} className="spin" /> : <Download size={13} />}
        <span>
          {exporting && exportProgress
            ? `导出中 ${exportProgress.current}/${exportProgress.total}`
            : exporting
              ? '正在导出...'
              : '导出视频'}
        </span>
      </button>

      <button
        type="button"
        data-evo-exit=""
        onClick={onExit}
        style={{
          height: 28,
          padding: '0 8px',
          fontSize: 11.5,
          fontWeight: 500,
          borderRadius: 'var(--r-md, 6px)',
          background: 'var(--slot, rgba(255,255,255,0.06))',
          border: '1px solid var(--rule, rgba(255,255,255,0.1))',
          color: 'var(--muted, #8f98a8)',
        }}
      >
        <X size={13} />
        <span>退出回放</span>
      </button>
    </section>
  )
}

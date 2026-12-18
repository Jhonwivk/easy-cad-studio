/** GPT/Gemini-style collapsible AI reasoning card and chronological multi-step thinking stream. */
import { useEffect, useRef, useState } from 'react'
import { Brain, ChevronRight, LoaderCircle } from 'lucide-react'
import type { ThinkingEntry } from './session'

function fmtSeconds(ms?: number): string {
  if (!ms || ms <= 0) return ''
  if (ms < 1000) return `${Math.max(0.1, ms / 1000).toFixed(1)}s`
  return `${(ms / 1000).toFixed(1)}s`
}

export function ThinkingBlock({
  text,
  title,
  stepLabel,
  active = false,
  hasReply = false,
  durationMs,
  entryId,
}: {
  text?: string
  title?: string
  stepLabel?: string
  active?: boolean
  hasReply?: boolean
  durationMs?: number
  entryId?: string
}) {
  const content = (text || '').trim()
  const shouldAutoOpen = active && !hasReply
  const [open, setOpen] = useState(shouldAutoOpen)
  const [userToggled, setUserToggled] = useState(false)
  const bodyRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!userToggled) {
      setOpen(active && !hasReply)
    }
  }, [active, hasReply, userToggled])

  useEffect(() => {
    if (open && active && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
    }
  }, [content, open, active])

  if (!content && !active) return null

  const timeLabel = fmtSeconds(durationMs)
  const cleanTitle = (title || '').trim()
  const statusText = active
    ? `正在思考${timeLabel ? ' · ' + timeLabel : '…'}`
    : `已思考${timeLabel ? ' ' + timeLabel : '过程'}`
  const headerText = cleanTitle ? `${cleanTitle} · ${statusText}` : statusText

  return (
    <div
      className={'think-box' + (active ? ' active' : '') + (open ? ' open' : '')}
      data-thinking-id={entryId}
    >
      <button
        type="button"
        className="think-head"
        aria-expanded={open}
        onClick={() => {
          setUserToggled(true)
          setOpen((v) => !v)
        }}
      >
        {active ? <LoaderCircle className="spin think-spin" /> : <Brain />}
        {stepLabel && <span className="think-step">{stepLabel}</span>}
        <span className="think-label">{headerText}</span>
        {!open && content && (
          <span className="think-preview">
            {content
              .split('\n')
              .filter((l) => l.trim())
              .slice(-1)[0]
              ?.replace(/^[#>*\-\s`]+/, '')}
          </span>
        )}
        <ChevronRight className="think-chevron" />
      </button>
      {open && (
        <div className="think-body" ref={bodyRef}>
          {content || '正在分析几何关系与工程约束…'}
        </div>
      )}
    </div>
  )
}

export function ThinkingStream({
  entries,
  fallbackText,
  fallbackActive = false,
  fallbackDurationMs,
  hasReply = false,
}: {
  entries?: ThinkingEntry[]
  fallbackText?: string
  fallbackActive?: boolean
  fallbackDurationMs?: number
  hasReply?: boolean
}) {
  const ordered = (entries || [])
    .map((entry, index) => ({ entry, index }))
    .filter(({ entry }) => Boolean((entry.text || '').trim() || entry.active))
    .sort((a, b) => (a.entry.seq ?? a.index) - (b.entry.seq ?? b.index) || a.index - b.index)
    .map(({ entry }) => entry)

  const items: ThinkingEntry[] =
    ordered.length > 0
      ? ordered
      : (fallbackText || '').trim() || fallbackActive
        ? [
            {
              id: 'legacy',
              text: fallbackText || '',
              active: fallbackActive,
              duration_ms: fallbackDurationMs,
              seq: 1,
            },
          ]
        : []

  if (!items.length) return null

  return (
    <div className="think-stream" data-thinking-count={items.length}>
      {items.map((entry, idx) => (
        <ThinkingBlock
          key={entry.id || `step-${idx}`}
          entryId={entry.id}
          title={entry.title}
          stepLabel={items.length > 1 ? `${idx + 1}/${items.length}` : undefined}
          text={entry.text}
          active={Boolean(entry.active)}
          hasReply={hasReply || (!entry.active && idx < items.length - 1)}
          durationMs={entry.duration_ms}
        />
      ))}
    </div>
  )
}

/** GPT/Gemini-style collapsible AI reasoning card and chronological multi-step thinking stream. */
import { useEffect, useRef, useState } from 'react'
import { Brain, ChevronRight, LoaderCircle, X } from 'lucide-react'
import type { ThinkingEntry, ThinkingImage } from './session'

function fmtSeconds(ms?: number): string {
  if (!ms || ms <= 0) return ''
  if (ms < 1000) return `${Math.max(0.1, ms / 1000).toFixed(1)}s`
  return `${(ms / 1000).toFixed(1)}s`
}

export function ThinkingBlock({
  text,
  title,
  stepLabel,
  repeatCount = 1,
  images,
  active = false,
  hasReply = false,
  durationMs,
  entryId,
}: {
  text?: string
  title?: string
  stepLabel?: string
  repeatCount?: number
  images?: ThinkingImage[]
  active?: boolean
  hasReply?: boolean
  durationMs?: number
  entryId?: string
}) {
  const content = (text || '').trim()
  const thumbs = (images || []).filter((img) => Boolean(img && img.url))
  const shouldAutoOpen = (active && !hasReply) || thumbs.length > 0
  const [open, setOpen] = useState(shouldAutoOpen)
  const [userToggled, setUserToggled] = useState(false)
  const [lightbox, setLightbox] = useState<ThinkingImage | null>(null)
  const bodyRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!userToggled) {
      setOpen((active && !hasReply) || thumbs.length > 0)
    }
  }, [active, hasReply, userToggled, thumbs.length])

  useEffect(() => {
    if (open && active && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight
    }
  }, [content, open, active])

  useEffect(() => {
    if (!lightbox) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightbox(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [lightbox])

  if (!content && !active && thumbs.length === 0) return null

  const timeLabel = fmtSeconds(durationMs)
  const cleanTitle = (title || '').trim()
  const isPureThink = !cleanTitle || cleanTitle.includes('推演') || cleanTitle.includes('思考')
  const headerText = isPureThink
    ? cleanTitle
      ? `${cleanTitle} · ${active ? `正在思考${timeLabel ? ' · ' + timeLabel : '…'}` : `已思考${timeLabel ? ' ' + timeLabel : '过程'}`}`
      : active
        ? `正在思考${timeLabel ? ' · ' + timeLabel : '…'}`
        : `已思考${timeLabel ? ' ' + timeLabel : '过程'}`
    : `${cleanTitle}${timeLabel ? ' · ' + timeLabel : active ? '…' : ''}`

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
        {repeatCount > 1 && <span className="think-count-badge">×{repeatCount}</span>}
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
          {content || (thumbs.length > 0 ? '' : '正在分析几何关系与工程约束…')}
          {thumbs.length > 0 && (
            <div className="think-thumbs">
              {thumbs.map((img, i) => (
                <button
                  key={`${img.url}-${i}`}
                  type="button"
                  className="think-thumb-btn"
                  title={img.caption || '点击放大查看视图'}
                  onClick={() => setLightbox(img)}
                >
                  <img className="think-thumb" src={img.url} alt={img.caption || '模型自检视图'} />
                  {img.caption && <span className="think-thumb-caption">{img.caption}</span>}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      {lightbox && (
        <div className="think-lightbox" role="dialog" aria-label="模型自检视图预览" onClick={() => setLightbox(null)}>
          <div className="think-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div className="think-lightbox-head">
              <span>{lightbox.caption || '模型自检视图'}</span>
              <button type="button" onClick={() => setLightbox(null)} aria-label="关闭预览">
                <X />
              </button>
            </div>
            <img src={lightbox.url} alt={lightbox.caption || '模型自检视图'} />
          </div>
        </div>
      )}
    </div>
  )
}

type AggregatedEntry = ThinkingEntry & { repeatCount: number }

export function aggregateThinkingEntries(items: ThinkingEntry[]): AggregatedEntry[] {
  const out: AggregatedEntry[] = []
  for (const entry of items) {
    const prev = out[out.length - 1]
    if (
      prev &&
      entry.group_key &&
      prev.group_key === entry.group_key &&
      !prev.active &&
      !(entry.images && entry.images.length) &&
      !(prev.images && prev.images.length)
    ) {
      prev.repeatCount += 1
      prev.active = Boolean(entry.active)
      const nextText = (entry.text || '').trim()
      if (nextText) {
        const lines = prev.text ? prev.text.split('\n') : []
        if (lines[lines.length - 1] !== nextText) {
          prev.text = prev.text ? `${prev.text}\n${nextText}` : nextText
        }
      }
      if (entry.duration_ms) {
        prev.duration_ms = (prev.duration_ms || 0) + entry.duration_ms
      }
    } else {
      out.push({ ...entry, repeatCount: 1 })
    }
  }
  return out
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
    .filter(({ entry }) => Boolean((entry.text || '').trim() || entry.active || entry.images?.length))
    .sort((a, b) => (a.entry.seq ?? a.index) - (b.entry.seq ?? b.index) || a.index - b.index)
    .map(({ entry }) => entry)

  const rawItems: ThinkingEntry[] =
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

  const items = aggregateThinkingEntries(rawItems)
  if (!items.length) return null

  return (
    <div className="think-stream" data-thinking-count={items.length}>
      {items.map((entry, idx) => (
        <ThinkingBlock
          key={entry.id || `step-${idx}`}
          entryId={entry.id}
          title={entry.title}
          stepLabel={items.length > 1 ? `${idx + 1}/${items.length}` : undefined}
          repeatCount={entry.repeatCount}
          images={entry.images}
          text={entry.text}
          active={Boolean(entry.active)}
          hasReply={hasReply || (!entry.active && idx < items.length - 1)}
          durationMs={entry.duration_ms}
        />
      ))}
    </div>
  )
}

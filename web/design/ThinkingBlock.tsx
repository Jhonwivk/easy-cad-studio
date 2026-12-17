/** GPT/Gemini-style collapsible AI reasoning card with live streaming auto-scroll and auto-collapse. */
import { useEffect, useRef, useState } from 'react'
import { Brain, ChevronRight } from 'lucide-react'

function fmtSeconds(ms?: number): string {
  if (!ms || ms <= 0) return ''
  if (ms < 1000) return `${Math.max(0.1, ms / 1000).toFixed(1)}s`
  return `${(ms / 1000).toFixed(1)}s`
}

export function ThinkingBlock({
  text,
  active = false,
  hasReply = false,
  durationMs,
}: {
  text?: string
  active?: boolean
  hasReply?: boolean
  durationMs?: number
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
  const headerText = active
    ? `正在思考${timeLabel ? ' · ' + timeLabel : '…'}`
    : `已思考${timeLabel ? ' ' + timeLabel : '过程'}`

  return (
    <div className={'think-box' + (active ? ' active' : '') + (open ? ' open' : '')}>
      <button
        type="button"
        className="think-head"
        aria-expanded={open}
        onClick={() => {
          setUserToggled(true)
          setOpen((v) => !v)
        }}
      >
        <Brain className={active ? 'pulse-icon' : ''} />
        <span>{headerText}</span>
        {!open && content && (
          <span className="think-preview">
            {content.split('\n').filter((l) => l.trim()).slice(-1)[0]?.replace(/^[#>*\-\s`]+/, '')}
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

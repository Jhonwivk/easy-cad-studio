/** Interactive engineering Markdown renderer with 3D viewport part-focus chips and tabular metrics. */
import { useMemo, useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, Copy, Crosshair, Terminal } from 'lucide-react'
import type { Part } from '../shared/types'
import { isFilenameAutolink } from './markdownUtils'

const METRIC_RE = /^[+-]?(?:Ø\s*)?\d[\d.,]*(?:\s*(?:→|->|~)\s*[+-]?(?:Ø\s*)?\d[\d.,]*)?\s*(?:mm³|mm²|mm|°|deg|%)$/i
const CMD_RE = /^easycad(?:\s+[a-z0-9_.:-]+)*$/i

function CodeBlock({ className, children }: { className?: string; children: ReactNode }) {
  const [copied, setCopied] = useState(false)
  const lang = className?.replace(/^language-/, '') || 'code'
  const raw = String(children).replace(/\n$/, '')

  return (
    <div className="md-codeblock">
      <div className="md-codehead">
        <span className="mono">{lang}</span>
        <button
          type="button"
          className="md-copy"
          title="复制代码"
          onClick={() => {
            void navigator.clipboard?.writeText(raw)
            setCopied(true)
            setTimeout(() => setCopied(false), 1400)
          }}
        >
          {copied ? <Check /> : <Copy />}
          {copied ? '已复制' : '复制'}
        </button>
      </div>
      <pre>
        <code>{raw}</code>
      </pre>
    </div>
  )
}

export function AssistantMarkdown({
  text,
  parts,
  onFocusPart,
}: {
  text: string
  parts: Part[]
  onFocusPart: (key: string) => void
}) {
  const lookup = useMemo(() => {
    const map = new Map<string, Part>()
    for (const p of parts) {
      map.set(p.key, p)
      if (p.label) map.set(p.label, p)
    }
    return map
  }, [parts])

  const partNames = useMemo(() => {
    const labels = parts
      .map((p) => p.label)
      .filter((l): l is string => Boolean(l && l.length >= 2))
      .sort((a, b) => b.length - a.length)
    if (!labels.length) return null
    const escaped = labels.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    return new RegExp(`(${escaped.join('|')})`, 'g')
  }, [parts])

  const decorateText = (content: ReactNode): ReactNode => {
    if (typeof content !== 'string' || !partNames) return content
    const chunks = content.split(partNames)
    if (chunks.length === 1) return content
    return chunks.map((chunk, idx) => {
      const part = lookup.get(chunk)
      if (!part) return chunk
      return (
        <button
          key={idx}
          type="button"
          className="md-part-inline"
          title={`点击在三维视口定位「${part.label}」(${part.key})`}
          onClick={() => onFocusPart(part.key)}
        >
          <span className="md-swatch" style={{ backgroundColor: part.color }} />
          {chunk}
        </button>
      )
    })
  }

  const walkChildren = (nodes: ReactNode): ReactNode => {
    if (typeof nodes === 'string') return decorateText(nodes)
    if (Array.isArray(nodes)) return nodes.map((n, i) => <span key={i}>{walkChildren(n)}</span>)
    return nodes
  }

  return (
    <div className="md-body">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => <h4 className="md-h">{children}</h4>,
          h2: ({ children }) => <h4 className="md-h">{children}</h4>,
          h3: ({ children }) => <h5 className="md-h">{children}</h5>,
          h4: ({ children }) => <h5 className="md-h">{children}</h5>,
          p: ({ children }) => <p className="md-p">{walkChildren(children)}</p>,
          li: ({ children }) => <li className="md-li">{walkChildren(children)}</li>,
          ul: ({ children }) => <ul className="md-ul">{children}</ul>,
          ol: ({ children }) => <ol className="md-ol">{children}</ol>,
          blockquote: ({ children }) => <blockquote className="md-quote">{children}</blockquote>,
          hr: () => <hr className="md-hr" />,
          table: ({ children }) => (
            <div className="md-table-wrap">
              <table className="md-table">{children}</table>
            </div>
          ),
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children, node }) => {
            const raw = String(children).trim()
            const isBlock = Boolean(className) || String(children).includes('\n') || (node?.position && node.position.start.line !== node.position.end.line)
            if (isBlock) {
              return <CodeBlock className={className}>{children}</CodeBlock>
            }
            const part = lookup.get(raw)
            if (part) {
              return (
                <button
                  type="button"
                  className="md-part-chip"
                  title={`点击在三维视口定位「${part.label}」(${part.key})`}
                  onClick={() => onFocusPart(part.key)}
                >
                  <span className="md-swatch" style={{ backgroundColor: part.color }} />
                  <span>{part.key}</span>
                  <Crosshair />
                </button>
              )
            }
            if (METRIC_RE.test(raw)) {
              return <span className="md-metric">{raw}</span>
            }
            if (CMD_RE.test(raw)) {
              return (
                <span className="md-cmd">
                  <Terminal />
                  {raw}
                </span>
              )
            }
            return <code className="md-code">{children}</code>
          },
          a: ({ href, children }) => {
            const label = Array.isArray(children)
              ? children.map((c) => (typeof c === 'string' || typeof c === 'number' ? String(c) : '')).join('')
              : typeof children === 'string' || typeof children === 'number'
                ? String(children)
                : ''
            if (isFilenameAutolink(href, label)) {
              return <code className="md-code">{children}</code>
            }
            return (
              <a href={href} target="_blank" rel="noreferrer" className="md-link">
                {children}
              </a>
            )
          },
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  )
}

/** Modeling experience memory confirmation cards and searchable memory drawer. */
import { useEffect, useState } from 'react'
import { BookMarked, Check, Pencil, Search, Trash2, X } from 'lucide-react'
import { json } from '../shared/types'
import type { MemoryItem, MemoryProposal } from './session'

export type MemoryConfirmEdits = {
  title?: string
  problem?: string
  solution?: string
  tags?: string[]
}

export function MemoryProposalCard({
  proposal,
  interactive = true,
  busy = false,
  onConfirm,
  onDismiss,
}: {
  proposal: MemoryProposal
  interactive?: boolean
  busy?: boolean
  onConfirm?: (proposalId: string, edits?: MemoryConfirmEdits) => Promise<void> | void
  onDismiss?: (proposalId: string) => Promise<void> | void
}) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(proposal.title)
  const [problem, setProblem] = useState(proposal.problem)
  const [solution, setSolution] = useState(proposal.solution)
  const [tagsText, setTagsText] = useState((proposal.tags || []).join(', '))

  useEffect(() => {
    setTitle(proposal.title)
    setProblem(proposal.problem)
    setSolution(proposal.solution)
    setTagsText((proposal.tags || []).join(', '))
  }, [proposal.id, proposal.title, proposal.problem, proposal.solution, proposal.tags])

  const status = proposal.status || 'pending'
  const tags = (editing ? tagsText.split(',') : proposal.tags || []).map((t) => t.trim()).filter(Boolean)

  return (
    <div className={`memory-card status-${status}`} data-proposal-id={proposal.id}>
      <div className="memory-card-head">
        <BookMarked />
        <span className="memory-card-kicker">建模经验建议</span>
        <span className={`memory-status-badge ${status}`}>
          {status === 'confirmed' ? '已保存记忆' : status === 'dismissed' ? '暂未保存' : '待确认'}
        </span>
      </div>

      {editing && status === 'pending' && interactive ? (
        <div className="memory-edit-fields">
          <label>
            <span>标题</span>
            <input
              type="text"
              value={title}
              maxLength={160}
              disabled={busy}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label>
            <span>问题 / 坑点</span>
            <textarea
              rows={2}
              value={problem}
              maxLength={2000}
              disabled={busy}
              onChange={(e) => setProblem(e.target.value)}
            />
          </label>
          <label>
            <span>结论 / 做法</span>
            <textarea
              rows={2}
              value={solution}
              maxLength={2000}
              disabled={busy}
              onChange={(e) => setSolution(e.target.value)}
            />
          </label>
          <label>
            <span>标签（逗号分隔）</span>
            <input
              type="text"
              value={tagsText}
              disabled={busy}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </label>
        </div>
      ) : (
        <div className="memory-card-body">
          <strong className="memory-card-title">{proposal.title}</strong>
          <div className="memory-field">
            <em>问题：</em>
            <span>{proposal.problem}</span>
          </div>
          <div className="memory-field">
            <em>方案：</em>
            <span>{proposal.solution}</span>
          </div>
          {tags.length > 0 && (
            <div className="memory-tags">
              {tags.map((tag) => (
                <span key={tag} className="memory-tag">
                  {tag}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {status === 'pending' && (
        <div className="memory-card-actions">
          {interactive ? (
            <>
              <button
                type="button"
                className="memory-btn primary"
                disabled={busy || !title.trim() || !problem.trim() || !solution.trim()}
                onClick={() => {
                  const cleanTags = tagsText
                    .split(',')
                    .map((t) => t.trim())
                    .filter(Boolean)
                  void onConfirm?.(
                    proposal.id,
                    editing
                      ? {
                          title: title.trim(),
                          problem: problem.trim(),
                          solution: solution.trim(),
                          tags: cleanTags,
                        }
                      : undefined,
                  )
                }}
              >
                <Check />
                确认保存记忆
              </button>
              <button
                type="button"
                className="memory-btn"
                disabled={busy}
                onClick={() => void onDismiss?.(proposal.id)}
              >
                <X />
                暂不保存
              </button>
              <button
                type="button"
                className="memory-btn ghost"
                disabled={busy}
                title={editing ? '完成编辑' : '编辑后再保存'}
                onClick={() => setEditing((v) => !v)}
              >
                <Pencil />
                {editing ? '预览' : '编辑'}
              </button>
            </>
          ) : (
            <span className="memory-pending-hint">本轮生成完成后可确认保存</span>
          )}
        </div>
      )}
    </div>
  )
}

export function MemoryProposalList({
  proposals,
  interactive = true,
  busy = false,
  onConfirm,
  onDismiss,
}: {
  proposals?: MemoryProposal[]
  interactive?: boolean
  busy?: boolean
  onConfirm?: (proposalId: string, edits?: MemoryConfirmEdits) => Promise<void> | void
  onDismiss?: (proposalId: string) => Promise<void> | void
}) {
  if (!proposals?.length) return null
  return (
    <div className="memory-proposals">
      {proposals.map((proposal) => (
        <MemoryProposalCard
          key={proposal.id}
          proposal={proposal}
          interactive={interactive}
          busy={busy}
          onConfirm={onConfirm}
          onDismiss={onDismiss}
        />
      ))}
    </div>
  )
}

async function fetchMemories(query: string): Promise<MemoryItem[]> {
  const qs = new URLSearchParams({ limit: '20' })
  if (query.trim()) qs.set('query', query.trim())
  const res = await json<{ items: MemoryItem[] }>(`/api/design/memories?${qs.toString()}`, {
    cache: 'no-store',
  })
  return res.items || []
}

export function MemoryPanel({
  open,
  onClose,
  memories = [],
  onDelete,
  onSearch,
}: {
  open: boolean
  onClose: () => void
  memories?: MemoryItem[]
  onDelete: (id: string) => Promise<void> | void
  onSearch?: (query: string) => Promise<MemoryItem[]>
}) {
  const [query, setQuery] = useState('')
  const [items, setItems] = useState<MemoryItem[]>(memories)
  const [loading, setLoading] = useState(false)
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!query.trim()) {
      setItems(memories)
    }
  }, [memories, query])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    const clean = query.trim()
    const timer = setTimeout(
      async () => {
        setLoading(true)
        setError('')
        try {
          const next = onSearch ? await onSearch(clean) : await fetchMemories(clean)
          if (!cancelled) setItems(next)
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : '读取记忆失败')
            if (!clean) setItems(memories)
          }
        } finally {
          if (!cancelled) setLoading(false)
        }
      },
      clean ? 160 : 0,
    )
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [open, query, onSearch])

  if (!open) return null

  return (
    <section className="memory-drawer" role="dialog" aria-label="建模经验记忆">
      <div className="memory-drawer-head">
        <BookMarked />
        <strong>建模经验记忆</strong>
        <span className="memory-count">{items.length} 条</span>
        <i />
        <button type="button" className="tool" onClick={onClose} title="关闭记忆抽屉" aria-label="关闭记忆抽屉">
          <X />
        </button>
      </div>
      <div className="memory-search">
        <Search />
        <input
          type="search"
          aria-label="搜索记忆"
          placeholder="搜索问题、方案或标签…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {query && (
          <button
            type="button"
            className="memory-clear"
            aria-label="清空搜索"
            onClick={() => setQuery('')}
          >
            <X />
          </button>
        )}
      </div>
      {error && (
        <div className="memory-error" role="alert">
          {error}
        </div>
      )}
      <div className="memory-list">
        {loading && !items.length ? (
          <div className="memory-empty">正在检索记忆…</div>
        ) : !items.length ? (
          <div className="memory-empty">
            {query.trim() ? '没有匹配的建模经验记忆' : '暂无已保存的建模经验记忆。AI 提出建议后可在此确认保存。'}
          </div>
        ) : (
          items.map((item) => (
            <article key={item.id} className="memory-item" data-memory-id={item.id}>
              <div className="memory-item-head">
                <strong>{item.title}</strong>
                <button
                  type="button"
                  className="memory-delete"
                  title="删除记忆"
                  aria-label={`删除记忆：${item.title}`}
                  disabled={deletingId === item.id}
                  onClick={async () => {
                    setDeletingId(item.id)
                    setError('')
                    try {
                      await onDelete(item.id)
                      setItems((prev) => prev.filter((x) => x.id !== item.id))
                    } catch (err) {
                      setError(err instanceof Error ? err.message : '删除失败')
                    } finally {
                      setDeletingId(null)
                    }
                  }}
                >
                  <Trash2 />
                </button>
              </div>
              <div className="memory-field">
                <em>问题：</em>
                <span>{item.problem}</span>
              </div>
              <div className="memory-field">
                <em>方案：</em>
                <span>{item.solution}</span>
              </div>
              <div className="memory-item-meta">
                {item.tags?.length > 0 && (
                  <div className="memory-tags">
                    {item.tags.map((tag) => (
                      <span key={tag} className="memory-tag">
                        {tag}
                      </span>
                    ))}
                  </div>
                )}
                {item.project_name && <span className="memory-source">来自 {item.project_name}</span>}
              </div>
            </article>
          ))
        )}
      </div>
    </section>
  )
}

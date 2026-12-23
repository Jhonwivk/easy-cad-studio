/** The native design conversation. The browser supplies references and a view, never a modelling plan. */
import { pairReading, summary, type Pair } from '../checks/results'
import { useState, useEffect, useRef } from 'react'
import {
  ArrowUp,
  BookMarked,
  ImagePlus,
  Box,
  Check,
  Copy,
  FilePlus2,
  LoaderCircle,
  PanelRightClose,
  ScanEye,
  Sparkles,
  Square,
  Undo2,
  X,
} from 'lucide-react'
import { type Hit, fmt, json, surfaceName } from '../shared/types'
import { HitIcon } from '../shared/inspect'
import { ProjectBrief, Review, readReference } from './review'
import { AssistantMarkdown } from './AssistantMarkdown'
import { ThinkingStream } from './ThinkingBlock'
import { MemoryPanel, MemoryProposalList, type MemoryConfirmEdits } from './MemoryPanel'
import './design.css'

import type { SessionControl } from './session'
import type { DmuRunOptions } from '../assembly/dmuTypes'

function CopyMessageButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      className="msg-copy"
      title="复制回复"
      onClick={() => {
        void navigator.clipboard?.writeText(text)
        setCopied(true)
        setTimeout(() => setCopied(false), 1400)
      }}
    >
      {copied ? <Check /> : <Copy />}
    </button>
  )
}

export function DesignPanel({
  issue,
  clearIssue,
  displayedId,
  session,
  picks,
  label,
  drop,
  close,
  send,
  ready,
  relation,
  canSend,
  reviewing,
  switchView,
  choosePart,
  clearRelation,
  onPinCandidate,
  onRunDmu,
  onInferDmu,
  onSelectPose,
  draftInsert,
  onConsumeDraftInsert,
}: {
  issue?: Pair
  clearIssue: () => void
  displayedId: string
  canSend: boolean
  reviewing: boolean
  switchView: () => void
  choosePart: (key: string) => void
  onPinCandidate?: () => void
  onRunDmu?: (opts: DmuRunOptions) => void
  onInferDmu?: () => void
  onSelectPose?: (label: string, value: number) => void
  draftInsert?: string
  onConsumeDraftInsert?: () => void
  relation: string
  clearRelation: () => void
  session: SessionControl
  picks: Hit[]
  label: (h: Hit) => string
  drop: (n: number) => void
  close: () => void
  send: (
    text: string,
    includeView: boolean,
    attachment: string,
    instanceScope?: 'shared' | 'fork',
  ) => Promise<boolean>
  ready: boolean
}) {
  const { state, act, busy, pending, running } = session
  const { project, job, model, connected } = state!
  const engineNames = { agy: 'Antigravity', codex: 'Codex', gemini: 'Gemini' } as const
  const engine = state!.engine || 'agy'
  const engines = state!.engines || (connected ? [engine] : [])
  const engineLabel = engineNames[engine]
  const nextEngine = engines.length > 1 ? engines[(engines.indexOf(engine) + 1) % engines.length] : undefined
  const [text, setText] = useState('')
  const [view, setView] = useState(true)
  const [editing, setEditing] = useState(false)
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [instanceScope, setInstanceScope] = useState<'shared' | 'fork'>('shared')

  const sharedPeerGroup = (() => {
    if (!picks.length || !model.parts.length) return null
    const byKey = new Map(model.parts.map((p) => [p.key, p]))
    const lockedSet = new Set(project.locked || [])
    for (const h of picks) {
      const part = byKey.get(h.key)
      if (!part?.part_def) continue
      const peers = model.parts.filter((p) => p.part_def === part.part_def)
      if (peers.length > 1) {
        const lockedPeers = peers.filter((p) => lockedSet.has(p.key))
        return {
          partDef: part.part_def,
          peers,
          lockedPeers,
        }
      }
    }
    return null
  })()

  useEffect(() => {
    if (!sharedPeerGroup) {
      setInstanceScope('shared')
    } else if (sharedPeerGroup.lockedPeers.length > 0) {
      setInstanceScope('fork')
    }
  }, [sharedPeerGroup?.partDef, sharedPeerGroup?.lockedPeers.length])

  useEffect(() => {
    if (!draftInsert) return
    setText((prev) => (prev.includes(draftInsert.trim()) ? prev : draftInsert + prev))
    onConsumeDraftInsert?.()
  }, [draftInsert])
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [attachment, attach] = useState('')
  const [imageError, setImageError] = useState('')
  const [reading, read] = useState(false)
  const photo = useRef<HTMLInputElement>(null)
  async function addImage(file: File) {
    if (reading || pending) return
    read(true)
    setImageError('')
    try {
      attach(await readReference(file))
    } catch {
      setImageError('无法读取图片，请选择 PNG、JPEG 或 WebP')
    } finally {
      read(false)
    }
  }
  // When a new preview replaces a picked object during typing, retain the text
  // and ask for a new pick. No face index silently crosses revisions.
  const [lostPick, warn] = useState(false)
  const [pickedVersion, remember] = useState<string | null>(null)
  useEffect(() => {
    if (!text.trim()) {
      remember(null)
      warn(false)
    } else if (picks.length || relation) {
      remember(displayedId)
      warn(false)
    } else if (pickedVersion !== null) {
      warn(pickedVersion !== displayedId)
      remember(null)
    }
  }, [displayedId, picks, relation, text, pickedVersion])
  const chat = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const lines = project.messages
  const review = !job && !reviewing && project.draft ? model.checks : null
  const status = review?.status
  useEffect(() => {
    const el = chat.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120
    if (nearBottom) el.scrollTop = el.scrollHeight
  }, [lines.length, job?.status, job?.note, job?.thinking, job?.thinking_entries?.length, status])
  const disabled = lostPick || pending || reading || editing || !!job?.changing || !connected || !canSend
  async function postMemoryAction(route: string, payload: Record<string, unknown>) {
    setMemoryBusy(true)
    try {
      if (!running) {
        await act(route, payload)
      } else {
        await json('/api/' + route, {
          method: 'POST',
          headers: { 'X-EasyCAD': '1', 'Content-Type': 'application/json' },
          body: JSON.stringify({ project: state!.active, ...payload }),
        })
      }
    } finally {
      setMemoryBusy(false)
    }
  }
  async function confirmProposal(messageIndex: number, proposalId: string, edits?: MemoryConfirmEdits) {
    await postMemoryAction('design/memory/confirm', {
      project: state!.active,
      message_index: messageIndex,
      proposal_id: proposalId,
      ...(edits || {}),
    })
  }
  async function dismissProposal(messageIndex: number, proposalId: string) {
    await postMemoryAction('design/memory/dismiss', {
      project: state!.active,
      message_index: messageIndex,
      proposal_id: proposalId,
    })
  }
  async function deleteMemoryItem(id: string) {
    await postMemoryAction('design/memory/delete', { id })
  }
  async function submit() {
    if (disabled || !text.trim()) return
    const scopeArg = sharedPeerGroup ? instanceScope : undefined
    if (await send(text, view, attachment, scopeArg)) {
      setText('')
      attach('')
    }
  }
  return (
    <aside className="designer" aria-label="设计助手">
      <div className="designer-head">
        <Sparkles />
        设计助手
        <i />
        <button
          type="button"
          className={'memory-trigger' + (memoryOpen ? ' open' : '')}
          title="查看或检索建模经验记忆"
          aria-label="建模经验记忆"
          aria-expanded={memoryOpen}
          onClick={() => setMemoryOpen((v) => !v)}
        >
          <BookMarked />
          <span>记忆</span>
          {(state!.memories?.length ?? 0) > 0 && (
            <span className="memory-trigger-count">{state!.memories!.length}</span>
          )}
        </button>
        {nextEngine ? (
          <button
            className={connected ? 'engine available' : 'engine'}
            disabled={busy}
            title={`当前使用 ${engineLabel}，点击切换为 ${engineNames[nextEngine]}`}
            onClick={() => void act('design/engine', { engine: nextEngine })}
          >
            {engineLabel}
          </button>
        ) : (
          <span
            className={connected ? 'engine available' : 'engine'}
            title={connected ? `使用本机 ${engineLabel}` : '未找到本机设计引擎 CLI'}
          >
            {engineLabel}
          </span>
        )}
        <button className="tool" onClick={close} title="收起设计助手">
          <PanelRightClose />
        </button>
      </div>
      <MemoryPanel
        open={memoryOpen}
        onClose={() => setMemoryOpen(false)}
        memories={state!.memories || []}
        onDelete={deleteMemoryItem}
      />
      <ProjectBrief
        value={project.brief || ''}
        disabled={pending}
        editing={editing}
        setEditing={setEditing}
        save={(text) => act('design/brief', { text })}
      />
      <div className="dialog" ref={chat} role="log">
        {!lines.length && (
          <div className="greeting">
            <strong>{model.parts.length ? '想改哪里？' : '想设计什么？'}</strong>
            <p>
              {model.parts.length
                ? '选中零件、面或边，告诉我想怎么改。也可以直接描述新设计。'
                : '描述用途、形状或尺寸。模型生成后，可以在画面里点选并继续修改。'}
            </p>
            {model.parts.length > 0 && (
              <button disabled={busy} onClick={() => act('new')}>
                <FilePlus2 />
                从空白开始
              </button>
            )}
          </div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={'line ' + line.role}>
            {line.role === 'ai' && (
              <div className="author">
                <Sparkles />
                设计助手
                <i />
                <CopyMessageButton text={line.text} />
              </div>
            )}
            {line.supplement && <div className="cited">生成中补充</div>}
            {line.attached && (
              <div className="cited">
                <ImagePlus /> 已附参考图
              </div>
            )}
            {line.picks?.map((p, k) => (
              <button
                key={k}
                type="button"
                className="cited cited-btn"
                title={`定位零件：${p.label}`}
                onClick={() => choosePart(p.key)}
              >
                <Box />
                {p.path?.length ? p.path.join(' / ') + ' / ' : ''}
                {p.label}
                {p.surface ? ' · ' + surfaceName(p.surface) : ''}
              </button>
            ))}
            {line.issue && <div className="cited">检查引用 · {pairReading(line.issue)}</div>}
            {line.role === 'ai' && (line.thinking_entries?.length || line.thinking) && (
              <ThinkingStream
                entries={line.thinking_entries}
                fallbackText={line.thinking}
                fallbackDurationMs={line.thinking_ms}
                hasReply
              />
            )}
            {line.role === 'ai' ? (
              <AssistantMarkdown
                text={line.text}
                parts={model.parts}
                onFocusPart={choosePart}
                onRunDmu={onRunDmu}
                onInferDmu={onInferDmu}
                onSelectPose={onSelectPose}
              />
            ) : (
              line.text
            )}
            {line.role === 'ai' && !!line.memory_proposals?.length && (
              <MemoryProposalList
                proposals={line.memory_proposals}
                interactive
                busy={memoryBusy || pending}
                onConfirm={(proposalId, edits) => confirmProposal(i, proposalId, edits)}
                onDismiss={(proposalId) => dismissProposal(i, proposalId)}
              />
            )}
            {line.role === 'error' && (
              <button
                className="retry"
                onClick={() => {
                  setText(lines[i - 1]?.text || '')
                  input.current?.focus()
                }}
              >
                <Undo2 />
                重新编辑
              </button>
            )}
          </div>
        ))}
        {review && (
          <div className="line info" role="status">
            工程检查 · {summary(review)}
            {review.recheck && ' · 原问题复查为' + pairReading(review.recheck)}
          </div>
        )}
        {job && (
          <div className="job" role="status">
            <div className="job-head">
              <LoaderCircle className="spin" />
              <span>{job.status}</span>
            </div>
            <ThinkingStream
              entries={job.thinking_entries}
              fallbackText={job.thinking}
              fallbackActive={Boolean(job.thinking_active)}
              fallbackDurationMs={job.thinking_ms}
              hasReply={Boolean(job.note)}
            />
            {job.note && (
              <div className="job-note">
                <AssistantMarkdown text={job.note} parts={model.parts} onFocusPart={choosePart} />
              </div>
            )}
            {!!job.memory_proposals?.length && (
              <MemoryProposalList proposals={job.memory_proposals} interactive={false} />
            )}
          </div>
        )}
      </div>
      <div className="composer">
        {project.draft && (
          <>
            {(project.candidates?.length ?? 0) > 1 && (
              <div className="candidate-list" role="tablist" aria-label="候选方案对比切换">
                <div className="candidate-list-head">
                  <span>候选方案对比</span>
                  <span className="mono">{project.candidates!.length} / 8</span>
                </div>
                <div className="candidate-cards">
                  {project.candidates!.map((cand, idx) => {
                    const active = cand.id === project.draft?.id && (!job || displayedId === cand.id)
                    const m = cand.metrics
                    const volDelta = m?.volume_delta_mm3
                    return (
                      <button
                        key={cand.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={'candidate-card' + (active ? ' on' : '')}
                        title={cand.name || `方案 ${idx + 1}`}
                        disabled={pending}
                        onClick={() => {
                          onPinCandidate?.()
                          void act('select_candidate', { version: cand.id })
                        }}
                      >
                        <div className="candidate-card-top">
                          <span className="candidate-idx">方案 {idx + 1}</span>
                          <span className="candidate-title">{cand.name || '未命名方案'}</span>
                        </div>
                        {m && (
                          <div className="candidate-metrics">
                            {m.changed_labels?.length ? (
                              <span className="changed-parts">改：{m.changed_labels.join('、')}</span>
                            ) : (
                              m.changed_parts != null && <span>改 {m.changed_parts} 件</span>
                            )}
                            {volDelta != null && Math.abs(volDelta) > 0.01 && (
                              <span>
                                ΔV {volDelta > 0 ? '+' : ''}
                                {fmt(volDelta)} mm³
                              </span>
                            )}
                            {m.overlaps != null && (
                              <span className={m.overlaps > 0 ? 'warn' : 'ok'}>
                                {m.overlaps === 0 ? '0 重叠' : m.overlaps + ' 重叠'}
                              </span>
                            )}
                            {m.targets_total != null && (
                              <span className={m.targets_met === m.targets_total ? 'ok' : 'warn'}>
                                {m.targets_met}/{m.targets_total} 达标
                              </span>
                            )}
                          </div>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
            {!job && (
              <>
                <Review
                  key={model.id}
                  model={model}
                  before={state!.before}
                  reviewing={reviewing}
                  switchView={switchView}
                  choose={choosePart}
                />
                <div className="decision">
                  <b>{reviewing ? '正在查看上一稿' : '候选方案'}</b>
                  <i />
                  <button disabled={busy || !ready} onClick={() => act('discard')}>
                    放弃
                  </button>
                  <button className="primary" disabled={busy || !ready} onClick={() => act('accept')}>
                    <Check />
                    采用
                  </button>
                </div>
              </>
            )}
          </>
        )}
        {relation && (
          <div className="attachments">
            <button onClick={clearRelation}>
              <Box />
              <span>{relation}</span>
              <X />
            </button>
          </div>
        )}
        {issue && (
          <button className="check-reference" title="移除问题引用" onClick={clearIssue}>
            <span>
              {pairReading(issue)} · {label({ key: issue.a })} ↔ {label({ key: issue.b })}
            </span>
            <X />
          </button>
        )}
        {!issue && !!picks.length && (
          <div className="attachments">
            {picks.map((h, i) => (
              <button key={i} title={label(h)} onClick={() => drop(i)}>
                <HitIcon hit={h} />
                <span>{label(h)}</span>
                <X />
              </button>
            ))}
            {picks.length === 1 && picks[0].point && (
              <small>XYZ　{picks[0].point.map(fmt).join(' / ')} mm</small>
            )}
          </div>
        )}
        {sharedPeerGroup && (
          <div
            data-instance-scope=""
            style={{
              display: 'grid',
              gap: 5,
              padding: '6px 8px',
              marginBottom: 6,
              borderRadius: 6,
              background: 'var(--slot)',
              border: '1px solid var(--rule-strong)',
              fontSize: 11,
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, flexWrap: 'wrap' }}>
              <span>同定义共享件（共 {sharedPeerGroup.peers.length} 件）</span>
              <div style={{ display: 'inline-flex', gap: 4 }}>
                <button
                  type="button"
                  data-scope-shared=""
                  aria-pressed={instanceScope === 'shared'}
                  disabled={sharedPeerGroup.lockedPeers.length > 0}
                  onClick={() => setInstanceScope('shared')}
                  style={{
                    height: 22,
                    padding: '0 7px',
                    borderRadius: 4,
                    fontSize: 10.5,
                    fontWeight: instanceScope === 'shared' ? 600 : 400,
                    background: instanceScope === 'shared' ? 'var(--accent, #3b82f6)' : 'transparent',
                    color: instanceScope === 'shared' ? '#fff' : 'inherit',
                    border: '1px solid var(--rule-strong)',
                    opacity: sharedPeerGroup.lockedPeers.length > 0 ? 0.45 : 1,
                  }}
                >
                  同步改全部 ({sharedPeerGroup.peers.length})
                </button>
                <button
                  type="button"
                  data-scope-fork=""
                  aria-pressed={instanceScope === 'fork'}
                  onClick={() => setInstanceScope('fork')}
                  style={{
                    height: 22,
                    padding: '0 7px',
                    borderRadius: 4,
                    fontSize: 10.5,
                    fontWeight: instanceScope === 'fork' ? 600 : 400,
                    background: instanceScope === 'fork' ? 'var(--accent, #3b82f6)' : 'transparent',
                    color: instanceScope === 'fork' ? '#fff' : 'inherit',
                    border: '1px solid var(--rule-strong)',
                  }}
                >
                  仅独立派生当前件
                </button>
              </div>
            </div>
            {sharedPeerGroup.lockedPeers.length > 0 && (
              <small style={{ color: '#f59e0b', fontSize: 10.5 }}>
                包含锁定件（{sharedPeerGroup.lockedPeers.map((p) => p.label).join('、')}），已自动切为独立派生以保护锁定件
              </small>
            )}
          </div>
        )}
        {attachment && (
          <div className="reference-image">
            <img alt="待发送的参考图" src={attachment} />
            参考图
            <button aria-label="移除参考图" disabled={pending} onClick={() => attach('')}>
              <X />
            </button>
          </div>
        )}
        {imageError && <small role="alert">{imageError}</small>}
        {lostPick && (
          <div role="alert" className="lost-pick">
            模型已更新，原引用已失效。请重新点选。<button onClick={() => warn(false)}>不带引用继续</button>
          </div>
        )}
        <div className="entry">
          <textarea
            aria-label="描述设计意图"
            rows={3}
            ref={input}
            value={text}
            disabled={pending || reviewing}
            onPaste={(e) => {
              const f = e.clipboardData.files[0]
              if (f?.type.startsWith('image/')) {
                e.preventDefault()
                void addImage(f)
              }
            }}
            maxLength={12000}
            placeholder={
              reviewing
                ? '返回候选后继续修改'
                : job
                  ? '补充要求，或选中已生成的部位…'
                  : !connected
                    ? '未找到本机设计引擎'
                    : issue
                      ? '想怎么处理这里？可以指定保留哪一件。'
                      : picks.length
                        ? '想对选中的位置做什么？'
                        : project.draft
                          ? '继续修改这个方案…'
                          : '描述你想创建或修改的模型…'
            }
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void submit()
              }
            }}
          />
          <div className="send-row">
            <input
              hidden
              ref={photo}
              type="file"
              aria-label="参考图文件"
              accept="image/jpeg,image/png,image/webp"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void addImage(f)
                e.target.value = ''
              }}
            />
            <button
              className="attach"
              disabled={pending || reading || reviewing}
              onClick={() => photo.current?.click()}
              title="添加参考图，也可以粘贴图片"
            >
              <ImagePlus />
              {reading ? '读取中' : '参考图'}
            </button>
            {model.parts.length > 0 && (
              <button
                disabled={reviewing}
                className={view ? 'attach enabled' : 'attach'}
                aria-pressed={view}
                title="附带当前三维视图截图"
                onClick={() => setView(!view)}
              >
                <ScanEye />
                {view ? '附带视图' : '不附截图'}
              </button>
            )}
            <i />
            {job ? (
              <button className="stop" disabled={pending} onClick={() => act('stop')} title="停止生成">
                <Square />
                停止
              </button>
            ) : null}
            <button
              className={'send' + (job ? ' supplement' : '')}
              title={job ? '中断当前计算，按补充要求继续' : '发送'}
              aria-label={job ? '补充要求' : '发送'}
              disabled={disabled || !text.trim()}
              onClick={() => void submit()}
            >
              {job ? '补充' : <ArrowUp />}
            </button>
          </div>
        </div>
        <small className="privacy">
          {job
            ? '补充会中断当前计算，并沿用原要求继续设计'
            : `发送时将请求、引用、附图和模型上下文交给 ${engineLabel}`}
        </small>
      </div>
    </aside>
  )
}

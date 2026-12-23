/** Inspect the assembly at its original pose with severity grouping, exemptions, batch AI fix and resolution diff. */
import { useMemo, useState } from 'react'
import {
  Activity,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Crosshair,
  LoaderCircle,
  ScanSearch,
  ShieldCheck,
  Sparkles,
  Undo2,
} from 'lucide-react'
import type { Model } from '../design/session'
import type { DmuRunOptions } from '../assembly/dmuTypes'
import {
  collectTriagedIssues,
  computeResolutionDiff,
  groupIssuesByPart,
  number,
  pairReading,
  summary,
  volume,
  type Checks,
  type ExemptionKind,
  type Pair,
  type TriagedIssue,
} from './results'
import './checks.css'

export type ExemptionRequest =
  | { mode: 'flexible_part'; action: 'add' | 'remove'; key: string }
  | { mode: 'pair'; action: 'add' | 'remove'; a: string; b: string; kind?: ExemptionKind; reason?: string }

export function ChecksPanel({
  model,
  beforeChecks,
  open,
  toggle,
  run,
  choose,
  label,
  active,
  busy = false,
  canFix = true,
  onExempt,
  onBatchFix,
  dmuRunning = false,
  onRunDmu,
  onCancelDmu,
  onJumpPose,
  onToggleDfaOverlay,
  dfaOverlayVisible = false,
}: {
  model: Model
  beforeChecks?: Checks | null
  open: boolean
  toggle: () => void
  run: () => void
  choose: (keys: string[], pair?: Pair) => void
  label: (key: string) => string
  active?: Pair
  busy?: boolean
  canFix?: boolean
  onExempt?: (req: ExemptionRequest) => void
  onBatchFix?: (issues: TriagedIssue[]) => void
  dmuRunning?: boolean
  onRunDmu?: (opts: DmuRunOptions) => void
  onCancelDmu?: () => void
  onJumpPose?: (jointIndex: number, value: number) => void
  onToggleDfaOverlay?: () => void
  dfaOverlayVisible?: boolean
}) {
  const c = model.checks,
    a = model.assembly,
    dmu = model.dmu,
    e = model.exchange
  const [viewMode, setViewMode] = useState<'all' | 'critical' | 'by_part'>('all')
  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const [exemptMenuId, setExemptMenuId] = useState<string | null>(null)
  const [exemptOpen, setExemptOpen] = useState(false)
  const [diffOpen, setDiffOpen] = useState(false)

  const allIssues = useMemo(() => collectTriagedIssues(c), [c])
  const criticalIssues = useMemo(() => allIssues.filter((i) => i.severity === 'critical'), [allIssues])
  const partGroups = useMemo(() => groupIssuesByPart(allIssues), [allIssues])
  const resolutionDiff = useMemo(() => computeResolutionDiff(beforeChecks, c), [beforeChecks, c])

  const visibleIssues = viewMode === 'critical' ? criticalIssues : allIssues
  const visibleIdSet = useMemo(() => new Set(visibleIssues.map((i) => i.id)), [visibleIssues])
  const selectedIds = checkedIds.filter((id) => visibleIdSet.has(id))
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds])
  const batchTargets = selectedIds.length > 0 ? visibleIssues.filter((i) => selectedSet.has(i.id)) : visibleIssues

  const toggleChecked = (id: string) => {
    setCheckedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }
  const toggleAllVisible = () => {
    if (selectedIds.length === visibleIssues.length && visibleIssues.length > 0) {
      setCheckedIds((prev) => prev.filter((id) => !visibleIdSet.has(id)))
    } else {
      setCheckedIds(visibleIssues.map((i) => i.id))
    }
  }

  const expectedOverlaps = c?.expected_overlaps ?? []
  const review = c?.recheck
  const warn =
    allIssues.length > 0 ||
    !!a?.issues.length ||
    !!c?.targets?.some((t) => t.met === false) ||
    c?.status === 'error' ||
    c?.status === 'partial'
  const valid = c?.invalid && model.parts.length - c.invalid.length
  const count = c?.total ?? 0

  const renderIssueCard = (item: TriagedIssue) => {
    const isPressed = Boolean(
      item.pair && active?.a === item.pair.a && active?.b === item.pair.b,
    )
    const isChecked = selectedSet.has(item.id)
    const menuOpen = exemptMenuId === item.id
    const badgeText =
      item.kind === 'floating'
        ? '悬空'
        : item.kind === 'mate'
          ? '未闭合'
          : item.kind === 'unknown'
            ? '未核实'
            : item.severity === 'critical'
              ? '严重'
              : '轻微'
    return (
      <div
        key={item.id}
        className={
          'finding-card ' +
          (item.kind === 'overlap' ? 'overlap ' : item.kind === 'unknown' ? '' : 'fail ') +
          (isPressed ? 'active ' : '') +
          (isChecked ? 'checked' : '')
        }
      >
        <div className="finding-row">
          {onBatchFix && item.kind !== 'unknown' && (
            <input
              type="checkbox"
              className="finding-check"
              aria-label={`选择问题 ${item.keys.map(label).join(' 与 ')}`}
              checked={isChecked}
              onChange={() => toggleChecked(item.id)}
            />
          )}
          <button
            type="button"
            className="finding-main"
            aria-pressed={isPressed}
            onClick={() => choose(item.keys, item.pair)}
          >
            <span className="finding-title">
              <Crosshair />
              <em className={'sev-tag ' + item.severity}>{badgeText}</em>
              {item.summaryText}
            </span>
            <div className="finding-parts">
              {item.kind === 'floating'
                ? label(item.keys[0])
                : item.kind === 'mate' && item.mate?.label
                  ? `${item.mate.label} (${label(item.keys[0])} ↔ ${label(item.keys[1])})`
                  : `${label(item.keys[0])} ↔ ${label(item.keys[1])}`}
            </div>
            {item.floating?.nearest_part && item.floating.nearest_distance_mm != null && (
              <small>
                最近邻 {label(item.floating.nearest_part)} ({number(item.floating.nearest_distance_mm)} mm)
              </small>
            )}
            {item.pair?.error && <small>{item.pair.error}</small>}
            {item.pair?.state === 'overlap' && !item.pair.mesh && <small>区域网格不可用</small>}
          </button>
          {onExempt && item.kind === 'overlap' && item.pair && (
            <button
              type="button"
              className="finding-exempt-btn"
              title="标记为允许过盈或柔性件"
              disabled={busy}
              onClick={() => setExemptMenuId(menuOpen ? null : item.id)}
            >
              豁免
            </button>
          )}
        </div>
        {menuOpen && onExempt && item.pair && (
          <div className="finding-exempt-menu" data-exempt-menu="">
            <button
              type="button"
              onClick={() => {
                setExemptMenuId(null)
                onExempt({
                  mode: 'pair',
                  action: 'add',
                  a: item.pair!.a,
                  b: item.pair!.b,
                  kind: 'press_fit',
                  reason: '过盈配合',
                })
              }}
            >
              允许过盈/压配
            </button>
            <button
              type="button"
              onClick={() => {
                setExemptMenuId(null)
                onExempt({
                  mode: 'pair',
                  action: 'add',
                  a: item.pair!.a,
                  b: item.pair!.b,
                  kind: 'thread',
                  reason: '螺纹咬合',
                })
              }}
            >
              允许螺纹咬合
            </button>
            <button
              type="button"
              onClick={() => {
                setExemptMenuId(null)
                onExempt({ mode: 'flexible_part', action: 'add', key: item.pair!.a })
              }}
            >
              标「{label(item.pair.a)}」为柔性件
            </button>
            <button
              type="button"
              onClick={() => {
                setExemptMenuId(null)
                onExempt({ mode: 'flexible_part', action: 'add', key: item.pair!.b })
              }}
            >
              标「{label(item.pair.b)}」为柔性件
            </button>
          </div>
        )}
      </div>
    )
  }

  return (
    <>
      <button className="check-toggle" onClick={toggle} aria-expanded={open}>
        <ScanSearch />
        工程检查<span className={warn ? 'attention' : ''}>{summary(c)}</span>
        {open ? <ChevronDown /> : <ChevronRight />}
      </button>
      {open && (
        <section className="check-list" aria-label="装配检查记录">
          {resolutionDiff && (
            <div className="resolution-diff" data-resolution-diff="">
              <button
                type="button"
                className="resolution-diff-head"
                onClick={() => setDiffOpen((v) => !v)}
              >
                <CheckCircle2 />
                <strong>本轮修复消号</strong>
                <span className="diff-chips">
                  <em className="ok">已消除 {resolutionDiff.resolved.length}</em>
                  {resolutionDiff.remaining.length > 0 && (
                    <em className="warn">仍存在 {resolutionDiff.remaining.length}</em>
                  )}
                  {resolutionDiff.introduced.length > 0 && (
                    <em className="bad">新引入 {resolutionDiff.introduced.length}</em>
                  )}
                </span>
              </button>
              {diffOpen && (
                <div className="resolution-diff-body">
                  {resolutionDiff.resolved.map((it) => (
                    <div key={'res-' + it.id} className="diff-line ok">
                      ✓ 已消除：{it.keys.map(label).join(' ↔ ')}（{it.summaryText}）
                    </div>
                  ))}
                  {resolutionDiff.introduced.map((it) => (
                    <button
                      key={'new-' + it.id}
                      type="button"
                      className="diff-line bad"
                      onClick={() => choose(it.keys, it.pair)}
                    >
                      + 新引入：{it.keys.map(label).join(' ↔ ')}（{it.summaryText}）
                    </button>
                  ))}
                  {resolutionDiff.remaining.map((it) => (
                    <button
                      key={'rem-' + it.id}
                      type="button"
                      className="diff-line warn"
                      onClick={() => choose(it.keys, it.pair)}
                    >
                      • 仍存在：{it.keys.map(label).join(' ↔ ')}（{it.summaryText}）
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {review && (
            <div className="rechecked">
              <b>所选问题复查</b>
              <div>
                {label(review.a)} ↔ {label(review.b)}
              </div>
              {review.previous != null && <div>原重叠 {volume(review.previous)}</div>}
              <strong>{pairReading(review)}</strong>
            </div>
          )}
          <h4>静态干涉与空间核验</h4>
          {(!c || c.status === 'error') && (
            <>
              <p>{c?.error || '以当前装配位置检查所有零件。'}</p>
              <button className="run-check" onClick={run}>
                检查当前版本
              </button>
            </>
          )}
          {c?.status === 'running' && <p role="status">正在核对实体，可继续设计。</p>}
          {c?.total != null && (
            <>
              <p>
                {count === 0
                  ? '仅一个零件，无零件对'
                  : '共 ' + count + ' 对 · 排除 ' + c.excluded + ' · 求交 ' + c.tested}
                {!!c.unknown && ' · 未核实 ' + c.unknown}
              </p>
              {allIssues.length > 0 && (
                <>
                  <div className="check-triage-bar">
                    <div className="triage-tabs" role="tablist" aria-label="问题筛选">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={viewMode === 'all'}
                        className={viewMode === 'all' ? 'active' : ''}
                        onClick={() => setViewMode('all')}
                      >
                        全部 ({allIssues.length})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={viewMode === 'critical'}
                        className={viewMode === 'critical' ? 'active' : ''}
                        onClick={() => setViewMode('critical')}
                      >
                        严重 ({criticalIssues.length})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={viewMode === 'by_part'}
                        className={viewMode === 'by_part' ? 'active' : ''}
                        onClick={() => setViewMode('by_part')}
                      >
                        按零件 ({partGroups.length})
                      </button>
                    </div>
                    {onBatchFix && (
                      <div className="batch-fix-bar">
                        {viewMode !== 'by_part' && (
                          <label className="batch-select-all">
                            <input
                              type="checkbox"
                              checked={visibleIssues.length > 0 && selectedIds.length === visibleIssues.length}
                              onChange={toggleAllVisible}
                            />
                            全选
                          </label>
                        )}
                        <button
                          type="button"
                          className="batch-fix-btn"
                          data-batch-fix=""
                          disabled={busy || !canFix || batchTargets.length === 0}
                          onClick={() => onBatchFix(batchTargets)}
                        >
                          <Sparkles />
                          {selectedIds.length > 0
                            ? `交给 AI 修复已选 (${selectedIds.length})`
                            : `一键交 AI 修复 (${batchTargets.length})`}
                        </button>
                      </div>
                    )}
                  </div>
                  {viewMode === 'by_part' ? (
                    <div className="part-issue-groups" data-part-groups="">
                      {partGroups.map((grp) => (
                        <div key={grp.key} className="part-group-card">
                          <div className="part-group-head">
                            <button
                              type="button"
                              className="part-group-name"
                              onClick={() => choose([grp.key])}
                            >
                              <Crosshair />
                              <strong>{label(grp.key)}</strong>
                              <span className="part-group-count">{grp.count} 项</span>
                            </button>
                            {onExempt && grp.issues.some((i) => i.kind === 'overlap') && (
                              <button
                                type="button"
                                className="finding-exempt-btn"
                                disabled={busy}
                                onClick={() =>
                                  onExempt({ mode: 'flexible_part', action: 'add', key: grp.key })
                                }
                              >
                                标为柔性件
                              </button>
                            )}
                          </div>
                          <div className="part-group-items">
                            {grp.issues.map((it) => (
                              <button
                                key={grp.key + ':' + it.id}
                                type="button"
                                className="part-group-line"
                                onClick={() => choose(it.keys, it.pair)}
                              >
                                <span>{it.keys.filter((k) => k !== grp.key).map(label).join('、') || label(grp.key)}</span>
                                <small>{it.summaryText}</small>
                              </button>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <>
                      {visibleIssues.length === 0 && (
                        <p>当前筛选下无问题（可切换至「全部」查看轻微或未核实项）。</p>
                      )}
                      {visibleIssues.map(renderIssueCard)}
                    </>
                  )}
                </>
              )}
              {c.status === 'partial' && (
                <button className="run-check" onClick={run}>
                  重新检查
                </button>
              )}
              {expectedOverlaps.length > 0 && (
                <div className="exempt-tray" data-exempt-tray="">
                  <button
                    type="button"
                    className="exempt-tray-head"
                    aria-expanded={exemptOpen}
                    onClick={() => setExemptOpen((v) => !v)}
                  >
                    <ShieldCheck />
                    <span>已豁免 / 柔性接触 ({expectedOverlaps.length})</span>
                    {exemptOpen ? <ChevronDown /> : <ChevronRight />}
                  </button>
                  {exemptOpen && (
                    <div className="exempt-tray-list">
                      {expectedOverlaps.map((p) => {
                        const isUserFlex = p.source === 'user_flexible' && p.exempt_key
                        const isUserPair = p.source === 'user_exempt'
                        return (
                          <div key={`exp-${p.a}-${p.b}`} className="exempt-row">
                            <button
                              type="button"
                              className="exempt-row-main"
                              onClick={() => choose([p.a, p.b])}
                            >
                              <div>
                                {label(p.a)} ↔ {label(p.b)}
                              </div>
                              <small>{pairReading(p)}</small>
                            </button>
                            {onExempt && (isUserFlex || isUserPair) && (
                              <button
                                type="button"
                                className="exempt-undo"
                                title="撤销此豁免"
                                disabled={busy}
                                onClick={() =>
                                  isUserFlex
                                    ? onExempt({
                                        mode: 'flexible_part',
                                        action: 'remove',
                                        key: p.exempt_key!,
                                      })
                                    : onExempt({
                                        mode: 'pair',
                                        action: 'remove',
                                        a: p.a,
                                        b: p.b,
                                      })
                                }
                              >
                                <Undo2 />
                                撤销
                              </button>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
          <h4>尺寸与间隙</h4>
          {!!c?.targets?.length && <p>目标来自建模脚本，请核对是否符合设计要求。</p>}
          {c?.targets?.map((t, i) => {
            const keys = t.keys.filter((k) => model.parts.some((p) => p.key === k))
            const pair = c.pairs?.find((p) => keys.includes(p.a) && keys.includes(p.b))
            const kind = t.kind || (typeof t.axis === 'string' ? 'span' : 'min_gap')
            const targetText =
              kind === 'hardpoints_frozen'
                ? `安装硬点保持（偏移 ≤ ${t.tolerance ?? 0.05} mm）`
                : kind === 'frozen'
                ? '冻结保护（零变动）'
                : kind === 'bore'
                  ? `孔径 Ø${t.mm}${t.tolerance ? ' ± ' + t.tolerance : ''} mm`
                  : kind === 'axis_distance'
                    ? `轴心距 ${t.mm}${t.tolerance ? ' ± ' + t.tolerance : ''} mm`
                    : kind === 'span'
                      ? `${t.axis} 尺寸 ${t.mm}${t.tolerance ? ' ± ' + t.tolerance : ''} mm`
                      : `间隙 ≥ ${t.mm} mm`
            const actualText =
              t.actual == null
                ? '未核实'
                : kind === 'hardpoints_frozen'
                  ? t.actual === 'missing'
                    ? '硬点丢失 · 未满足'
                    : `最大偏移 ${number(Number(t.actual))} mm` + (t.met ? '' : ' · 未满足')
                : kind === 'frozen'
                  ? t.actual === 'unchanged'
                    ? '未变'
                    : (t.actual === 'moved' ? '已移位' : t.actual === 'missing' ? '已移除' : '形状已变') +
                      ' · 未满足'
                  : (kind === 'bore' ? '实测 Ø' : '实测 ') +
                    number(Number(t.actual)) +
                    ' mm' +
                    (t.angle_deg != null ? ` · 夹角 ${number(t.angle_deg)}°` : '') +
                    (t.met ? '' : ' · 未满足')
            return (
              <button
                className={'finding ' + (t.met === true ? 'pass' : t.met === false ? 'fail' : '')}
                key={i}
                disabled={keys.length === 0}
                onClick={() => choose(keys, pair)}
              >
                <div>{t.keys.map(label).join(' ↔ ')}</div>
                <div>{targetText}</div>
                <strong className={t.met === false ? 'attention' : ''}>{actualText}</strong>
              </button>
            )
          })}
          {!c?.targets?.length && <p>本版未记录尺寸或间隙目标。</p>}
          {!!c?.tight_clearances?.length && (
            <div data-tight-clearances="" style={{ display: 'grid', gap: 4 }}>
              <h4>间隙不足告警 ({c.tight_clearances.length})</h4>
              {c.tight_clearances.slice(0, 40).map((t) => (
                <button key={`tc-${t.a}-${t.b}`} className="finding fail" onClick={() => choose([t.a, t.b])}>
                  <div>
                    {label(t.a)} ↔ {label(t.b)}
                  </div>
                  <strong className="attention">
                    实测 {number(t.distance_mm)} mm · 要求 ≥ {number(t.required_mm)} mm · 差 {number(t.deficit_mm)} mm
                  </strong>
                </button>
              ))}
            </div>
          )}
          {!!c?.interface_drifts?.length && (
            <div data-interface-drifts="" style={{ display: 'grid', gap: 4 }}>
              <h4>安装接口偏移提醒 ({c.interface_drifts.length})</h4>
              {c.interface_drifts.slice(0, 40).map((d, i) => (
                <button key={`drift-${d.part}-${d.interface}-${i}`} className="finding overlap" onClick={() => choose([d.part])}>
                  <div>
                    {label(d.part)} · {d.interface}
                  </div>
                  <small>
                    {d.kind === 'connector_missing'
                      ? '修改后丢失了原安装接口'
                      : `偏移 ${number(d.shift_mm ?? 0)} mm · 轴向偏角 ${number(d.angle_deg ?? 0)}°`}
                  </small>
                </button>
              ))}
            </div>
          )}
          {!!c?.unread && <p>{c.unread} 项要求未能识别</p>}
          {model.package_info &&
            (model.package_info.missing_references.length > 0 || model.package_info.step_files.length > 1) && (
              <>
                <h4>装配包导入对账</h4>
                <div
                  className={'finding ' + (model.package_info.missing_references.length ? 'fail' : 'pass')}
                  data-package-audit=""
                >
                  <div>
                    入口：{model.package_info.entry_file} · 共 {model.package_info.step_files.length} 个 STEP 文件
                  </div>
                  {model.package_info.missing_references.length > 0 && (
                    <small className="attention">
                      缺失外部引用 ({model.package_info.missing_references.length})：
                      {model.package_info.missing_references.join('、')}
                    </small>
                  )}
                </div>
              </>
            )}
          {model.revision_audit && (
            <>
              <h4>换版对账与关系继承</h4>
              <div
                className={'finding ' + (model.revision_audit.broken_joints.length ? 'overlap' : 'pass')}
                data-revision-audit=""
              >
                <div>
                  换版来源：{model.revision_audit.source_name} · 未变 {model.revision_audit.unchanged.length} / 修改{' '}
                  {model.revision_audit.modified.length} / 新增 {model.revision_audit.added.length} / 移除{' '}
                  {model.revision_audit.removed.length}
                </div>
                <div>
                  已自动继承 {model.revision_audit.inherited_joints} 条装配关系
                  {model.revision_audit.broken_joints.length > 0
                    ? ` · ${model.revision_audit.broken_joints.length} 条关系失效需重绑`
                    : ''}
                </div>
                {model.revision_audit.broken_joints.map((bj, idx) => (
                  <small key={idx} className="attention">
                    失效关系：{bj.label}（{bj.reason}）
                  </small>
                ))}
              </div>
            </>
          )}
          <h4>几何与装配</h4>
          <div>
            {model.parts.length} 件{valid != null && ' · 有效 ' + valid + ' 件'}
          </div>
          {c?.invalid?.map((key) => (
            <button className="finding" key={key} onClick={() => choose([key])}>
              {label(key)} · 未核实
            </button>
          ))}
          {e && (
            <div>
              STEP 回读 {e.read} / {e.expected} 个实体{!e.valid && ' · 异常'}
            </div>
          )}
          {a ? (
            <>
              <div>
                固定基准 {a.grounded.length} · 运动副 {a.joints.length}
              </div>
              <div>
                配合 {a.constraints.length} · 零位核对{' '}
                {a.constraints.filter((l) => l.status === 'verified').length}
              </div>
              {a.issues.map((s, i) => (
                <p className="attention" key={i}>
                  {s}
                </p>
              ))}
              {a.unlinked.map((k) => (
                <button className="finding" key={k} onClick={() => choose([k])}>
                  {label(k)} · 未关联
                </button>
              ))}
            </>
          ) : (
            model.parts.length > 1 && <p>未定义装配关系</p>
          )}
          <h4>运动仿真与拆装 (DMU)</h4>
          {dmu?.status === 'running' || dmuRunning ? (
            <div data-dmu-running="" style={{ display: 'grid', gap: 6 }}>
              <p role="status" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <LoaderCircle className="spin" style={{ width: 13, height: 13, flexShrink: 0 }} />
                <span>{dmu?.progress?.detail || '正在运行运动仿真计算…'}</span>
              </p>
              {onCancelDmu && (
                <button type="button" className="run-check" data-dmu-cancel="" onClick={onCancelDmu}>
                  停止仿真计算
                </button>
              )}
            </div>
          ) : !dmu || dmu.status === 'not_run' || dmu.status === 'cancelled' ? (
            <div data-dmu-not-run="">
              <p>未执行运动仿真（可按需手动触发碰撞、拆装与受力检查）。</p>
              {onRunDmu && (
                <button
                  className="run-check"
                  disabled={dmuRunning}
                  onClick={() =>
                    onRunDmu({
                      sweep: !!a?.joints.length,
                      find_stop: !!a?.joints.length,
                      envelope: !!a?.joints.length,
                      disassembly: true,
                      dynamics: a?.joints.length ? { rpm: 30 } : null,
                    })
                  }
                >
                  <Activity />
                  开始运动仿真
                </button>
              )}
            </div>
          ) : (
            <div data-dmu-report-section="" style={{ display: 'grid', gap: 6 }}>
              {dmu.sweeps?.map((sw) => (
                <div key={sw.joint} className={'finding ' + (sw.has_collision ? 'overlap' : 'pass')}>
                  <div>
                    <strong>{sw.label}</strong> · 采样 {sw.samples_count} 帧
                  </div>
                  {sw.error ? (
                    <small className="attention">{sw.error}</small>
                  ) : (
                    <>
                      <div>
                        {sw.has_collision
                          ? '全行程检出碰撞干涉'
                          : sw.min_clearance_mm != null
                            ? `最小动态间隙 ${number(sw.min_clearance_mm)} mm (@${sw.min_clearance_at}${sw.unit === 'deg' ? '°' : ' mm'})`
                            : '全行程无碰撞'}
                      </div>
                      {!!sw.tight_clearances?.length && (
                        <small className="attention" data-sweep-tight="">
                          间隙不足 {sw.tight_clearances.length} 处，最小 {number(sw.tight_clearances[0].distance_mm)} mm（要求 ≥{' '}
                          {number(sw.tight_clearances[0].required_mm)} mm，{label(sw.tight_clearances[0].a)}↔
                          {label(sw.tight_clearances[0].b)}）
                        </small>
                      )}
                      {sw.hard_stops.map((hs, idx) => (
                        <button
                          key={idx}
                          type="button"
                          className="run-check"
                          onClick={() => onJumpPose?.(sw.joint, hs.value)}
                        >
                          物理撞停 @ {hs.value}
                          {hs.unit === 'deg' ? '°' : ' mm'}
                          {hs.pair ? ` (${label(hs.pair[0])}↔${label(hs.pair[1])})` : ''}
                        </button>
                      ))}
                    </>
                  )}
                </div>
              ))}
              {dmu.coupled_sweep && (
                <div
                  data-dmu-coupled=""
                  className={'finding ' + (dmu.coupled_sweep.error || dmu.coupled_sweep.has_collision ? 'overlap' : 'pass')}
                >
                  <div>
                    <strong>多动作组合检查</strong> · {(dmu.coupled_sweep.labels || []).join(' × ')}
                    {dmu.coupled_sweep.samples_count ? ` · ${dmu.coupled_sweep.samples_count} 个组合姿态` : ''}
                  </div>
                  {dmu.coupled_sweep.error ? (
                    <small className="attention">{dmu.coupled_sweep.error}</small>
                  ) : (
                    <>
                      <div>
                        {dmu.coupled_sweep.has_collision
                          ? `检出 ${dmu.coupled_sweep.collisions?.length ?? 0} 个碰撞姿态`
                          : dmu.coupled_sweep.min_clearance_mm != null
                            ? `组合工况无碰撞 · 最小间隙 ${number(dmu.coupled_sweep.min_clearance_mm)} mm`
                            : '组合工况无碰撞'}
                        {dmu.coupled_sweep.worst_pose ? `（@ ${dmu.coupled_sweep.worst_pose.join(' / ')}）` : ''}
                      </div>
                      {dmu.coupled_sweep.collisions?.slice(0, 4).map((col, idx) => (
                        <small key={idx} className="attention">
                          @ {col.values.join(' / ')}：
                          {col.overlaps.map((o) => `${label(o.a)}↔${label(o.b)}`).join('、')}
                        </small>
                      ))}
                      {!!dmu.coupled_sweep.unsolved_count && (
                        <small>{dmu.coupled_sweep.unsolved_count} 个组合姿态无法装配闭合（已跳过）</small>
                      )}
                    </>
                  )}
                </div>
              )}
              {dmu.disassembly && (
                <div className={'finding ' + (dmu.disassembly.all_extractable ? 'pass' : 'fail')}>
                  <div>
                    <strong>拆装检查</strong>：
                    {dmu.disassembly.all_extractable
                      ? '全部零件具备无碰撞抽离通道'
                      : `${dmu.disassembly.trapped_parts.length} 件被锁死（${dmu.disassembly.trapped_parts.map(label).join('、')}）`}
                  </div>
                  {!!dmu.disassembly.disassembly_sequence?.length && (
                    <div data-dmu-dfa-sequence="" style={{ fontSize: 11, opacity: 0.9 }}>
                      拆解顺序：
                      {dmu.disassembly.disassembly_sequence
                        .map((w) => `①②③④⑤⑥⑦⑧⑨⑩`[w.step - 1] ? `${`①②③④⑤⑥⑦⑧⑨⑩`[w.step - 1]} ${w.keys.map(label).join('+')}` : `S${w.step} ${w.keys.map(label).join('+')}`)
                        .join(' → ')}
                    </div>
                  )}
                  {onToggleDfaOverlay && (
                    <button type="button" className="run-check" onClick={onToggleDfaOverlay}>
                      {dfaOverlayVisible ? '隐藏拆装箭头' : '三维显示拆装通道'}
                    </button>
                  )}
                </div>
              )}
              {dmu.dynamics?.map((dyn) => (
                <div key={dyn.joint} className="finding">
                  <div>
                    <strong>驱动力矩分析 · {dyn.label}</strong>
                  </div>
                  {dyn.error ? (
                    <small className="attention">{dyn.error}</small>
                  ) : (
                    <>
                      <div>
                        {dyn.kind === 'revolute'
                          ? `峰值驱动扭矩 ${number(dyn.peak_torque_nmm)} N·mm (@${dyn.peak_torque_at}°)`
                          : `峰值驱动力 ${number(dyn.peak_force_n)} N (@${dyn.peak_force_at} mm)`}
                      </div>
                      <div>
                        最大轴承支反力 {number(dyn.peak_bearing_force_n)} N
                      </div>
                      <small>{dyn.assumptions.friction}；{dyn.assumptions.density_note}</small>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </>
  )
}

/** Inspect the assembly at its original pose. A finding refers to actual leaf instances. */
import { Activity, ChevronDown, ChevronRight, ScanSearch, Crosshair, LoaderCircle } from 'lucide-react'
import type { Model } from '../design/session'
import type { DmuRunOptions } from '../assembly/dmuTypes'
import { number, volume, pairReading, summary, type Pair } from './results'
import './checks.css'

export function ChecksPanel({
  model,
  open,
  toggle,
  run,
  choose,
  label,
  active,
  dmuRunning = false,
  onRunDmu,
  onCancelDmu,
  onJumpPose,
  onToggleDfaOverlay,
  dfaOverlayVisible = false,
}: {
  model: Model
  open: boolean
  toggle: () => void
  run: () => void
  choose: (keys: string[], pair?: Pair) => void
  label: (key: string) => string
  active?: Pair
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
  const pairs = c?.pairs?.filter((p) => p.state === 'overlap' || p.state === 'unknown') ?? []
  const floatingParts = c?.floating_parts ?? []
  const unclosedMates = c?.mate_closure?.filter((m) => !m.closed) ?? []
  const review = c?.recheck
  const warn =
    pairs.length > 0 ||
    floatingParts.length > 0 ||
    unclosedMates.length > 0 ||
    !!a?.issues.length ||
    !!c?.targets?.some((t) => t.met === false) ||
    c?.status === 'error' ||
    c?.status === 'partial'
  const valid = c?.invalid && model.parts.length - c.invalid.length
  const count = c?.total ?? 0
  return (
    <>
      <button className="check-toggle" onClick={toggle} aria-expanded={open}>
        <ScanSearch />
        工程检查<span className={warn ? 'attention' : ''}>{summary(c)}</span>
        {open ? <ChevronDown /> : <ChevronRight />}
      </button>
      {open && (
        <section className="check-list" aria-label="装配检查记录">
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
          <h4>静态干涉</h4>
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
              {pairs.length > 0 && <p>选择一行定位并引用到对话。过盈配合需结合设计判断。</p>}
              {pairs.map((p) => (
                <button
                  key={p.a + '/' + p.b}
                  className={'finding ' + (p.state === 'overlap' ? 'overlap' : '')}
                  aria-pressed={active?.a === p.a && active?.b === p.b}
                  onClick={() => choose([p.a, p.b], p)}
                >
                  <span>
                    <Crosshair />
                    {pairReading(p)}
                  </span>
                  <div>
                    {label(p.a)} ↔ {label(p.b)}
                  </div>
                  {p.error && <small>{p.error}</small>}
                  {p.state === 'overlap' && !p.mesh && <small>区域网格不可用</small>}
                </button>
              ))}
              {c.status === 'partial' && (
                <button className="run-check" onClick={run}>
                  重新检查
                </button>
              )}
              {!!c.expected_overlaps?.length && (
                <small>已豁免 {c.expected_overlaps.length} 对柔性件/允许过盈接触</small>
              )}
            </>
          )}
          {(floatingParts.length > 0 || unclosedMates.length > 0) && (
            <>
              <h4>连通与配合闭合</h4>
              {floatingParts.map((f) => (
                <button
                  key={'float-' + f.key}
                  className="finding fail"
                  onClick={() => choose([f.key])}
                >
                  <span>
                    <Crosshair />
                    {label(f.key)} · {f.reason === 'isolated' ? '悬空孤立件' : '未连接至固定基准'}
                  </span>
                  {f.nearest_part && f.nearest_distance_mm != null && (
                    <small>
                      最近邻 {label(f.nearest_part)} ({number(f.nearest_distance_mm)} mm)
                    </small>
                  )}
                </button>
              ))}
              {unclosedMates.map((m, idx) => (
                <button
                  key={`mate-${m.a}-${m.b}-${idx}`}
                  className="finding fail"
                  onClick={() => choose([m.a, m.b])}
                >
                  <span>
                    <Crosshair />
                    {m.label || `${label(m.a)} ↔ ${label(m.b)}`} · 未闭合
                  </span>
                  <small>{m.issue || `实测间隙 ${number(m.brep_gap_mm ?? 0)} mm`}</small>
                </button>
              ))}
            </>
          )}
          <h4>尺寸与间隙</h4>
          {!!c?.targets?.length && <p>目标来自建模脚本，请核对是否符合设计要求。</p>}
          {c?.targets?.map((t, i) => {
            const keys = t.keys.filter((k) => model.parts.some((p) => p.key === k))
            const pair = c.pairs?.find((p) => keys.includes(p.a) && keys.includes(p.b))
            const kind = t.kind || (typeof t.axis === 'string' ? 'span' : 'min_gap')
            const targetText =
              kind === 'frozen'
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
          {!!c?.unread && <p>{c.unread} 项要求未能识别</p>}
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
          <h4>动态与行程 (DMU)</h4>
          {dmu?.status === 'running' || dmuRunning ? (
            <div data-dmu-running="" style={{ display: 'grid', gap: 6 }}>
              <p role="status" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <LoaderCircle className="spin" style={{ width: 13, height: 13, flexShrink: 0 }} />
                <span>{dmu?.progress?.detail || '正在运行受控 DMU 求解…'}</span>
              </p>
              {onCancelDmu && (
                <button type="button" className="run-check" data-dmu-cancel="" onClick={onCancelDmu}>
                  停止 DMU 计算
                </button>
              )}
            </div>
          ) : !dmu || dmu.status === 'not_run' || dmu.status === 'cancelled' ? (
            <div data-dmu-not-run="">
              <p>未执行动态核验（按需由工程师主动触发）。</p>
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
                  运行自动 DMU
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
              {dmu.disassembly && (
                <div className={'finding ' + (dmu.disassembly.all_extractable ? 'pass' : 'fail')}>
                  <div>
                    <strong>可拆装性 (DFA)</strong>：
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
                    <strong>Exudyn 动力学 · {dyn.label}</strong>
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

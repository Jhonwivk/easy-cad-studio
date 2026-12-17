/** Inspect the assembly at its original pose. A finding refers to actual leaf instances. */
import { ChevronDown, ChevronRight, ScanSearch, Crosshair } from 'lucide-react'
import type { Model } from '../design/session'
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
}: {
  model: Model
  open: boolean
  toggle: () => void
  run: () => void
  choose: (keys: string[], pair?: Pair) => void
  label: (key: string) => string
  active?: Pair
}) {
  const c = model.checks,
    a = model.assembly,
    e = model.exchange
  const pairs = c?.pairs?.filter((p) => p.state === 'overlap' || p.state === 'unknown') ?? []
  const review = c?.recheck
  const warn =
    pairs.length > 0 ||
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
              <p>运动副仅核对定义和引用，未验证完整行程。</p>
            </>
          ) : (
            model.parts.length > 1 && <p>未定义装配关系</p>
          )}
        </section>
      )}
    </>
  )
}

/** Review the actual two revisions. These dimension summaries do not imply full shape equality. */
import { useState } from 'react'
import { CheckCheck, ChevronDown, ChevronRight, Pin } from 'lucide-react'
import { fmt, type Part } from '../shared/types'
import { indexTree } from '../assembly/tree'
import type { Model } from './session'

export function ProjectBrief({
  value,
  disabled,
  save,
  editing,
  setEditing,
}: {
  value: string
  disabled: boolean
  save: (next: string) => Promise<boolean>
  editing: boolean
  setEditing: (v: boolean) => void
}) {
  const [draft, change] = useState(value)
  return (
    <section className="brief">
      <button
        className="brief-title"
        disabled={disabled && !editing}
        title={value || '设置本项目后续设计需保留的条件'}
        onClick={() => {
          if (!editing) change(value)
          setEditing(!editing)
        }}
      >
        <Pin />
        设计要求<span>{value || '添加'}</span>
        {editing ? <ChevronDown /> : <ChevronRight />}
      </button>
      {editing && (
        <div className="brief-body">
          <textarea
            autoFocus
            aria-label="本项目设计要求"
            rows={4}
            maxLength={6000}
            value={draft}
            onChange={(e) => change(e.target.value)}
            placeholder="例如，保持安装孔中心距和底部基准面不变。"
          />
          <div>
            <small>本项目每次发送都会附带</small>
            <i />
            <button disabled={disabled} onClick={() => setEditing(false)}>
              取消
            </button>
            <button
              disabled={disabled || draft.trim() === value}
              className="primary"
              onClick={async () => {
                if (await save(draft)) setEditing(false)
              }}
            >
              {!draft.trim() && value ? '清除' : '保存'}
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

const bounds = (part: Part) => part.hi.map((x, i) => x - part.lo[i])
const dimensions = (p: Part) => bounds(p).map(fmt).join(' × ') + ' mm'
const diff = (a: number, b: number) => Math.abs(a - b) > 1e-5
const close = (a: number, b: number, atol: number, rtol: number) =>
  Math.abs(a - b) <= Math.max(atol, rtol * Math.max(Math.abs(a), Math.abs(b)))
export function changeState(a: Part, b: Part): 'unchanged' | 'moved' | 'changed' {
  const fa = a.fingerprint
  const fb = b.fingerprint
  if (!fa || !fb) return 'changed'
  if (fa.solids !== fb.solids) return 'changed'
  if (!close(fa.volume, fb.volume, 1e-4, 1e-5) || !close(fa.area, fb.area, 1e-4, 1e-5)) return 'changed'
  for (let i = 0; i < 3; i++) {
    if (!close(fa.inertia[i], fb.inertia[i], 1e-3, 1e-4)) return 'changed'
  }
  for (let i = 0; i < 3; i++) {
    if (
      Math.abs(fa.center[i] - fb.center[i]) > 1e-4 ||
      Math.abs(fa.bounds[0][i] - fb.bounds[0][i]) > 1e-4 ||
      Math.abs(fa.bounds[1][i] - fb.bounds[1][i]) > 1e-4
    ) {
      return 'moved'
    }
  }
  return 'unchanged'
}
function changes(a: Part, b: Part) {
  const result: string[] = []
  const state = a.fingerprint && b.fingerprint ? changeState(a, b) : null
  const lengths = bounds(b)
  const axes = ['X', 'Y', 'Z']
  bounds(a).forEach((x, i) => {
    if (diff(x, lengths[i])) result.push(axes[i] + ' 尺寸 ' + fmt(x) + ' → ' + fmt(lengths[i]) + ' mm')
    else if (diff(a.lo[i], b.lo[i]))
      result.push(axes[i] + ' 起点 ' + fmt(a.lo[i]) + ' → ' + fmt(b.lo[i]) + ' mm')
  })
  if (a.diameters && b.diameters) {
    const removed = a.diameters.filter((x) => !b.diameters!.includes(x))
    const added = b.diameters.filter((x) => !a.diameters!.includes(x))
    if (removed.length || added.length) {
      const show = (values: number[]) => values.map((x) => 'Ø' + fmt(x)).join('、') || '无'
      result.push('圆柱面直径 ' + show(removed) + ' → ' + show(added) + ' mm')
    }
  }
  if (diff(a.volume, b.volume))
    result.push('体积变化 ' + (b.volume > a.volume ? '+' : '') + fmt(b.volume - a.volume) + ' mm³')
  if (a.solids !== b.solids) result.push('实体 ' + a.solids + ' → ' + b.solids)
  if (!result.length && state === 'moved') result.push('仅刚体移位或翻转（质心偏移）')
  if (!result.length && state === 'changed') result.push('内部几何形状已改变')
  return result
}
export function Review({
  model,
  before,
  reviewing,
  switchView,
  choose,
}: {
  model: Model
  before?: Model | null
  reviewing: boolean
  switchView: () => void
  choose: (key: string) => void
}) {
  const [open, setOpen] = useState(false)
  const names = indexTree(model)
  const original = before ? indexTree(before) : undefined
  const label = (key: string) => (names.byKey.has(key) ? names : original)?.partLabel(key) ?? key
  const old = new Map(before?.parts.map((p) => [p.key, p]))
  const rows = model.parts.map((p) => {
    const prev = old.get(p.key)
    old.delete(p.key)
    return {
      p,
      available: !reviewing || !!prev,
      details: prev ? changes(prev, p) : [(before ? '新增 · ' : '') + dimensions(p)],
    }
  })
  for (const p of old.values()) rows.push({ p, details: ['移除 · ' + dimensions(p)], available: reviewing })
  rows.sort((a, b) => Number(!!b.details.length) - Number(!!a.details.length))
  const check = model.exchange
  return (
    <div className="review">
      <div className="review-title">
        <button onClick={() => setOpen(!open)} aria-expanded={open}>
          {check?.valid && check.read === check.expected && <CheckCheck />}
          {check ? 'STEP 回读 ' + check.read + ' 个实体' : model.parts.length + ' 件'}
          {open ? <ChevronDown /> : <ChevronRight />}
        </button>
        <i />
        {before && (
          <button className="compare" onClick={switchView}>
            {reviewing ? '返回候选' : '查看上一稿'}
          </button>
        )}
      </div>
      {open && (
        <div className="review-body">
          <small>
            {before
              ? '上一稿 → 候选 · 仅比较尺寸、位置、圆柱面直径集合、体积与实体数。'
              : '外形尺寸 XYZ · 按装配坐标测量'}
          </small>
          {rows.map(({ p, details, available }) => (
            <button key={p.key} disabled={!available} title={label(p.key)} onClick={() => choose(p.key)}>
              <strong>{label(p.key)}</strong>
              {details.length ? (
                details.map((d, i) => <span key={i}>{d}</span>)
              ) : (
                <span>{before && p.fingerprint ? '几何未变' : '所列读数无变化'}</span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export async function readReference(file: File) {
  const bitmap = await createImageBitmap(file)
  try {
    const k = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(k * bitmap.width))
    canvas.height = Math.max(1, Math.round(k * bitmap.height))
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = '#fff'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/jpeg', 0.88)
  } finally {
    bitmap.close()
  }
}

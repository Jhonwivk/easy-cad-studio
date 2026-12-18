import { useEffect, useState } from 'react'
import { Palette, RotateCcw, X } from 'lucide-react'
import { json, type Part } from '../shared/types'
import { MATERIAL_PRESET_LIST, resolveMaterialPreset, type MaterialPreset } from './materials'

const METAL_PRESETS = MATERIAL_PRESET_LIST.filter((p) => p.category === 'metal')
const NON_METAL_PRESETS = MATERIAL_PRESET_LIST.filter((p) => p.category !== 'metal')

const COLOR_SWATCHES = [
  '#cbd5e1',
  '#8c96a3',
  '#d4a84f',
  '#c87551',
  '#3b82f6',
  '#10b981',
  '#ef4444',
  '#f59e0b',
  '#bae6fd',
  '#333942',
]

const HEX_RE = /^#[0-9a-fA-F]{6}$/

export type AppearancePanelProps = {
  part: Part
  project: string
  version: string
  disabled?: boolean
  onApplied?: (part: Part) => void
  onClose?: () => void
  onError?: (message: string) => void
}

export function AppearancePanel({
  part,
  project,
  version,
  disabled = false,
  onApplied,
  onClose,
  onError,
}: AppearancePanelProps) {
  const currentPreset = resolveMaterialPreset(part.material)
  const [saving, setSaving] = useState(false)
  const [hexInput, setHexInput] = useState(part.color || currentPreset.color)

  useEffect(() => {
    setHexInput(part.color || currentPreset.color)
  }, [part.key, part.color, currentPreset.color])

  async function applyAppearance(material: string, color: string) {
    if (disabled || saving || !project || !version) return
    if (!HEX_RE.test(color)) {
      onError?.('颜色格式应为 #rrggbb')
      return
    }
    setSaving(true)
    onError?.('')
    try {
      const res = await json<{ ok: boolean; part: Part }>('/api/geometry/appearance', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-EasyCAD': '1' },
        body: JSON.stringify({
          project,
          version,
          key: part.key,
          material,
          color,
        }),
      })
      if (res.part) onApplied?.(res.part)
    } catch (e) {
      onError?.((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  function renderGroup(title: string, items: MaterialPreset[]) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        <div
          style={{
            fontSize: 11,
            fontWeight: 600,
            color: 'var(--muted)',
            letterSpacing: '0.02em',
          }}
        >
          {title}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 5 }}>
          {items.map((preset) => {
            const selected = currentPreset.id === preset.id
            return (
              <button
                key={preset.id}
                type="button"
                data-material-option={preset.id}
                aria-pressed={selected}
                disabled={disabled || saving}
                onClick={() => {
                  setHexInput(preset.color)
                  void applyAppearance(preset.id, preset.color)
                }}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'flex-start',
                  gap: 6,
                  padding: '5px 7px',
                  borderRadius: 'var(--r-sm)',
                  border: `1px solid ${selected ? 'var(--accent)' : 'var(--rule)'}`,
                  background: selected ? 'var(--active)' : 'var(--slot)',
                  color: selected ? 'var(--accent)' : 'var(--ink)',
                  fontSize: 11.5,
                  fontWeight: selected ? 600 : 500,
                  textAlign: 'left',
                  minWidth: 0,
                }}
              >
                <span
                  aria-hidden="true"
                  style={{
                    width: 11,
                    height: 11,
                    borderRadius: 3,
                    flexShrink: 0,
                    background: preset.color,
                    opacity: preset.opacity,
                    border: '1px solid rgba(148, 163, 184, 0.45)',
                  }}
                />
                <span
                  style={{
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {preset.name}
                </span>
              </button>
            )
          })}
        </div>
      </div>
    )
  }

  const normalizedColor = HEX_RE.test(hexInput) ? hexInput : part.color || currentPreset.color
  const colorChanged = normalizedColor.toLowerCase() !== currentPreset.color.toLowerCase()

  return (
    <section
      className="appearance-panel chrome-bar"
      aria-label="零件材质与外观"
      data-appearance-part={part.key}
      style={{
        width: 296,
        maxWidth: 'calc(100vw - 24px)',
        borderRadius: 'var(--r-lg)',
        background: 'var(--panel-solid)',
        border: '1px solid var(--rule-strong)',
        boxShadow: 'var(--float)',
        padding: 12,
        display: 'flex',
        flexDirection: 'column',
        gap: 10,
        color: 'var(--ink)',
        fontSize: 12,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        <Palette style={{ width: 14, height: 14, color: 'var(--accent)', flexShrink: 0 }} />
        <strong
          title={part.label}
          style={{
            fontSize: 12.5,
            fontWeight: 600,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            flex: 1,
          }}
        >
          外观 · {part.label}
        </strong>
        <span
          className="mono"
          style={{
            fontSize: 10.5,
            color: 'var(--muted)',
            padding: '1px 5px',
            borderRadius: 'var(--r-sm)',
            background: 'var(--slot)',
            border: '1px solid var(--rule)',
          }}
        >
          {currentPreset.name}
        </span>
        {onClose && (
          <button
            type="button"
            title="关闭外观面板"
            aria-label="关闭外观面板"
            onClick={onClose}
            style={{ width: 22, height: 22, borderRadius: 'var(--r-sm)', color: 'var(--muted)' }}
          >
            <X style={{ width: 13, height: 13 }} />
          </button>
        )}
      </div>

      <div
        className="mono"
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 8,
          padding: '5px 8px',
          borderRadius: 'var(--r-sm)',
          background: 'var(--slot)',
          border: '1px solid var(--rule)',
          fontSize: 10.5,
          color: 'var(--muted)',
        }}
      >
        <span>金属度 {Math.round(currentPreset.metalness * 100)}%</span>
        <span>粗糙度 {currentPreset.roughness.toFixed(2)}</span>
        <span>{currentPreset.opacity < 1 ? `透光 ${Math.round((1 - currentPreset.opacity) * 100)}%` : `${currentPreset.density} g/cm³`}</span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 9, maxHeight: 270, overflowY: 'auto' }}>
        {renderGroup('金属材质', METAL_PRESETS)}
        {renderGroup('非金属 / 工程塑料与特种材料', NON_METAL_PRESETS)}
      </div>

      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          gap: 7,
          paddingTop: 8,
          borderTop: '1px solid var(--rule)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
          <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--muted)' }}>表面颜色</span>
          <button
            type="button"
            disabled={disabled || saving || !colorChanged}
            onClick={() => {
              setHexInput(currentPreset.color)
              void applyAppearance(currentPreset.id, currentPreset.color)
            }}
            style={{
              gap: 4,
              padding: '2px 7px',
              borderRadius: 'var(--r-sm)',
              border: '1px solid var(--rule)',
              background: 'var(--slot)',
              fontSize: 11,
              color: 'var(--muted)',
            }}
          >
            <RotateCcw style={{ width: 11, height: 11 }} />
            还原预设颜色
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <input
            type="color"
            aria-label="选择颜色"
            disabled={disabled || saving}
            value={normalizedColor}
            onChange={(e) => {
              const next = e.target.value
              setHexInput(next)
              void applyAppearance(currentPreset.id, next)
            }}
            style={{
              width: 30,
              height: 26,
              padding: 1,
              borderRadius: 'var(--r-sm)',
              border: '1px solid var(--rule-strong)',
              background: 'var(--base)',
              cursor: 'pointer',
            }}
          />
          <input
            type="text"
            aria-label="十六进制颜色"
            disabled={disabled || saving}
            value={hexInput}
            maxLength={7}
            onChange={(e) => setHexInput(e.target.value)}
            onBlur={() => {
              if (HEX_RE.test(hexInput) && hexInput.toLowerCase() !== (part.color || '').toLowerCase()) {
                void applyAppearance(currentPreset.id, hexInput)
              }
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && HEX_RE.test(hexInput)) {
                void applyAppearance(currentPreset.id, hexInput)
              }
            }}
            className="mono"
            style={{
              flex: 1,
              height: 26,
              padding: '0 8px',
              borderRadius: 'var(--r-sm)',
              border: '1px solid var(--rule-strong)',
              background: 'var(--base)',
              fontSize: 11.5,
              color: 'var(--ink)',
            }}
          />
          <button
            type="button"
            className="primary"
            disabled={disabled || saving || !HEX_RE.test(hexInput)}
            onClick={() => void applyAppearance(currentPreset.id, hexInput)}
            style={{ minHeight: 26, padding: '0 9px', fontSize: 11.5 }}
          >
            应用
          </button>
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
          {COLOR_SWATCHES.map((swatch) => {
            const activeSwatch = normalizedColor.toLowerCase() === swatch.toLowerCase()
            return (
              <button
                key={swatch}
                type="button"
                aria-label={`色板 ${swatch}`}
                title={swatch}
                disabled={disabled || saving}
                onClick={() => {
                  setHexInput(swatch)
                  void applyAppearance(currentPreset.id, swatch)
                }}
                style={{
                  width: 18,
                  height: 18,
                  borderRadius: 4,
                  background: swatch,
                  border: activeSwatch ? '2px solid var(--accent)' : '1px solid rgba(148, 163, 184, 0.45)',
                  boxShadow: activeSwatch ? '0 0 0 1px var(--panel-solid)' : 'none',
                }}
              />
            )
          })}
        </div>
      </div>
    </section>
  )
}

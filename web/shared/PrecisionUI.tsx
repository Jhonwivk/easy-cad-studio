/** Commercial-grade precision CAD controls built on Radix UI and cmdk. */
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Dialog, Slider } from 'radix-ui'
import { Command } from 'cmdk'
import {
  Activity,
  Box,
  Compass,
  FolderOpen,
  Gauge,
  Grid3X3,
  Layers,
  Maximize,
  Moon,
  PackageOpen,
  Ruler,
  ScanSearch,
  Scissors,
  Search,
  Sparkles,
  Sun,
} from 'lucide-react'
import type { Orientation, Part } from './types'
import { orientationNames } from './types'

export function VernierSlider({
  ariaLabel,
  value,
  min,
  max,
  step = 0.1,
  unit = '',
  disabled = false,
  resetValue,
  onChange,
  showInput = true,
}: {
  ariaLabel: string
  value: number
  min: number
  max: number
  step?: number
  unit?: string
  disabled?: boolean
  resetValue?: number
  onChange: (next: number) => void
  showInput?: boolean
}) {
  const safeMin = Number.isFinite(min) ? min : 0
  const safeMax = Number.isFinite(max) && max > safeMin ? max : safeMin + 1
  const clamped = Math.max(safeMin, Math.min(safeMax, Number.isFinite(value) ? value : safeMin))
  const [draft, setDraft] = useState(String(+clamped.toFixed(3)))
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    if (!editing) setDraft(String(+clamped.toFixed(3)))
  }, [clamped, editing])

  const commit = () => {
    setEditing(false)
    const n = Number(draft)
    if (Number.isFinite(n)) onChange(Math.max(safeMin, Math.min(safeMax, n)))
    else setDraft(String(+clamped.toFixed(3)))
  }

  return (
    <div className="vernier">
      <div className="vernier-row">
        <Slider.Root
          className="vernier-root"
          aria-label={ariaLabel}
          disabled={disabled}
          min={safeMin}
          max={safeMax}
          step={step}
          value={[clamped]}
          onValueChange={([v]) => {
            if (Number.isFinite(v)) onChange(v)
          }}
          onDoubleClick={() => {
            if (!disabled && resetValue != null) onChange(resetValue)
          }}
        >
          <Slider.Track className="vernier-track">
            <Slider.Range className="vernier-range" />
          </Slider.Track>
          <Slider.Thumb className="vernier-thumb" />
        </Slider.Root>
        {showInput && (
          <>
            <input
              aria-label={ariaLabel + ' 数值'}
              className="vernier-val"
              type="text"
              inputMode="decimal"
              disabled={disabled}
              value={draft}
              onFocus={(e) => {
                setEditing(true)
                e.currentTarget.select()
              }}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={commit}
              onKeyDown={(e) => {
                if (e.key === 'Enter') e.currentTarget.blur()
                if (e.key === 'Escape') {
                  setEditing(false)
                  setDraft(String(+clamped.toFixed(3)))
                  e.currentTarget.blur()
                }
              }}
            />
            {unit && <span className="vernier-unit">{unit}</span>}
          </>
        )}
      </div>
    </div>
  )
}

export function useDockWidth(storageKey: string, initial: number, min: number, max: number) {
  const [width, setWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(storageKey))
      if (Number.isFinite(saved) && saved >= min && saved <= max) return saved
    } catch {
      /* ignore storage errors */
    }
    return initial
  })

  const update = useCallback(
    (next: number) => {
      const clamped = Math.round(Math.max(min, Math.min(max, next)))
      setWidth(clamped)
      try {
        localStorage.setItem(storageKey, String(clamped))
      } catch {
        /* ignore */
      }
    },
    [storageKey, min, max],
  )

  return [width, update, () => update(initial)] as const
}

export function DockResizer({
  side,
  width,
  onResize,
  onReset,
}: {
  side: 'left' | 'right'
  width: number
  onResize: (next: number) => void
  onReset: () => void
}) {
  const [dragging, setDragging] = useState(false)

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="拖拽调整面板宽度，双击恢复默认"
      className={'dock-resize ' + side + (dragging ? ' dragging' : '')}
      onDoubleClick={onReset}
      onPointerDown={(e) => {
        e.preventDefault()
        const startX = e.clientX
        const startW = width
        setDragging(true)
        const move = (ev: PointerEvent) => {
          const delta = side === 'right' ? ev.clientX - startX : startX - ev.clientX
          onResize(startW + delta)
        }
        const up = () => {
          setDragging(false)
          window.removeEventListener('pointermove', move)
          window.removeEventListener('pointerup', up)
        }
        window.addEventListener('pointermove', move)
        window.addEventListener('pointerup', up)
      }}
    />
  )
}

export type PaletteAction = {
  id: string
  label: string
  group: string
  shortcut?: string
  icon?: ReactNode
  onSelect: () => void
}

export function CommandPalette({
  open,
  onOpenChange,
  parts,
  focusPart,
  goView,
  onMeasure,
  onSection,
  onCheck,
  onToggleTheme,
  theme,
  onToggleGrid,
  onToggleGhost,
  onToggleCopilot,
  onOpenStep,
  onDmuInfer,
  onDmuSweep,
  onDmuDisassembly,
  onDmuDynamics,
  onToggleDmuWorkspace,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  parts: Part[]
  focusPart: (key: string) => void
  goView: (v: Orientation | 'fit') => void
  onMeasure: () => void
  onSection: () => void
  onCheck: () => void
  onToggleTheme: () => void
  theme: 'studio' | 'light'
  onToggleGrid: () => void
  onToggleGhost: () => void
  onToggleCopilot: () => void
  onOpenStep: () => void
  onDmuInfer?: () => void
  onDmuSweep?: () => void
  onDmuDisassembly?: () => void
  onDmuDynamics?: () => void
  onToggleDmuWorkspace?: () => void
}) {
  const run = (fn: () => void) => {
    onOpenChange(false)
    fn()
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="cmd-overlay" />
        <Dialog.Content className="cmd-dialog" aria-label="快捷命令面板">
          <Dialog.Title className="sr-only" style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden' }}>
            快捷命令面板
          </Dialog.Title>
          <Command loop>
            <div className="cmd-input-wrap">
              <Search />
              <Command.Input className="cmd-input" placeholder="搜索零件、视图方向或工作台命令…" autoFocus />
              <kbd>Esc</kbd>
            </div>
            <Command.List className="cmd-list">
              <Command.Empty className="cmd-empty">未找到匹配的命令或零件</Command.Empty>
              <Command.Group heading="常用工具" className="cmd-group">
                <Command.Item className="cmd-item" onSelect={() => run(onMeasure)}>
                  <Ruler />
                  切换几何测量
                  <span className="cmd-item-sub">
                    <kbd>M</kbd>
                  </span>
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onSection)}>
                  <Scissors />
                  开启 / 关闭动态剖切
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onCheck)}>
                  <ScanSearch />
                  运行当前版本工程检查
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onToggleCopilot)}>
                  <Sparkles />
                  展开 / 收起设计副驾
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onOpenStep)}>
                  <FolderOpen />
                  打开本地 STEP 文件
                </Command.Item>
              </Command.Group>
              {(onToggleDmuWorkspace || onDmuInfer || onDmuSweep || onDmuDisassembly || onDmuDynamics) && (
                <Command.Group heading="DMU 运动与核验" className="cmd-group">
                  {onToggleDmuWorkspace && (
                    <Command.Item className="cmd-item" onSelect={() => run(onToggleDmuWorkspace)}>
                      <Activity />
                      切换设计 / DMU 专业工作区
                    </Command.Item>
                  )}
                  {onDmuInfer && (
                    <Command.Item className="cmd-item" onSelect={() => run(onDmuInfer)}>
                      <Sparkles />
                      DMU · 纯 B-Rep 自动识别配合
                    </Command.Item>
                  )}
                  {onDmuSweep && (
                    <Command.Item className="cmd-item" onSelect={() => run(onDmuSweep)}>
                      <Activity />
                      DMU · 全行程零漏报间隙扫掠与撞停
                    </Command.Item>
                  )}
                  {onDmuDisassembly && (
                    <Command.Item className="cmd-item" onSelect={() => run(onDmuDisassembly)}>
                      <PackageOpen />
                      DMU · DFA 多步可拆装通道核验
                    </Command.Item>
                  )}
                  {onDmuDynamics && (
                    <Command.Item className="cmd-item" onSelect={() => run(onDmuDynamics)}>
                      <Gauge />
                      DMU · Exudyn 驱动扭矩与轴承反力
                    </Command.Item>
                  )}
                </Command.Group>
              )}
              <Command.Group heading="视图与显示" className="cmd-group">
                <Command.Item className="cmd-item" onSelect={() => run(() => goView('fit'))}>
                  <Maximize />
                  适应窗口
                  <span className="cmd-item-sub">
                    <kbd>F</kbd>
                  </span>
                </Command.Item>
                {(['iso', 'front', 'right', 'top', 'left', 'back', 'bottom'] as Orientation[]).map((v) => (
                  <Command.Item key={v} className="cmd-item" onSelect={() => run(() => goView(v))}>
                    <Compass />
                    转到{orientationNames[v]}
                    <span className="cmd-item-sub">{v.toUpperCase()}</span>
                  </Command.Item>
                ))}
                <Command.Item className="cmd-item" onSelect={() => run(onToggleTheme)}>
                  {theme === 'studio' ? <Sun /> : <Moon />}
                  切换为{theme === 'studio' ? '浅色制图室' : '深色工作室'}主题
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onToggleGhost)}>
                  <Layers />
                  切换透明穿透显示
                </Command.Item>
                <Command.Item className="cmd-item" onSelect={() => run(onToggleGrid)}>
                  <Grid3X3 />
                  显示 / 隐藏参考网格
                </Command.Item>
              </Command.Group>
              {parts.length > 0 && (
                <Command.Group heading="定位零件实例" className="cmd-group">
                  {parts.map((p) => (
                    <Command.Item
                      key={p.key}
                      value={p.label + ' ' + p.key}
                      className="cmd-item"
                      onSelect={() => run(() => focusPart(p.key))}
                    >
                      <Box style={{ color: p.color }} />
                      {p.label}
                      <span className="cmd-item-sub mono">{p.key}</span>
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

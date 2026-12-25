/** Unified single-tier precision CAD command header. */
import { useRef, useState } from 'react'
import {
  Activity,
  Box,
  Camera,
  Check,
  ChevronDown,
  CopyPlus,
  Expand,
  Film,
  FolderOpen,
  Grid3X3,
  Layers,
  Maximize,
  Moon,
  MousePointer2,
  Pencil,
  Ruler,
  Scissors,
  Search,
  SlidersHorizontal,
  Sparkles,
  Sun,
  X,
} from 'lucide-react'
import { EasyCadCubeMark, SegmentedPill } from '../shared/controls'
import { Tool } from '../shared/Tool'
import { VernierSlider } from '../shared/PrecisionUI'
import { filters, SectionPanel, sectionMiddle } from '../shared/inspect'
import { Files } from '../design/Files'
import type { SessionControl, Model } from '../design/session'
import type { ExplosionScope } from '../assembly/tree'
import type { Part, Section, Style } from '../shared/types'
import type { RenderSettings } from '../viewport/viewport'
import type { useSelection } from './useSelection'
import type { WorkspaceMode } from '../dmu/types'

const workspaceModes = [
  { value: 'design', label: '设计', icon: <Box /> },
  { value: 'dmu', label: 'DMU', icon: <Activity />, title: 'DMU 专业数字样机工作区' },
] as const

const actions = [
  { value: 'select', label: '选择', icon: <MousePointer2 /> },
  { value: 'measure', label: '测量', icon: <Ruler />, title: '几何测量 (M)' },
] as const

export const VIEWPORT_STYLES = [
  { value: 'edges', label: '带边', icon: <Box /> },
  { value: 'wire', label: '线框', icon: <Grid3X3 /> },
] as const

const projections = [
  { value: 'ortho', label: '正交', title: '正交投影' },
  { value: 'perspective', label: '透视', title: '透视投影' },
] as const

export function Header({
  model,
  session,
  menu,
  choose,
  setMenu,
  reviewing,
  selection,
  theme,
  setTheme,
  ghost,
  setGhost,
  grid,
  setGrid,
  panel,
  setPanel,
  setTree,
  loading,
  open,
  reimport,
  parts,
  cut,
  setCut,
  scope,
  explode,
  setExplode,
  style,
  setStyle,
  perspective,
  toggleProjection,
  fit,
  openPalette,
  renderSettings,
  onChangeRenderSettings,
  onExportRenderImage,
  evolutionCount,
  evolutionOpen,
  onToggleEvolution,
  workspaceMode = 'design',
  onChangeWorkspaceMode,
}: {
  model: Model
  session: SessionControl
  menu: string
  choose: (v: string) => void
  setMenu: (v: string) => void
  reviewing: boolean
  selection: ReturnType<typeof useSelection>
  theme: 'studio' | 'light'
  setTheme: (v: 'studio' | 'light') => void
  ghost: boolean
  setGhost: (v: boolean) => void
  grid: boolean
  setGrid: (v: boolean) => void
  panel: boolean
  setPanel: (v: boolean) => void
  setTree: (v: boolean) => void
  loading: boolean
  open: (file: File) => void
  reimport?: (file: File) => void
  parts: Part[]
  cut: Section | null
  setCut: (next: Section | null) => void
  scope: ExplosionScope | null
  explode: number
  setExplode: (amount: number) => void
  style: Style
  setStyle: (mode: Style) => void
  perspective: boolean
  toggleProjection: () => void
  fit: () => void
  openPalette: () => void
  renderSettings: RenderSettings
  onChangeRenderSettings: (patch: Partial<RenderSettings>) => void
  onExportRenderImage: () => void
  evolutionCount: number
  evolutionOpen: boolean
  onToggleEvolution: () => void
  workspaceMode?: WorkspaceMode
  onChangeWorkspaceMode?: (mode: WorkspaceMode) => void
}) {
  const { multi, setMulti, measuring, changeTool, filter, setFilter } = selection
  const input = useRef<HTMLInputElement>(null)
  const reimportInput = useRef<HTMLInputElement>(null)
  const { busy, state, act } = session
  const id = model.id
  const [renaming, setRenaming] = useState(false)
  const [draftName, setDraftName] = useState('')

  async function submitRename() {
    const clean = draftName.trim()
    if (!clean || !state?.active) {
      setRenaming(false)
      return
    }
    const ok = await act('rename', { project: state.active, title: clean })
    if (ok) setRenaming(false)
  }

  return (
    <header className="topbar chrome-bar" data-menu="">
      <div className="topbar-left">
        {renaming ? (
          <form
            className="brand-trigger"
            onSubmit={(e) => {
              e.preventDefault()
              void submitRename()
            }}
          >
            <EasyCadCubeMark />
            <input
              type="text"
              aria-label="重命名当前工程"
              autoFocus
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') setRenaming(false)
              }}
              style={{
                width: 136,
                height: 22,
                padding: '0 6px',
                fontSize: 12,
                borderRadius: 4,
                border: '1px solid var(--accent)',
                background: 'var(--slot)',
                color: 'var(--ink)',
              }}
            />
            <button type="submit" title="保存工程名" aria-label="保存工程名">
              <Check />
            </button>
            <button type="button" title="取消重命名" aria-label="取消重命名" onClick={() => setRenaming(false)}>
              <X />
            </button>
          </form>
        ) : (
          <>
            <button className="brand-trigger" title={model.name} onClick={() => choose('file')}>
              <EasyCadCubeMark />
              <span className="brand-name">EasyCAD</span>
              <span className="slash">/</span>
              <span className="doc-name">{model.name}</span>
              <ChevronDown />
            </button>
            {state?.active && (
              <Tool
                title="重命名当前工程"
                onClick={() => {
                  setMenu('')
                  setDraftName(
                    state.projects.find((p) => p.id === state.active)?.name || model.name || '',
                  )
                  setRenaming(true)
                }}
              >
                <Pencil />
              </Tool>
            )}
          </>
        )}
        {menu === 'file' && (
          <Files
            visibleId={id}
            reviewing={reviewing}
            session={session}
            open={() => input.current?.click()}
            reimport={reimport ? () => reimportInput.current?.click() : undefined}
            close={() => setMenu('')}
          />
        )}
        <button className="cmd-trigger" title="打开命令面板 (⌘K)" onClick={openPalette}>
          <Search />
          <span>命令</span>
          <kbd>⌘K</kbd>
        </button>
        {onChangeWorkspaceMode && (
          <SegmentedPill
            options={workspaceModes}
            ariaLabel="工作区模式"
            className="actions accent"
            value={workspaceMode}
            onChange={(v) => onChangeWorkspaceMode(v)}
          />
        )}
      </div>

      <div className="topbar-center">
        <SegmentedPill
          options={actions}
          ariaLabel="当前模式"
          className="actions accent"
          value={measuring ? 'measure' : 'select'}
          onChange={(v) => changeTool(v === 'measure')}
        />
        <em />
        <SegmentedPill
          className="filters"
          ariaLabel="选择过滤器"
          options={filters}
          value={filter}
          onChange={setFilter}
        />
        {!measuring && (
          <Tool title="连续多选" shortcut="Shift" active={multi} onClick={() => setMulti(!multi)}>
            <CopyPlus />
          </Tool>
        )}
        <em />
        <Tool
          title="动态剖切"
          disabled={!parts.length}
          active={!!cut}
          onClick={() => {
            if (!cut) setCut({ axis: 'Z', offset: sectionMiddle('Z', parts), flip: false })
            choose('section')
          }}
        >
          <Scissors />
          <span>剖切</span>
        </Tool>
        {scope && (
          <Tool
            title="装配爆炸视图"
            active={explode > 0 || menu === 'explode'}
            onClick={() => choose('explode')}
          >
            <Expand />
            <span>爆炸</span>
            {explode > 0 && <b className="mono">{Math.round(explode * 100)}%</b>}
          </Tool>
        )}
        <em />
        <SegmentedPill
          options={VIEWPORT_STYLES}
          ariaLabel="显示样式"
          className="styles"
          value={style}
          onChange={setStyle}
        />
        <SegmentedPill
          options={projections}
          ariaLabel="投影方式"
          className="projection"
          value={perspective ? 'perspective' : 'ortho'}
          onChange={(v) => {
            if ((v === 'perspective') !== perspective) toggleProjection()
          }}
        />
        <Tool title="透明显示" active={ghost} onClick={() => setGhost(!ghost)}>
          <Layers />
        </Tool>
        <Tool title="参考网格" active={grid} onClick={() => setGrid(!grid)}>
          <Grid3X3 />
        </Tool>
        <Tool title="适应窗口" shortcut="F" className="fit" onClick={fit}>
          <Maximize />
        </Tool>
        <Tool
          title="实时渲染设置"
          active={menu === 'render'}
          onClick={() => choose('render')}
        >
          <SlidersHorizontal />
        </Tool>
        <Tool
          title="导出渲染图"
          disabled={!parts.length}
          onClick={onExportRenderImage}
        >
          <Camera />
        </Tool>
        <Tool
          title="演化回放 / 导出视频"
          disabled={!evolutionCount}
          active={evolutionOpen}
          onClick={onToggleEvolution}
        >
          <Film />
        </Tool>

        {menu === 'section' && cut && (
          <SectionPanel
            parts={parts}
            cut={cut}
            setCut={(v) => {
              setCut(v)
              if (!v) setMenu('')
            }}
          />
        )}
        {scope && menu === 'explode' && (
          <div className="popover explode">
            <div>
              <Expand />
              <strong title={scope.label}>爆炸 · {scope.label}</strong>
              <i />
              <b>{Math.round(explode * 100)}%</b>
              <Tool title="关闭爆炸面板" onClick={() => setMenu('')}>
                <X />
              </Tool>
            </div>
            <div>
              <VernierSlider
                ariaLabel="爆炸比例"
                min={0}
                max={100}
                step={1}
                unit="%"
                resetValue={0}
                value={Math.round(explode * 100)}
                onChange={(v) => setExplode(v / 100)}
              />
            </div>
            <div className="presets">
              {[0, 35, 70, 100].map((n) => (
                <button
                  key={n}
                  className={Math.round(explode * 100) === n ? 'on' : ''}
                  onClick={() => setExplode(n / 100)}
                >
                  {n}%
                </button>
              ))}
            </div>
          </div>
        )}
        {menu === 'render' && (
          <div className="popover" style={{ width: 248, padding: 12, display: 'grid', gap: 10 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <SlidersHorizontal style={{ width: 14, height: 14 }} />
              <strong style={{ fontSize: 12 }}>实时渲染设置</strong>
              <i style={{ flex: 1 }} />
              <Tool title="关闭渲染设置" onClick={() => setMenu('')}>
                <X />
              </Tool>
            </div>
            <label style={{ display: 'grid', gap: 4, fontSize: 11.5 }}>
              <span>曝光 ({renderSettings.exposure.toFixed(2)})</span>
              <input
                type="range"
                min={0.4}
                max={2.2}
                step={0.05}
                value={renderSettings.exposure}
                onChange={(e) => onChangeRenderSettings({ exposure: Number(e.target.value) })}
              />
            </label>
            <label style={{ display: 'grid', gap: 4, fontSize: 11.5 }}>
              <span>环境反射 ({renderSettings.envIntensity.toFixed(2)})</span>
              <input
                type="range"
                min={0}
                max={2.5}
                step={0.05}
                value={renderSettings.envIntensity}
                onChange={(e) => onChangeRenderSettings({ envIntensity: Number(e.target.value) })}
              />
            </label>
            <label style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11.5 }}>
              <span>接触阴影</span>
              <input
                type="checkbox"
                checked={renderSettings.shadows}
                onChange={(e) => onChangeRenderSettings({ shadows: e.target.checked })}
              />
            </label>
          </div>
        )}
      </div>

      <div className="topbar-right">
        <Tool
          title={theme === 'studio' ? '切换浅色制图室' : '切换深色工作室'}
          onClick={() => setTheme(theme === 'studio' ? 'light' : 'studio')}
        >
          {theme === 'studio' ? <Sun /> : <Moon />}
        </Tool>
        <Tool
          title={panel ? '收起设计副驾' : '展开设计副驾'}
          shortcut="Tab"
          active={panel && !measuring}
          onClick={() => {
            if (measuring) changeTool(false)
            setPanel(measuring || !panel)
            if (innerWidth < 920) setTree(false)
          }}
        >
          <Sparkles />
          <span>副驾</span>
        </Tool>
        <button className="primary" disabled={loading || busy} onClick={() => input.current?.click()}>
          <FolderOpen />
          打开 STEP
        </button>
        <input
          ref={input}
          type="file"
          hidden
          accept=".step,.stp,.zip"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) open(file)
            e.target.value = ''
          }}
        />
        <input
          ref={reimportInput}
          data-reimport-input=""
          type="file"
          hidden
          accept=".step,.stp,.zip"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file && reimport) reimport(file)
            e.target.value = ''
          }}
        />
      </div>
    </header>
  )
}

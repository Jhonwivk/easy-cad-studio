/** User-facing selection modes, model properties and precision section controls. */
import { Box, CircleDot, FlipVertical2, MousePointer2, Slash, Square, X } from 'lucide-react'
import { SegmentedPill, type SegmentedPillOption } from './controls'
import { VernierSlider } from './PrecisionUI'
import { fmt, type Hit, type Mode, type Part, type Point, type Section } from './types'

export const filters: SegmentedPillOption<Mode>[] = [
  { value: 'auto', label: '智能', icon: <MousePointer2 />, title: '智能选择，靠近顶点或边时自动吸附 (0)' },
  { value: 'vertex', label: '点', icon: <CircleDot />, title: '只选择模型顶点 (1)' },
  { value: 'edge', label: '线', icon: <Slash />, title: '只选择直线、圆弧和曲线边 (2)' },
  { value: 'face', label: '面', icon: <Square />, title: '只选择表面 (3)' },
  { value: 'solid', label: '实体', icon: <Box />, title: '选择单个实体 (4)' },
]
export function HitIcon({ hit }: { hit: Hit }) {
  if (hit.vertex != null) return <CircleDot />
  if (hit.edge != null) return <Slash />
  if (hit.face != null) return <Square />
  return <Box />
}
export const coords = (p: Point) => p.map(fmt).join('  /  ')
export function SectionPanel({
  cut,
  setCut,
  parts,
}: {
  cut: Section
  setCut: (s: Section | null) => void
  parts: Part[]
}) {
  const axis = 'XYZ'.indexOf(cut.axis)
  const min = Math.min(...parts.map((p) => p.lo[axis])),
    max = Math.max(...parts.map((p) => p.hi[axis]))
  const mid = (min + max) / 2
  return (
    <div className="cut-panel">
      <div>
        <strong>动态剖切</strong>
        <i />
        <SegmentedPill
          ariaLabel="剖切轴"
          options={(['X', 'Y', 'Z'] as const).map((value) => ({ label: value, value }))}
          value={cut.axis}
          onChange={(axis) => setCut({ ...cut, axis, offset: sectionMiddle(axis, parts) })}
        />
        <button className="icon" title="反转剖切方向" onClick={() => setCut({ ...cut, flip: !cut.flip })}>
          <FlipVertical2 />
        </button>
        <button className="icon" title="关闭剖切" onClick={() => setCut(null)}>
          <X />
        </button>
      </div>
      <div>
        <VernierSlider
          ariaLabel="剖切位置"
          value={cut.offset}
          min={min}
          max={max}
          step={Math.max(0.05, (max - min) / 400)}
          unit="mm"
          resetValue={mid}
          onChange={(offset) => setCut({ ...cut, offset })}
        />
      </div>
    </div>
  )
}
export function sectionMiddle(axis: Section['axis'], parts: Part[]) {
  const i = 'XYZ'.indexOf(axis)
  return (Math.min(...parts.map((p) => p.lo[i])) + Math.max(...parts.map((p) => p.hi[i]))) / 2
}

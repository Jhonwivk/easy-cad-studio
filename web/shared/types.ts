export type Point = [number, number, number]
export type Fingerprint = {
  solids: number
  volume: number
  area: number
  center: Point
  inertia: [number, number, number]
  bounds: [Point, Point]
}
export type Part = {
  diameters?: number[]
  key: string
  label: string
  color: string
  material?: string
  lo: Point
  hi: Point
  volume: number
  solids: number
  role?: 'solid' | 'flexible' | 'reference'
  part_def?: string
  mesh_ref?: string
  instance_count?: number
  mirror?: string
  transform?: number[]
  fingerprint?: Fingerprint
}
export type Surface = {
  type: string
  area?: number
  normal?: Point
  diameter?: number
  axis?: Point
  origin?: Point
  bounds_mm?: [Point, Point]
  center_mm?: Point
  adjacent_faces?: number[]
  semi_angle_deg?: number
  major_radius?: number
  minor_radius?: number
}
export type Mode = 'auto' | 'vertex' | 'edge' | 'face' | 'solid'
export type Style = 'edges' | 'wire'
export type Section = { axis: 'X' | 'Y' | 'Z'; offset: number; flip: boolean }
export type Curve = {
  type: string
  length: number
  closed: boolean
  start: Point
  end: Point
  diameter?: number
  center?: Point
  axis?: Point
}
export type Solid = { lo: Point; hi: Point; volume: number }
export type Hit = {
  key: string
  face?: number
  edge?: number
  vertex?: number
  solid?: number
  point?: Point
  surface?: Surface
  curve?: Curve
  body?: Solid
}
export type MeshData = {
  vertices: number[]
  triangles: number[]
  faces: [number, Surface][]
  nodes: Point[]
  edges: { path: Point[]; curve: Curve }[]
  faceSolid: (number | null)[]
  solids: Solid[]
}
export function identity(h: Hit) {
  return [h.key, h.vertex, h.edge, h.face, h.solid].join(':')
}
export const isPart = (h: Hit) => h.vertex == null && h.edge == null && h.face == null && h.solid == null
export const describe = (h: Hit) => {
  if (h.vertex != null) return '顶点 ' + (h.vertex + 1)
  if (h.edge != null)
    return (
      (h.curve?.type === 'CIRCLE'
        ? h.curve.closed
          ? '圆边'
          : '圆弧'
        : h.curve?.type === 'LINE'
          ? '直线边'
          : '曲线边') +
      ' ' +
      (h.edge + 1)
    )
  if (h.face != null) return surfaceName(h.surface) + ' · ' + (h.face + 1)
  return h.solid != null ? '实体 ' + (h.solid + 1) : '零件'
}
export const reference = ({ key, vertex, edge, face, solid, point }: Hit) => ({
  key,
  vertex,
  edge,
  face,
  solid,
  point,
})
export const orientationNames = {
  front: '正视图',
  back: '后视图',
  left: '左视图',
  right: '右视图',
  top: '俯视图',
  bottom: '仰视图',
  iso: '等轴测',
  tri: '三轴测',
}
export type Orientation = keyof typeof orientationNames
export type ModelNode = { key: string; label?: string; children: ModelNode[] }
import type { Assembly } from '../assembly/assembly'
export type Report = { assembly?: Assembly | null; parts: Part[]; roots: ModelNode[]; complete: boolean }
export const fmt = (n: number) => Number(n.toFixed(2)).toLocaleString('zh-CN')
export const surfaceName = (s?: Surface) =>
  !s
    ? ''
    : s.type === 'CYLINDER' && s.diameter
      ? '圆柱面 Ø' + fmt(s.diameter) + ' mm'
      : s.type === 'SPHERE' && s.diameter
        ? '球面 Ø' + fmt(s.diameter) + ' mm'
        : s.type === 'TORUS' && s.minor_radius
          ? '环面 R' + fmt(s.minor_radius) + ' mm'
          : ({ PLANE: '平面', CONE: '圆锥面', TORUS: '环面', SPHERE: '球面' } as Record<string, string>)[
              s.type
            ] || '曲面'
export const extent = (p: Solid) => p.hi.map((v, i) => fmt(v - p.lo[i])).join(' × ') + ' mm'
export const asset = (id: string, name: string) =>
  '/geometry/' + id + '/' + name + (name.startsWith('p-') ? '?topology=3' : '')
export async function json<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    const message = await res.json().catch(() => null)
    throw new Error(typeof message?.detail === 'string' ? message.detail : '请求未完成，请检查当前项目')
  }
  return res.json()
}

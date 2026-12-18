import type { MeshData, Part, Point } from '../shared/types'

export type ThumbnailPart = Pick<Part, 'key'> & Partial<Omit<Part, 'key'>>

type Vec3 = [number, number, number]

const DEFAULT_COLOR = '#91a3b2'
const METAL_MATERIALS = new Set([
  'steel',
  'stainless_steel',
  'aluminum',
  'brass',
  'copper',
  'titanium',
  'cast_iron',
])

const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
]

function normalize(v: Vec3): Vec3 {
  const len = Math.hypot(v[0], v[1], v[2])
  return len > 1e-12 ? [v[0] / len, v[1] / len, v[2] / len] : [0, 0, 1]
}

// Isometric camera basis from direction (1, -1, 0.85) with Z-up
const VIEW_DIR = normalize([1, -1, 0.85])
const RIGHT_DIR = normalize(cross([0, 0, 1], VIEW_DIR))
const UP_DIR = normalize(cross(VIEW_DIR, RIGHT_DIR))

const KEY_LIGHT = normalize([0.42, -0.68, 0.82])
const FILL_LIGHT = normalize([-0.65, 0.35, 0.52])
const HALF_VEC = normalize([KEY_LIGHT[0] + VIEW_DIR[0], KEY_LIGHT[1] + VIEW_DIR[1], KEY_LIGHT[2] + VIEW_DIR[2]])

function project(p: Vec3): [number, number, number] {
  return [dot(p, RIGHT_DIR), -dot(p, UP_DIR), dot(p, VIEW_DIR)]
}

function parseHexColor(hex?: string): [number, number, number] {
  const raw = (hex || DEFAULT_COLOR).trim()
  const full = /^#([0-9a-f]{6})$/i.exec(raw)
  if (full) {
    const n = parseInt(full[1], 16)
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
  }
  const short = /^#([0-9a-f]{3})$/i.exec(raw)
  if (short) {
    const s = short[1]
    return [parseInt(s[0] + s[0], 16), parseInt(s[1] + s[1], 16), parseInt(s[2] + s[2], 16)]
  }
  return [145, 163, 178]
}

function clampByte(n: number): number {
  return Math.max(0, Math.min(255, Math.round(n)))
}

function shadeColor(base: [number, number, number], normal: Vec3, isMetal: boolean): string {
  const facing: Vec3 = dot(normal, VIEW_DIR) >= 0 ? normal : [-normal[0], -normal[1], -normal[2]]
  const diff1 = Math.max(0, dot(facing, KEY_LIGHT))
  const diff2 = Math.max(0, dot(facing, FILL_LIGHT))
  const ndh = Math.max(0, dot(facing, HALF_VEC))
  const spec = isMetal ? Math.pow(ndh, 12) * 0.34 : Math.pow(ndh, 20) * 0.09
  const shade = isMetal ? 0.32 + 0.58 * diff1 + 0.14 * diff2 : 0.42 + 0.48 * diff1 + 0.16 * diff2
  const r = clampByte(base[0] * shade + 255 * spec)
  const g = clampByte(base[1] * shade + 255 * spec)
  const b = clampByte(base[2] * shade + 255 * spec)
  return `rgb(${r},${g},${b})`
}

function validPoint(p: unknown): p is Point {
  return Array.isArray(p) && p.length === 3 && p.every((n) => typeof n === 'number' && Number.isFinite(n))
}

function resolveBoxBounds(part: ThumbnailPart): [Vec3, Vec3] {
  if (validPoint(part.lo) && validPoint(part.hi)) {
    const lo: Vec3 = [Math.min(part.lo[0], part.hi[0]), Math.min(part.lo[1], part.hi[1]), Math.min(part.lo[2], part.hi[2])]
    const hi: Vec3 = [Math.max(part.lo[0], part.hi[0]), Math.max(part.lo[1], part.hi[1]), Math.max(part.lo[2], part.hi[2])]
    const dx = hi[0] - lo[0]
    const dy = hi[1] - lo[1]
    const dz = hi[2] - lo[2]
    const maxSpan = Math.max(dx, dy, dz)
    if (maxSpan > 1e-6) {
      const eps = maxSpan * 0.03
      return [
        [lo[0] - (dx < eps ? eps : 0), lo[1] - (dy < eps ? eps : 0), lo[2] - (dz < eps ? eps : 0)],
        [hi[0] + (dx < eps ? eps : 0), hi[1] + (dy < eps ? eps : 0), hi[2] + (dz < eps ? eps : 0)],
      ]
    }
  }
  // Deterministic unit prism fallback when bounds are missing or degenerate
  return [
    [-0.55, -0.45, -0.38],
    [0.55, 0.45, 0.38],
  ]
}

type ProjectedPoly = {
  points: [number, number][]
  depth: number
  fill: string
  stroke?: string
}

function buildMeshPolygons(
  mesh: MeshData,
  base: [number, number, number],
  isMetal: boolean,
): ProjectedPoly[] | null {
  const verts = mesh.vertices
  const tris = mesh.triangles
  if (!verts || !tris || verts.length < 9 || tris.length < 3) return null

  const vertCount = Math.floor(verts.length / 3)
  const triCount = Math.floor(tris.length / 3)
  const stride = Math.max(1, Math.ceil(triCount / 360))

  const kept: { p0: Vec3; p1: Vec3; p2: Vec3; s0: [number, number, number]; s1: [number, number, number]; s2: [number, number, number]; normal: Vec3 }[] = []
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity

  for (let t = 0; t < triCount; t += stride) {
    const baseIdx = t * 3
    const i0 = tris[baseIdx]
    const i1 = tris[baseIdx + 1]
    const i2 = tris[baseIdx + 2]
    if (
      i0 < 0 ||
      i1 < 0 ||
      i2 < 0 ||
      i0 >= vertCount ||
      i1 >= vertCount ||
      i2 >= vertCount
    ) {
      continue
    }
    const p0: Vec3 = [verts[i0 * 3], verts[i0 * 3 + 1], verts[i0 * 3 + 2]]
    const p1: Vec3 = [verts[i1 * 3], verts[i1 * 3 + 1], verts[i1 * 3 + 2]]
    const p2: Vec3 = [verts[i2 * 3], verts[i2 * 3 + 1], verts[i2 * 3 + 2]]
    if (
      !Number.isFinite(p0[0]) ||
      !Number.isFinite(p0[1]) ||
      !Number.isFinite(p0[2]) ||
      !Number.isFinite(p1[0]) ||
      !Number.isFinite(p1[1]) ||
      !Number.isFinite(p1[2]) ||
      !Number.isFinite(p2[0]) ||
      !Number.isFinite(p2[1]) ||
      !Number.isFinite(p2[2])
    ) {
      continue
    }

    const e1: Vec3 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]]
    const e2: Vec3 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]]
    const rawNormal = cross(e1, e2)
    if (Math.hypot(rawNormal[0], rawNormal[1], rawNormal[2]) < 1e-10) continue

    const s0 = project(p0)
    const s1 = project(p1)
    const s2 = project(p2)
    for (const s of [s0, s1, s2]) {
      if (s[0] < minX) minX = s[0]
      if (s[0] > maxX) maxX = s[0]
      if (s[1] < minY) minY = s[1]
      if (s[1] > maxY) maxY = s[1]
    }
    kept.push({ p0, p1, p2, s0, s1, s2, normal: normalize(rawNormal) })
  }

  if (!kept.length || !Number.isFinite(minX)) return null

  const span = Math.max(maxX - minX, maxY - minY, 1e-6)
  const scale = 24 / span
  const cx = (minX + maxX) / 2
  const cy = (minY + maxY) / 2
  const mapPt = (s: [number, number, number]): [number, number] => [
    16 + (s[0] - cx) * scale,
    16 + (s[1] - cy) * scale,
  ]

  const polys: ProjectedPoly[] = kept.map((tri) => {
    const fill = shadeColor(base, tri.normal, isMetal)
    return {
      points: [mapPt(tri.s0), mapPt(tri.s1), mapPt(tri.s2)],
      depth: (tri.s0[2] + tri.s1[2] + tri.s2[2]) / 3,
      fill,
      stroke: fill,
    }
  })

  polys.sort((a, b) => a.depth - b.depth)
  return polys
}

function buildBoxPolygons(
  part: ThumbnailPart,
  base: [number, number, number],
  isMetal: boolean,
): ProjectedPoly[] {
  const [lo, hi] = resolveBoxBounds(part)
  const corners: Vec3[] = [
    [lo[0], lo[1], lo[2]], // 0
    [hi[0], lo[1], lo[2]], // 1
    [hi[0], hi[1], lo[2]], // 2
    [lo[0], hi[1], lo[2]], // 3
    [lo[0], lo[1], hi[2]], // 4
    [hi[0], lo[1], hi[2]], // 5
    [hi[0], hi[1], hi[2]], // 6
    [lo[0], hi[1], hi[2]], // 7
  ]

  const proj = corners.map(project)
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const s of proj) {
    if (s[0] < minX) minX = s[0]
    if (s[0] > maxX) maxX = s[0]
    if (s[1] < minY) minY = s[1]
    if (s[1] > maxY) maxY = s[1]
  }
  const span = Math.max(maxX - minX, maxY - minY, 1e-6)
  const scale = 23 / span
  const cx = (minX + maxX) / 2
  const cy = (minY + maxY) / 2
  const mapped: [number, number][] = proj.map((s) => [16 + (s[0] - cx) * scale, 16 + (s[1] - cy) * scale])

  const faces: { idx: [number, number, number, number]; normal: Vec3 }[] = [
    { idx: [4, 5, 6, 7], normal: [0, 0, 1] }, // +Z top
    { idx: [1, 2, 6, 5], normal: [1, 0, 0] }, // +X front-right
    { idx: [0, 1, 5, 4], normal: [0, -1, 0] }, // -Y front-left
    { idx: [0, 3, 2, 1], normal: [0, 0, -1] }, // -Z bottom
    { idx: [0, 4, 7, 3], normal: [-1, 0, 0] }, // -X back-left
    { idx: [2, 3, 7, 6], normal: [0, 1, 0] }, // +Y back-right
  ]

  const polys: ProjectedPoly[] = faces
    .filter((f) => dot(f.normal, VIEW_DIR) > 0)
    .map((f) => {
      const depth = f.idx.reduce((acc, i) => acc + proj[i][2], 0) / 4
      return {
        points: f.idx.map((i) => mapped[i]),
        depth,
        fill: shadeColor(base, f.normal, isMetal),
        stroke: 'rgba(15,23,42,0.35)',
      }
    })

  polys.sort((a, b) => a.depth - b.depth)
  return polys
}

export function renderPartThumbnailDataUrl(part: ThumbnailPart, mesh?: MeshData): string {
  const base = parseHexColor(part.color)
  const isMetal = !!part.material && METAL_MATERIALS.has(part.material)
  const isRef = part.role === 'reference'
  const meshPolys = mesh ? buildMeshPolygons(mesh, base, isMetal) : null
  const isMesh = meshPolys !== null
  const polys = meshPolys ?? buildBoxPolygons(part, base, isMetal)

  const body = polys
    .map((p) => {
      const pts = p.points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
      const stroke = p.stroke || p.fill
      const sw = isMesh ? '0.25' : '0.6'
      const extra = isRef ? ' fill-opacity="0.48" stroke-dasharray="2,1.2"' : ''
      return `<polygon points="${pts}" fill="${p.fill}" stroke="${stroke}" stroke-width="${sw}" stroke-linejoin="round"${extra}/>`
    })
    .join('')

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 32 32">${body}</svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

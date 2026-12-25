/** Display immutable STEP snapshots and select original geometry under view transforms.
 * No CAD reconstruction or design decisions live in the renderer. */
import * as T from 'three'
import type { ExplosionScope } from '../assembly/tree'
import { explodeOffsets } from './explode'
import { Navigation, direction } from './camera'
import { pickAt } from './picking'
import { SectionView } from './section'
import { Line2 } from 'three/addons/lines/Line2.js'
import { LineMaterial } from 'three/addons/lines/LineMaterial.js'
import { LineGeometry } from 'three/addons/lines/LineGeometry.js'
import {
  identity,
  isPart,
  describe,
  type Mode,
  type Style,
  type Orientation,
  type Section,
  type Point,
} from '../shared/types'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { asset, json, type Hit, type Part, type MeshData, type Report } from '../shared/types'
import { applyPresetToThreeMaterial, resolveMaterialPreset } from './materials'

export type RenderSettings = {
  exposure: number
  envIntensity: number
  shadows: boolean
}

type Body = {
  part: Part
  solid: T.Mesh<T.BufferGeometry, T.MeshPhysicalMaterial>
  outline: T.LineSegments<T.EdgesGeometry, T.LineBasicMaterial>
  data: MeshData
  wire: T.LineSegments<T.BufferGeometry, T.LineBasicMaterial>
  nodes: T.Points<T.BufferGeometry, T.PointsMaterial>
}
import type { Inspection } from '../assembly/assembly'
type Display = {
  inspection: Inspection | null
  dmuPoses?: Record<string, number[]> | null
  hidden: string[]
  picks: Hit[]
  grid: boolean
  ghost: boolean
  mode: Mode
  style: Style
  cut: Section | null
  dark: boolean
  scope: ExplosionScope | null
  explode: number
}
type Mark = T.Mesh<T.BufferGeometry, T.Material> | Line2

export function transformMeshData(base: MeshData, m: number[]): MeshData {
  const r00 = m[0], r01 = m[1], r02 = m[2], tx = m[3]
  const r10 = m[4], r11 = m[5], r12 = m[6], ty = m[7]
  const r20 = m[8], r21 = m[9], r22 = m[10], tz = m[11]
  const tp = (p: Point): Point => [
    r00 * p[0] + r01 * p[1] + r02 * p[2] + tx,
    r10 * p[0] + r11 * p[1] + r12 * p[2] + ty,
    r20 * p[0] + r21 * p[1] + r22 * p[2] + tz,
  ]
  const td = (d: Point): Point => [
    r00 * d[0] + r01 * d[1] + r02 * d[2],
    r10 * d[0] + r11 * d[1] + r12 * d[2],
    r20 * d[0] + r21 * d[1] + r22 * d[2],
  ]
  const taabb = (lo: Point, hi: Point): [Point, Point] => {
    let minX = Infinity, minY = Infinity, minZ = Infinity
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity
    for (const x of [lo[0], hi[0]]) {
      for (const y of [lo[1], hi[1]]) {
        for (const z of [lo[2], hi[2]]) {
          const [wx, wy, wz] = tp([x, y, z])
          if (wx < minX) minX = wx
          if (wy < minY) minY = wy
          if (wz < minZ) minZ = wz
          if (wx > maxX) maxX = wx
          if (wy > maxY) maxY = wy
          if (wz > maxZ) maxZ = wz
        }
      }
    }
    return [[minX, minY, minZ], [maxX, maxY, maxZ]]
  }

  const srcV = base.vertices
  const vertices = new Array<number>(srcV.length)
  for (let i = 0; i < srcV.length; i += 3) {
    const x = srcV[i], y = srcV[i + 1], z = srcV[i + 2]
    vertices[i] = r00 * x + r01 * y + r02 * z + tx
    vertices[i + 1] = r10 * x + r11 * y + r12 * z + ty
    vertices[i + 2] = r20 * x + r21 * y + r22 * z + tz
  }
  const nodes = (base.nodes || []).map(tp)
  const edges = (base.edges || []).map((e) => {
    const path = e.path.map(tp)
    const curve = {
      ...e.curve,
      start: path[0] ?? tp(e.curve.start),
      end: path[path.length - 1] ?? tp(e.curve.end),
      ...(e.curve.center ? { center: tp(e.curve.center) } : {}),
      ...(e.curve.axis ? { axis: td(e.curve.axis) } : {}),
    }
    return { path, curve }
  })
  const faces: MeshData['faces'] = (base.faces || []).map(([triEnd, info]) => [
    triEnd,
    {
      ...info,
      ...(info.origin ? { origin: tp(info.origin) } : {}),
      ...(info.center_mm ? { center_mm: tp(info.center_mm) } : {}),
      ...(info.normal ? { normal: td(info.normal) } : {}),
      ...(info.axis ? { axis: td(info.axis) } : {}),
      ...(info.bounds_mm ? { bounds_mm: taabb(info.bounds_mm[0], info.bounds_mm[1]) } : {}),
    },
  ])
  const solids = (base.solids || []).map((s) => {
    const [lo, hi] = taabb(s.lo, s.hi)
    return { lo, hi, volume: s.volume }
  })
  return {
    vertices,
    triangles: base.triangles,
    faces,
    nodes,
    edges,
    faceSolid: base.faceSolid || [],
    solids,
  }
}

const solidEdges = (data: MeshData) => {
  const segments: number[] = []
  for (const edge of data.edges)
    for (let i = 1; i < edge.path.length; i++) segments.push(...edge.path[i - 1], ...edge.path[i])
  return new T.BufferGeometry().setAttribute('position', new T.Float32BufferAttribute(segments, 3))
}
function external(data: MeshData) {
  const g = new T.BufferGeometry()
  g.setAttribute('position', new T.Float32BufferAttribute(data.vertices, 3))
  g.setIndex(data.triangles)
  g.computeVertexNormals()
  g.computeBoundingBox()
  return g
}
function createStudioGrid() {
  const geo = new T.PlaneGeometry(1, 1)
  const mat = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    side: T.DoubleSide,
    uniforms: {
      uMinor: { value: new T.Color(0x64748b) },
      uMajor: { value: new T.Color(0x94a3b8) },
      uOpacity: { value: 0.22 },
      uStep: { value: 10.0 },
      uRadius: { value: 600.0 },
      uCenter: { value: new T.Vector2(0, 0) },
    },
    vertexShader: `
      varying vec3 vWorld;
      void main() {
        vec4 wp = modelMatrix * vec4(position, 1.0);
        vWorld = wp.xyz;
        gl_Position = projectionMatrix * viewMatrix * wp;
      }
    `,
    fragmentShader: `
      varying vec3 vWorld;
      uniform vec3 uMinor;
      uniform vec3 uMajor;
      uniform float uOpacity;
      uniform float uStep;
      uniform float uRadius;
      uniform vec2 uCenter;
      float gridLine(vec2 p, float stepSize) {
        vec2 coord = p / stepSize;
        vec2 grid = abs(fract(coord - 0.5) - 0.5) / max(fwidth(coord), vec2(1e-4));
        return 1.0 - min(min(grid.x, grid.y), 1.0);
      }
      void main() {
        vec2 p = vWorld.xy;
        float minor = gridLine(p, uStep);
        float major = gridLine(p, uStep * 5.0);
        float dist = length(p - uCenter);
        float fade = 1.0 - smoothstep(uRadius * 0.25, uRadius, dist);
        float alpha = max(minor * 0.42, major * 0.92) * uOpacity * fade;
        if (alpha < 0.004) discard;
        vec3 col = mix(uMinor, uMajor, clamp(major, 0.0, 1.0));
        gl_FragColor = vec4(col, alpha);
      }
    `,
  })
  return new T.Mesh(geo, mat)
}

export class Viewport {
  scene = new T.Scene()
  nav: Navigation
  get camera() {
    return this.nav.camera
  }
  get controls() {
    return this.nav.controls
  }
  section = new SectionView(this.scene)
  bounds = new T.Box3()
  length = 1
  tooltip = document.createElement('div')
  hoverHit: Hit | null = null
  hoverMarks: Mark[] = []
  renderer = new T.WebGLRenderer({
    antialias: true,
    alpha: true,
    stencil: true,
    preserveDrawingBuffer: true,
  })
  bodies = new Map<string, Body>()
  meshes = new Map<string, Promise<MeshData>>()
  axis: HTMLCanvasElement
  grid = createStudioGrid()
  plane = new T.Mesh(
    new T.PlaneGeometry(1, 1),
    new T.ShadowMaterial({ transparent: true, opacity: 0.14, depthWrite: false }),
  )
  sun = new T.DirectionalLight(0xfff8f0, 1.75)
  fillLight = new T.DirectionalLight(0xdbeafe, 0.65)
  rimLight = new T.DirectionalLight(0xf1f5f9, 0.55)
  hemiLight = new T.HemisphereLight(0xf5faff, 0xdbe3f0, 0.45)
  env: T.WebGLRenderTarget
  renderSettings: RenderSettings = {
    exposure: 1.04,
    envIntensity: 0.9,
    shadows: true,
  }
  marks: Mark[] = []
  offsets = new Map<string, T.Vector3>()
  amount = 0
  lastTick = 0
  guides = new T.Group()
  dmuOverlay = new T.Group()
  dmuSeq = 0
  dmuLabel?: { point: Point; text: string; collision: boolean }
  reading?: [Point, Point]
  readingLabel?: string
  overlay = document.createElement('canvas')
  id = ''
  state: Display = {
    hidden: [],
    picks: [],
    grid: true,
    ghost: false,
    mode: 'face',
    style: 'edges',
    cut: null,
    dark: false,
    scope: null,
    inspection: null,
    explode: 0,
  }
  observer: ResizeObserver
  frame = 0
  loadSeq = 0

  width = 1
  height = 1
  hoverFrame = 0
  userMovedCamera = false
  controller = new AbortController()
  constructor(
    public host: HTMLDivElement,
    public select: (hit: Hit | null, extend: boolean) => void,
    public error: (s: string) => void,
    public cameraChanged: () => void,
  ) {
    const r = this.renderer,
      c = r.domElement
    r.localClippingEnabled = true
    r.setPixelRatio(Math.min(2, devicePixelRatio))
    r.toneMapping = T.ACESFilmicToneMapping
    r.toneMappingExposure = this.renderSettings.exposure
    r.shadowMap.enabled = this.renderSettings.shadows
    r.shadowMap.type = T.PCFSoftShadowMap
    c.ariaLabel = '三维模型，拖动旋转，滚轮缩放，按过滤器点选对象'
    host.appendChild(c)
    this.axis = document.createElement('canvas')
    this.axis.className = 'axis'
    this.axis.width = this.axis.height = 160
    host.appendChild(this.axis)
    const gen = new T.PMREMGenerator(r),
      room = new RoomEnvironment()
    this.env = gen.fromScene(room, 0.04)
    this.scene.environment = this.env.texture
    this.scene.environmentIntensity = 0.88 * this.renderSettings.envIntensity
    room.dispose()
    gen.dispose()
    this.nav = new Navigation(c, this.draw, cameraChanged)
    this.tooltip.className = 'hover-tip'
    this.tooltip.hidden = true
    this.overlay.className = 'dim'
    host.append(this.overlay, this.tooltip)
    this.sun.castShadow = this.renderSettings.shadows
    this.sun.shadow.mapSize.set(2048, 2048)
    this.plane.receiveShadow = this.renderSettings.shadows
    this.scene.add(
      this.grid,
      this.sun,
      this.sun.target,
      this.fillLight,
      this.fillLight.target,
      this.rimLight,
      this.rimLight.target,
      this.plane,
      this.hemiLight,
      this.dmuOverlay,
    )
    this.floor(new T.Box3(new T.Vector3(-200, -200, -50), new T.Vector3(200, 200, 80)))
    const opts = { signal: this.controller.signal }
    let down = [0, 0],
      moved = false
    c.addEventListener(
      'pointerdown',
      (e) => {
        this.hover(null)
        down = [e.clientX, e.clientY]
        moved = false
      },
      opts,
    )
    c.addEventListener(
      'pointermove',
      (e) => {
        if (Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) {
          moved = true
          if (e.buttons) this.userMovedCamera = true
        }
        if (e.buttons || this.hoverFrame || e.pointerType === 'touch') return
        this.hoverFrame = requestAnimationFrame(() => {
          this.hoverFrame = 0
          if (this.controller.signal.aborted || !c.matches(':hover')) return
          this.hover(this.ray(e), e)
        })
      },
      opts,
    )
    c.addEventListener(
      'pointerleave',
      () => {
        this.hover(null)
      },
      opts,
    )
    c.addEventListener(
      'pointerup',
      (e) => {
        if (e.button === 0 && !moved && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 6)
          this.select(this.ray(e), e.shiftKey || e.ctrlKey || e.metaKey)
      },
      opts,
    )
    c.addEventListener(
      'wheel',
      () => {
        this.userMovedCamera = true
        this.hover(null)
      },
      opts,
    )
    this.observer = new ResizeObserver(() => this.resize())
    this.observer.observe(host)
    this.resize()
  }
  ray(e: PointerEvent) {
    const rect = this.renderer.domElement.getBoundingClientRect()
    return pickAt(
      e.clientX - rect.left,
      e.clientY - rect.top,
      rect.width,
      rect.height,
      this.camera,
      this.bodies,
      this.state.mode,
      e.pointerType === 'touch',
      this.state.cut ? this.section.plane : null,
      this.state.style === 'wire',
    )
  }
  hover(hit: Hit | null, e?: PointerEvent) {
    if (hit && e) {
      const rect = this.host.getBoundingClientRect()
      this.tooltip.style.left = Math.max(4, Math.min(rect.width - 216, e.clientX - rect.left + 16)) + 'px'
      this.tooltip.style.top = Math.min(rect.height - 34, e.clientY - rect.top + 16) + 'px'
    }
    if ((!hit && !this.hoverHit) || (hit && this.hoverHit && identity(hit) === identity(this.hoverHit)))
      return
    this.hoverMarks.forEach((m) => this.disposeMesh(m))
    this.hoverMarks = []
    this.hoverHit = hit
    this.renderer.domElement.style.cursor = hit ? 'pointer' : 'grab'
    this.tooltip.hidden = !hit
    if (hit) {
      this.tooltip.textContent = this.bodies.get(hit.key)?.part.label + ' · ' + describe(hit)
      if (!this.state.picks.some((p) => identity(p) === identity(hit))) this.hoverMarks = this.mark(hit, true)
    }
    this.draw()
  }
  setInsets(left: number, right: number) {
    this.nav.insetLeft = left
    this.nav.insetRight = right
  }
  resize() {
    const w = (this.width = Math.max(1, this.host.clientWidth)),
      h = (this.height = Math.max(1, this.host.clientHeight))
    this.renderer.setSize(w, h, false)
    this.overlay.width = w * 2
    this.overlay.height = h * 2
    this.nav.resize(w, h)
  }
  floor(box: T.Box3) {
    const center = box.getCenter(new T.Vector3()),
      size = Math.max(1, box.getSize(new T.Vector3()).length())
    this.bounds = box
    this.length = size
    const zFloor = box.min.z - size * 0.028
    const radius = Math.max(80, size * 2.4)
    const exp = Math.floor(Math.log10(Math.max(1, size / 18)))
    const step = Math.pow(10, exp)
    this.grid.position.set(center.x, center.y, zFloor)
    this.grid.scale.set(radius * 2.2, radius * 2.2, 1)
    this.grid.material.uniforms.uStep.value = step
    this.grid.material.uniforms.uRadius.value = radius
    this.grid.material.uniforms.uCenter.value.set(center.x, center.y)
    this.plane.position.set(center.x, center.y, zFloor)
    this.plane.scale.setScalar(size * 4)
    this.sun.position
      .set(-0.18, -0.19, 1)
      .multiplyScalar(size * 2)
      .add(center)
    this.sun.target.position.copy(center)
    this.fillLight.position
      .set(0.85, -0.55, 0.45)
      .multiplyScalar(size * 2.2)
      .add(center)
    this.fillLight.target.position.copy(center)
    this.rimLight.position
      .set(-0.65, 0.9, 0.72)
      .multiplyScalar(size * 2.1)
      .add(center)
    this.rimLight.target.position.copy(center)
    this.sun.shadow.normalBias = size * 0.001
    this.sun.shadow.bias = -0.0005
    Object.assign(this.sun.shadow.camera, {
      left: -size,
      right: size,
      top: size,
      bottom: -size,
      near: size * 0.15,
      far: size * 5,
    })
    this.sun.shadow.camera.updateProjectionMatrix()
  }
  fit(view: Orientation | 'fit' | 'focus' | 'normal' = 'fit', remember = true) {
    if (!this.bodies.size) return
    if (remember) this.nav.remember()
    const n = this.camera.position.clone().sub(this.controls.target).normalize()
    if (view === 'normal') {
      const surface = this.state.picks[0]?.surface
      const normal = surface?.normal || surface?.axis
      if (!normal) return
      const facing = new T.Vector3(...normal)
      if (facing.dot(n) < 0) facing.negate()
      n.copy(facing)
    } else if (view !== 'fit' && view !== 'focus') n.copy(direction(view))
    this.nav.frame(
      n,
      (emit) => {
        const v = new T.Vector3()
        for (const [key, b] of this.bodies) {
          if (!b.solid.visible) continue
          const add = (p: T.Vector3) => emit(p.applyMatrix4(b.solid.matrix))
          const picks = this.state.picks.filter((h) => h.key === key)
          const attr = b.solid.geometry.getAttribute('position')
          if (view !== 'focus' || picks.some(isPart)) {
            for (let i = 0; i < attr.count; i++) add(v.fromBufferAttribute(attr, i))
          } else
            for (const hit of picks) {
              if (hit.vertex != null) add(v.fromArray(b.data.nodes[hit.vertex]))
              if (hit.edge != null) for (const p of b.data.edges[hit.edge].path) add(v.fromArray(p))
              if (hit.face != null || hit.solid != null) {
                const index = b.solid.geometry.index!
                b.data.faces.forEach(([end], i) => {
                  if (i !== hit.face && (hit.solid == null || b.data.faceSolid[i] !== hit.solid)) return
                  for (let j = (b.data.faces[i - 1]?.[0] || 0) * 3; j < end * 3; j++)
                    add(v.fromBufferAttribute(attr, index.getX(j)))
                })
              }
            }
        }
      },
      this.length,
    )
  }
  fetchMesh(name: string, id = this.id) {
    const url = asset(id, name)
    if (!this.meshes.has(url)) this.meshes.set(url, json<MeshData>(url))
    return this.meshes.get(url)!
  }
  showOverlap(name?: string) {
    if (!name) return
    const id = this.id
    let removed = false
    let marker: T.Mesh<T.BufferGeometry, T.MeshBasicMaterial> | undefined
    void this.fetchMesh(name, id)
      .then((data) => {
        if (removed || id !== this.id) return
        marker = new T.Mesh(
          external(data),
          new T.MeshBasicMaterial({
            color: 0xef2647,
            side: T.DoubleSide,
            depthTest: false,
            depthWrite: false,
            transparent: true,
            opacity: 0.9,
            toneMapped: false,
          }),
        )
        marker.renderOrder = 20
        this.scene.add(marker)
        this.draw()
      })
      .catch(() => {
        if (!removed) this.error('交叠区域加载失败')
      })
    return () => {
      removed = true
      if (marker) {
        this.disposeMesh(marker)
        this.draw()
      }
    }
  }
  getRenderSettings(): RenderSettings {
    return { ...this.renderSettings }
  }
  setRenderSettings(patch: Partial<RenderSettings>) {
    this.renderSettings = {
      exposure:
        typeof patch.exposure === 'number' && Number.isFinite(patch.exposure)
          ? Math.max(0.4, Math.min(2.2, patch.exposure))
          : this.renderSettings.exposure,
      envIntensity:
        typeof patch.envIntensity === 'number' && Number.isFinite(patch.envIntensity)
          ? Math.max(0, Math.min(2.5, patch.envIntensity))
          : this.renderSettings.envIntensity,
      shadows: typeof patch.shadows === 'boolean' ? patch.shadows : this.renderSettings.shadows,
    }
    this.renderer.toneMappingExposure = this.renderSettings.exposure
    this.renderer.shadowMap.enabled = this.renderSettings.shadows
    this.sun.castShadow = this.renderSettings.shadows
    this.plane.receiveShadow = this.renderSettings.shadows
    this.materials()
  }
  syncPartAppearances(parts: Part[]) {
    const byKey = new Map(parts.map((p) => [p.key, p]))
    for (const [k, b] of this.bodies) {
      const next = byKey.get(k)
      if (!next) continue
      b.part = { ...b.part, color: next.color, material: next.material }
    }
    this.materials()
  }
  async exportRenderImage(options?: {
    width?: number
    height?: number
    dark?: boolean
  }): Promise<{ blob: Blob; dataUrl: string; filename: string }> {
    const targetW = Math.max(1, Math.round(options?.width ?? this.width))
    const targetH = Math.max(1, Math.round(options?.height ?? this.height))
    const dark = options?.dark ?? this.state.dark
    const savedMarkVis = this.marks.map((m) => m.visible)
    const savedHoverVis = this.hoverMarks.map((m) => m.visible)
    const savedGuidesVis = this.guides.visible

    try {
      for (const m of this.marks) m.visible = false
      for (const m of this.hoverMarks) m.visible = false
      this.guides.visible = false

      this.renderer.setSize(targetW, targetH, false)
      this.nav.resize(targetW, targetH)
      this.renderer.render(this.scene, this.camera)

      const canvas = document.createElement('canvas')
      canvas.width = targetW
      canvas.height = targetH
      const ctx = canvas.getContext('2d')!
      const grad = ctx.createLinearGradient(0, 0, 0, targetH)
      if (dark) {
        grad.addColorStop(0, '#0f172a')
        grad.addColorStop(1, '#1e293b')
      } else {
        grad.addColorStop(0, '#f8fafc')
        grad.addColorStop(1, '#e2e8f0')
      }
      ctx.fillStyle = grad
      ctx.fillRect(0, 0, targetW, targetH)
      ctx.drawImage(this.renderer.domElement, 0, 0, targetW, targetH)

      const dataUrl = canvas.toDataURL('image/png')
      const blob = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob((out) => {
          if (out) {
            resolve(out)
            return
          }
          try {
            const [, b64 = ''] = dataUrl.split(',')
            const raw = atob(b64)
            const bytes = new Uint8Array(raw.length)
            for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
            resolve(new Blob([bytes], { type: 'image/png' }))
          } catch (err) {
            reject(err)
          }
        }, 'image/png')
      })
      const prefix = this.id ? this.id.slice(0, 8) : 'model'
      return {
        blob,
        dataUrl,
        filename: `EasyCAD-render-${prefix}.png`,
      }
    } finally {
      this.marks.forEach((m, i) => {
        m.visible = savedMarkVis[i] ?? true
      })
      this.hoverMarks.forEach((m, i) => {
        m.visible = savedHoverVis[i] ?? true
      })
      this.guides.visible = savedGuidesVis
      this.resize()
    }
  }
  snapshot(dark: boolean) {
    const source = this.renderer.domElement
    const image = document.createElement('canvas')
    const ratio = Math.min(1, 1440 / source.width, 1200 / source.height)
    image.width = Math.max(1, Math.round(source.width * ratio))
    image.height = Math.max(1, Math.round(source.height * ratio))
    const ctx = image.getContext('2d')!
    ctx.fillStyle = dark ? '#172236' : '#edf2f7'
    ctx.fillRect(0, 0, image.width, image.height)
    this.renderer.render(this.scene, this.camera)
    ctx.drawImage(source, 0, 0, image.width, image.height)
    return image.toDataURL('image/jpeg', 0.88).split(',')[1]
  }
  async load(
    id: string,
    report: Report,
    preserveDirection = false,
    sameCamera = false,
    preserveDisplay = false,
  ) {
    const seq = ++this.loadSeq
    this.hover(null)
    try {
      const hadBodies = this.bodies.size > 0
      if (!preserveDisplay) this.userMovedCamera = false
      const append =
        !!id &&
        this.id === id &&
        [...this.bodies.keys()].every((key) => report.parts.some((p) => p.key === key))
      const pending = report.parts.filter((p) => !append || !this.bodies.has(p.key))
      const list = await Promise.all(
        pending.map(async (p) => {
          if (p.mesh_ref && p.transform && p.transform.length === 16 && !p.mirror) {
            const defData = await this.fetchMesh(p.mesh_ref, id)
            return transformMeshData(defData, p.transform)
          }
          return this.fetchMesh('p-' + p.key + '.json', id)
        }),
      )
      if (seq !== this.loadSeq) return false
      if (!append) this.clear()
      this.id = id
      pending.forEach((part, i) => {
        const data = list[i],
          g = external(data)
        const solid = new T.Mesh(
          g,
          new T.MeshPhysicalMaterial({
            color: part.color,
            side: T.DoubleSide,
          }),
        )
        solid.name = part.key
        solid.castShadow = solid.receiveShadow = this.renderSettings.shadows
        const outline = new T.LineSegments(
          new T.EdgesGeometry(g, 23),
          new T.LineBasicMaterial({ color: 0x202c37, transparent: true, opacity: 0.38 }),
        )
        const wire = new T.LineSegments(
          solidEdges(data),
          new T.LineBasicMaterial({ color: 0x243d56, transparent: true, opacity: 0.82 }),
        )
        const nodes = new T.Points(
          new T.BufferGeometry().setAttribute('position', new T.Float32BufferAttribute(data.nodes.flat(), 3)),
          new T.PointsMaterial({
            size: 5,
            sizeAttenuation: false,
            color: 0x0066c4,
            toneMapped: false,
            transparent: true,
            opacity: 0.93,
          }),
        )
        this.bodies.set(part.key, { part, solid, outline, wire, nodes, data })
        this.scene.add(solid, outline, wire, nodes)
      })
      if (this.bodies.size) {
        const bounds = new T.Box3()
        this.bodies.forEach((b) => bounds.union(b.solid.geometry.boundingBox!))
        this.floor(bounds)
        if (!preserveDisplay) this.nav.history = []
      }
      const nextKeys = new Set(report.parts.map((p) => p.key))
      const keptDisplay =
        append
          ? this.state
          : preserveDisplay
            ? {
                ...this.state,
                hidden: this.state.hidden.filter((k) => nextKeys.has(k)),
                picks: this.state.picks.filter((p) => nextKeys.has(p.key) && isPart(p)),
                inspection: null,
              }
            : { ...this.state, picks: [], hidden: [], cut: null, scope: null, inspection: null, explode: 0 }
      this.update(keptDisplay, true)
      const keepPose = sameCamera || (preserveDisplay && hadBodies && this.userMovedCamera)
      if (!keepPose) this.fit(preserveDirection || hadBodies ? 'fit' : 'tri', false)
      const maxCachedMeshes = Math.max(160, report.parts.length * 2 + 32)
      if (this.meshes.size > maxCachedMeshes)
        for (const key of this.meshes.keys())
          if (!key.startsWith('/geometry/' + id + '/')) this.meshes.delete(key)
      return true
    } catch (e) {
      if (seq === this.loadSeq) this.error('无法读取三维几何，请重新加载')
      return false
    }
  }
  private mark(pick: Hit, hover: boolean) {
    const b = this.bodies.get(pick.key)
    const marks: Mark[] = []
    if (!b || !b.solid.visible) return marks
    const color = hover ? 0x0ea5ed : 0xff8b16
    const clippingPlanes = this.state.cut ? [this.section.plane] : []
    if (pick.edge != null && b.data.edges[pick.edge]) {
      const line = new Line2(
        new LineGeometry().setPositions(b.data.edges[pick.edge].path.flat()),
        new LineMaterial({
          color,
          linewidth: hover ? 3.3 : 4.5,
          transparent: true,
          depthTest: false,
          toneMapped: false,
          clippingPlanes,
        }),
      )
      line.renderOrder = 5
      marks.push(line)
    }
    if ((pick.vertex != null || (!hover && pick.face != null)) && pick.point) {
      const dot = new T.Mesh(
        new T.SphereGeometry(1, 18, 12),
        new T.MeshBasicMaterial({
          color: pick.vertex != null ? color : 0xc94706,
          toneMapped: false,
          transparent: true,
          depthTest: false,
          clippingPlanes,
        }),
      )
      dot.name = pick.vertex != null ? 'vertex' : 'point'
      dot.position.set(...pick.point)
      dot.renderOrder = 6
      marks.push(dot)
    }
    if (pick.face != null || pick.solid != null) {
      const original = b.solid.geometry
      const indices: number[] = []
      b.data.faces.forEach(([end], i) => {
        if (i !== pick.face && (pick.solid == null || pick.solid !== b.data.faceSolid[i])) return
        for (let j = (b.data.faces[i - 1]?.[0] || 0) * 3; j < end * 3; j++)
          indices.push(original.index!.getX(j))
      })
      const g = new T.BufferGeometry()
        .setAttribute('position', original.getAttribute('position'))
        .setIndex(indices)
      const surface = new T.Mesh(
        g,
        new T.MeshBasicMaterial({
          color,
          side: T.DoubleSide,
          transparent: true,
          opacity: hover ? 0.35 : 0.63,
          depthWrite: false,
          polygonOffset: true,
          polygonOffsetFactor: -2,
          polygonOffsetUnits: -2,
          clippingPlanes,
          toneMapped: false,
        }),
      )
      surface.renderOrder = 2
      marks.push(surface)
    }
    marks.forEach((m) => {
      m.userData.part = pick.key
      m.userData.anchor = m.position.clone()
      this.scene.add(m)
    })
    return marks
  }
  materials() {
    const { picks, hidden, style, ghost, dark, mode, cut } = this.state
    this.grid.material.uniforms.uMinor.value.set(dark ? 0x64748b : 0x64748b)
    this.grid.material.uniforms.uMajor.value.set(dark ? 0x94a3b8 : 0x334155)
    this.grid.material.uniforms.uOpacity.value = dark ? 0.24 : 0.2
    this.plane.material.opacity = dark ? 0.24 : 0.11
    this.scene.environmentIntensity = (dark ? 1.08 : 0.88) * this.renderSettings.envIntensity
    const visible: T.Mesh[] = []
    for (const [k, b] of this.bodies) {
      const relation = this.state.inspection?.link
      const second = relation?.b === k
      const active = relation
        ? relation.a === k || second
        : !this.state.explode && picks.some((p) => p.key === k && isPart(p))
      const isRef = b.part.role === 'reference'
      b.solid.visible = !hidden.includes(k)
      if (b.solid.visible && !isRef) visible.push(b.solid)
      b.outline.visible = b.solid.visible && style === 'edges' && mode !== 'edge'
      b.wire.visible = b.solid.visible && (mode === 'edge' || style === 'wire' || isRef)
      b.nodes.visible = b.solid.visible && mode === 'vertex'
      b.wire.material.opacity = style === 'wire' ? 0.84 : isRef ? 0.55 : 0.62
      b.wire.material.depthTest = style !== 'wire'
      b.outline.material.color.set(
        active ? (second ? 0x3b82f6 : 0xf59e0b) : isRef ? 0x3b82f6 : dark ? 0x8ea4be : 0x1e293b,
      )
      b.outline.material.opacity = active ? 0.9 : ghost || isRef ? 0.3 : dark ? 0.42 : 0.38
      const m = b.solid.material
      const preset = resolveMaterialPreset(b.part.material)
      applyPresetToThreeMaterial(m, preset, {
        color: b.part.color,
        envIntensity: this.renderSettings.envIntensity,
        style,
        isRef,
        ghost,
        active,
        highlightColor: second ? 0x3b82f6 : 0xf59e0b,
      })
      b.wire.material.color.set(
        active ? (second ? 0x3b82f6 : 0xf59e0b) : isRef ? 0x60a5fa : dark ? 0x93c5fd : 0x1e3a5f,
      )
      b.solid.castShadow = this.renderSettings.shadows && !m.transparent && !isRef
      b.solid.receiveShadow = this.renderSettings.shadows
      for (const mat of [m, b.outline.material, b.wire.material, b.nodes.material]) {
        mat.clippingPlanes = cut ? [this.section.plane] : null
      }
    }
    this.section.set(cut, visible, this.length, this.bounds, style !== 'wire' && !ghost)
    this.draw()
  }
  update(next: Display, reload = false) {
    const last = this.state
    if (last.scope !== next.scope) {
      // Always undo the previous branch's offsets before changing membership.
      if (this.amount) this.applyExplosion(0)
      this.clearGuides()
      if (next.scope) this.buildGuides(next.scope)
    }
    const prevPoses = last.dmuPoses ?? last.inspection?.poses ?? null
    const nextPoses = next.dmuPoses ?? next.inspection?.poses ?? null
    if (prevPoses !== nextPoses || last.inspection !== next.inspection || (reload && nextPoses)) {
      for (const [key, b] of this.bodies) {
        const pose = nextPoses?.[key]
        const matrix = new T.Matrix4()
        if (pose) matrix.fromArray(pose).transpose()
        for (const obj of [b.solid, b.outline, b.wire, b.nodes]) {
          matrix.decompose(obj.position, obj.quaternion, obj.scale)
          obj.updateMatrixWorld(true)
        }
      }
    }
    this.state = next
    this.grid.visible = next.grid
    this.hover(null)
    this.materials()
    if (reload || last.picks !== next.picks || last.hidden !== next.hidden || last.cut !== next.cut) {
      this.marks.forEach((m) => this.disposeMesh(m))
      this.marks = next.picks.flatMap((p) => this.mark(p, false))
    }
    this.draw()
  }
  buildGuides(scope: ExplosionScope) {
    this.scene.add(this.guides)
    for (const { keys, start, offset } of explodeOffsets(this.bodies, scope.groups)) {
      for (const key of keys) this.offsets.set(key, offset)
      if (!offset.lengthSq()) continue
      const line = new T.Line(
        new T.BufferGeometry().setFromPoints([new T.Vector3(), offset]),
        new T.LineDashedMaterial({
          dashSize: this.length * 0.009,
          gapSize: this.length * 0.005,
          color: 0x638097,
          transparent: true,
          opacity: 0.75,
        }),
      )
      line.computeLineDistances()
      line.name = keys[0]
      line.position.copy(start)
      this.guides.add(line)
    }
  }
  private applyExplosion(amount: number) {
    const old = this.amount
    this.amount = amount
    for (const [key, delta] of this.offsets) {
      const b = this.bodies.get(key)!
      for (const obj of [b.solid, b.outline, b.wire, b.nodes]) {
        obj.position.copy(delta).multiplyScalar(this.amount)
        obj.updateMatrixWorld(true)
      }
    }
    this.plane.visible = this.amount < 0.001
    // A local explosion must not recenter or zoom unrelated siblings.
    if (this.offsets.size !== this.bodies.size) return
    const factor = (1 + this.amount * 0.37) / (1 + old * 0.37)
    if (this.nav.perspective) {
      const t = this.controls.target
      this.camera.position.sub(t).multiplyScalar(factor).add(t)
      this.controls.update()
    } else {
      this.nav.scale *= factor
      this.nav.resize(this.width, this.height)
    }
  }
  animate(now: number) {
    const dt = this.lastTick ? Math.min(0.06, (now - this.lastTick) / 1000) : 0.016
    const diff = this.state.explode - this.amount
    if (diff !== 0) {
      this.applyExplosion(
        Math.abs(diff) < 0.001 ? this.state.explode : this.amount + diff * (1 - Math.exp(-12 * dt)),
      )
      this.lastTick = now
      this.draw()
    } else this.lastTick = 0
    this.guides.visible = this.amount > 0.015 && !this.state.cut
    for (const line of this.guides.children) {
      line.scale.setScalar(this.amount)
      line.visible = !this.state.hidden.includes(line.name)
    }
    for (const m of [...this.marks, ...this.hoverMarks]) {
      const object = this.bodies.get(m.userData.part)?.solid
      if (object) {
        m.position.copy(m.userData.anchor).applyMatrix4(object.matrix)
        m.quaternion.copy(object.quaternion)
      }
    }
  }
  dimension(points?: [Point, Point], label?: string) {
    this.reading = points
    this.readingLabel = label
    this.draw()
  }
  paintDimension() {
    const ctx = this.overlay.getContext('2d')!
    ctx.setTransform(2, 0, 0, 2, 0, 0)
    ctx.clearRect(0, 0, this.width, this.height)
    if (this.amount > 0.001) return
    const dark = this.state.dark
    if (this.reading) {
      const [p1, p2] = this.reading
      const [a, b] = this.reading.map((p) => {
        const v = new T.Vector3(...p).project(this.camera)
        return [((v.x + 1) * this.width) / 2, ((1 - v.y) * this.height) / 2]
      })
      ctx.lineCap = 'round'
      ctx.strokeStyle = dark ? 'rgba(12,14,19,0.7)' : 'rgba(255,255,255,0.85)'
      ctx.lineWidth = 4
      ctx.beginPath()
      ctx.moveTo(a[0], a[1])
      ctx.lineTo(b[0], b[1])
      ctx.stroke()

      ctx.strokeStyle = dark ? '#60a5fa' : '#1d63dc'
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.moveTo(a[0], a[1])
      ctx.lineTo(b[0], b[1])
      ctx.stroke()
      for (const [x, y] of [a, b]) {
        ctx.beginPath()
        ctx.fillStyle = dark ? '#11141b' : '#ffffff'
        ctx.arc(x, y, 4.5, 0, 2 * Math.PI)
        ctx.fill()
        ctx.stroke()
      }

      // Crisp on-canvas floating monospace dimension pill at midpoint
      const dist = Math.hypot(p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2])
      const text = this.readingLabel || Number(dist.toFixed(2)) + ' mm'
      const mx = (a[0] + b[0]) / 2
      const my = (a[1] + b[1]) / 2 - 14
      ctx.font = '600 11.5px ui-monospace, SFMono-Regular, Menlo, monospace'
      const tw = ctx.measureText(text).width
      const pw = tw + 14
      const ph = 22
      const rx = mx - pw / 2
      const ry = my - ph / 2
      ctx.fillStyle = dark ? 'rgba(18, 21, 28, 0.92)' : 'rgba(255, 255, 255, 0.95)'
      ctx.strokeStyle = dark ? '#3b82f6' : '#1d63dc'
      ctx.lineWidth = 1.25
      ctx.beginPath()
      ctx.roundRect(rx, ry, pw, ph, 5)
      ctx.fill()
      ctx.stroke()
      ctx.fillStyle = dark ? '#eef1f6' : '#111622'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(text, mx, my + 0.5)
    }
    if (this.dmuLabel) {
      const v = new T.Vector3(...this.dmuLabel.point).project(this.camera)
      if (v.z >= -1 && v.z <= 1) {
        const mx = ((v.x + 1) * this.width) / 2
        const my = ((1 - v.y) * this.height) / 2 - 18
        const text = this.dmuLabel.text
        ctx.font = '600 11px ui-monospace, SFMono-Regular, Menlo, monospace'
        const tw = ctx.measureText(text).width
        const pw = tw + 14
        const ph = 21
        const rx = Math.max(8, Math.min(this.width - pw - 8, mx - pw / 2))
        const ry = Math.max(8, Math.min(this.height - ph - 8, my - ph / 2))
        const isCol = this.dmuLabel.collision
        ctx.fillStyle = isCol
          ? dark
            ? 'rgba(69, 10, 10, 0.92)'
            : 'rgba(254, 226, 226, 0.96)'
          : dark
            ? 'rgba(14, 24, 34, 0.92)'
            : 'rgba(240, 249, 255, 0.96)'
        ctx.strokeStyle = isCol ? '#ef4444' : '#22d3ee'
        ctx.lineWidth = 1.25
        ctx.beginPath()
        ctx.roundRect(rx, ry, pw, ph, 999)
        ctx.fill()
        ctx.stroke()
        ctx.fillStyle = isCol ? (dark ? '#fecaca' : '#991b1b') : dark ? '#cffafe' : '#0e7490'
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        ctx.fillText(text, rx + pw / 2, ry + ph / 2 + 0.5)
      }
    }
  }
  draw = () => {
    if (this.frame) return
    this.frame = requestAnimationFrame((now) => {
      this.frame = 0
      this.animate(now)
      for (const m of [...this.marks, ...this.hoverMarks]) {
        if (m.name === 'vertex' || m.name === 'point')
          m.scale.setScalar(this.nav.pixelSize(m.position) * (m.name === 'vertex' ? 6 : 3.5))
      }
      const cube = this.host.parentElement?.querySelector<HTMLElement>('[data-cube]')
      if (cube) this.nav.cube(cube)
      this.renderer.render(this.scene, this.camera)
      this.paintDimension()
      const ctx = this.axis.getContext('2d')!
      ctx.clearRect(0, 0, 160, 160)
      ctx.lineWidth = 3
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.font = '600 20px system-ui'
      const rot = this.camera.quaternion.clone().invert()
      ;['X', 'Y', 'Z'].forEach((label, i) => {
        const v = new T.Vector3().setComponent(i, 1).applyQuaternion(rot)
        ctx.strokeStyle = ctx.fillStyle = ['#cb6355', '#25866b', '#417dc0'][i]
        ctx.beginPath()
        ctx.moveTo(80, 80)
        ctx.lineTo(80 + 43 * v.x, 80 - 43 * v.y)
        ctx.stroke()
        ctx.fillText(label, 80 + 61 * v.x, 80 - 61 * v.y)
      })
    })
  }
  disposeMesh(
    m: T.Mesh<T.BufferGeometry, T.Material> | T.LineSegments<T.BufferGeometry, T.Material> | T.Points | Line2,
  ) {
    this.scene.remove(m)
    m.geometry.dispose()
    if (!Array.isArray(m.material)) m.material.dispose()
  }
  clear() {
    this.bodies.forEach((b) => {
      this.disposeMesh(b.solid)
      this.disposeMesh(b.outline)
      this.disposeMesh(b.nodes)
      this.disposeMesh(b.wire)
    })
    this.bodies.clear()
    this.clearGuides()
  }
  clearGuides() {
    for (const child of this.guides.children) {
      if (child instanceof T.Line) {
        child.geometry.dispose()
        child.material.dispose()
      }
    }
    this.guides.clear()
    this.offsets.clear()
    this.amount = 0
    this.lastTick = 0
    this.plane.visible = true
  }
  clearDmuOverlay() {
    this.dmuSeq++
    this.dmuLabel = undefined
    for (const child of [...this.dmuOverlay.children]) {
      this.dmuOverlay.remove(child)
      if (child instanceof T.Mesh || child instanceof T.Line || child instanceof T.LineSegments) {
        child.geometry.dispose()
        if (!Array.isArray(child.material)) child.material.dispose()
      } else if (child instanceof T.ArrowHelper) {
        child.dispose()
      }
    }
    this.draw()
  }
  showDmuOverlay(opts: {
    envelopeUrl?: string | null
    extraEnvelopeUrls?: string[] | null
    overlapUrl?: string | null
    nearestPoints?: [Point, Point] | null
    clearanceLabel?: { text: string; collision?: boolean; point?: Point } | null
    jointGizmo?: {
      kind: 'revolute' | 'slider'
      origin: Point
      axis: Point
      limits: [number, number]
      value: number
      hardStops?: number[]
    } | null
    trajectories?: Array<{ points: Point[]; color?: number }> | null
    dfaArrows?: Array<{ origin: Point; direction?: Point | null; extractable: boolean; travel?: number | null }> | null
  }) {
    this.clearDmuOverlay()
    const seq = this.dmuSeq
    const {
      envelopeUrl,
      extraEnvelopeUrls,
      overlapUrl,
      nearestPoints,
      clearanceLabel,
      jointGizmo,
      trajectories,
      dfaArrows,
    } = opts
    const scaleRef = Math.max(10, this.nav.pose.scale || 80)

    if (jointGizmo) {
      const origin = new T.Vector3(...jointGizmo.origin)
      const axis = new T.Vector3(...jointGizmo.axis)
      if (axis.lengthSq() > 1e-8) {
        axis.normalize()
        const ref = Math.abs(axis.z) < 0.9 ? new T.Vector3(0, 0, 1) : new T.Vector3(1, 0, 0)
        const u = new T.Vector3().crossVectors(axis, ref).normalize()
        const v = new T.Vector3().crossVectors(axis, u).normalize()
        const [lo, hi] = jointGizmo.limits

        if (jointGizmo.kind === 'revolute') {
          const rad = Math.max(12, Math.min(scaleRef * 0.24, 65))
          // Rotation axis stub
          const stubPts = [
            origin.clone().addScaledVector(axis, -rad * 0.45),
            origin.clone().addScaledVector(axis, rad * 0.45),
          ]
          const stubLine = new T.Line(
            new T.BufferGeometry().setFromPoints(stubPts),
            new T.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.75, depthTest: false }),
          )
          stubLine.renderOrder = 21
          this.dmuOverlay.add(stubLine)

          // Semi-transparent protractor sector fan over [lo, hi]
          const steps = Math.max(16, Math.min(72, Math.ceil(Math.abs(hi - lo) / 4)))
          const fanPositions: number[] = []
          const rimPoints: T.Vector3[] = []
          const arcPoint = (deg: number, r: number) => {
            const radAng = (deg * Math.PI) / 180
            return origin
              .clone()
              .addScaledVector(u, Math.cos(radAng) * r)
              .addScaledVector(v, Math.sin(radAng) * r)
          }
          for (let i = 0; i <= steps; i++) {
            const a = lo + ((hi - lo) * i) / steps
            rimPoints.push(arcPoint(a, rad))
          }
          for (let i = 0; i < steps; i++) {
            const pA = rimPoints[i]
            const pB = rimPoints[i + 1]
            fanPositions.push(origin.x, origin.y, origin.z, pA.x, pA.y, pA.z, pB.x, pB.y, pB.z)
          }
          const fanGeo = new T.BufferGeometry()
          fanGeo.setAttribute('position', new T.Float32BufferAttribute(fanPositions, 3))
          const fanMesh = new T.Mesh(
            fanGeo,
            new T.MeshBasicMaterial({
              color: 0x38bdf8,
              transparent: true,
              opacity: 0.14,
              side: T.DoubleSide,
              depthTest: false,
              depthWrite: false,
            }),
          )
          fanMesh.renderOrder = 20
          this.dmuOverlay.add(fanMesh)

          const rimLine = new T.Line(
            new T.BufferGeometry().setFromPoints(rimPoints),
            new T.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.85, depthTest: false }),
          )
          rimLine.renderOrder = 22
          this.dmuOverlay.add(rimLine)

          // Graduated tick marks (every 15 deg + endpoints)
          const tickSegs: number[] = []
          const firstTick = Math.ceil(lo / 15) * 15
          for (let deg = firstTick; deg <= hi; deg += 15) {
            const pIn = arcPoint(deg, rad * (deg === 0 ? 0.72 : 0.86))
            const pOut = arcPoint(deg, rad)
            tickSegs.push(pIn.x, pIn.y, pIn.z, pOut.x, pOut.y, pOut.z)
          }
          if (tickSegs.length) {
            const tickGeo = new T.BufferGeometry()
            tickGeo.setAttribute('position', new T.Float32BufferAttribute(tickSegs, 3))
            const ticks = new T.LineSegments(
              tickGeo,
              new T.LineBasicMaterial({ color: 0x93c5fd, transparent: true, opacity: 0.72, depthTest: false }),
            )
            ticks.renderOrder = 22
            this.dmuOverlay.add(ticks)
          }

          // Hard-stop radial markers
          for (const hs of jointGizmo.hardStops || []) {
            const stopLine = new T.Line(
              new T.BufferGeometry().setFromPoints([origin.clone(), arcPoint(hs, rad * 1.06)]),
              new T.LineBasicMaterial({ color: 0x22d3ee, depthTest: false }),
            )
            stopLine.renderOrder = 24
            this.dmuOverlay.add(stopLine)
          }

          // Current angle pointer needle
          const needleEnd = arcPoint(jointGizmo.value, rad * 1.08)
          const needle = new T.Line(
            new T.BufferGeometry().setFromPoints([origin.clone(), needleEnd]),
            new T.LineBasicMaterial({ color: 0xf59e0b, depthTest: false }),
          )
          needle.renderOrder = 25
          this.dmuOverlay.add(needle)
          const tip = new T.Mesh(
            new T.SphereGeometry(Math.max(0.8, rad * 0.055), 10, 10),
            new T.MeshBasicMaterial({ color: 0xf59e0b, depthTest: false }),
          )
          tip.position.copy(needleEnd)
          tip.renderOrder = 26
          this.dmuOverlay.add(tip)
        } else {
          // Linear slider rail along axis
          const pLo = origin.clone().addScaledVector(axis, lo)
          const pHi = origin.clone().addScaledVector(axis, hi)
          const rail = new T.Line(
            new T.BufferGeometry().setFromPoints([pLo, pHi]),
            new T.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.9, depthTest: false }),
          )
          rail.renderOrder = 22
          this.dmuOverlay.add(rail)
          const tickR = Math.max(2.0, scaleRef * 0.03)
          const endSegs: number[] = []
          for (const endVal of [lo, 0, hi]) {
            if (endVal < lo || endVal > hi) continue
            const c = origin.clone().addScaledVector(axis, endVal)
            const a = c.clone().addScaledVector(u, -tickR)
            const b = c.clone().addScaledVector(u, tickR)
            endSegs.push(a.x, a.y, a.z, b.x, b.y, b.z)
          }
          if (endSegs.length) {
            const g = new T.BufferGeometry()
            g.setAttribute('position', new T.Float32BufferAttribute(endSegs, 3))
            const ticks = new T.LineSegments(
              g,
              new T.LineBasicMaterial({ color: 0x93c5fd, transparent: true, opacity: 0.8, depthTest: false }),
            )
            ticks.renderOrder = 22
            this.dmuOverlay.add(ticks)
          }
          for (const hs of jointGizmo.hardStops || []) {
            const hsPt = origin.clone().addScaledVector(axis, hs)
            const m = new T.Mesh(
              new T.SphereGeometry(Math.max(0.9, scaleRef * 0.015), 10, 10),
              new T.MeshBasicMaterial({ color: 0x22d3ee, depthTest: false }),
            )
            m.position.copy(hsPt)
            m.renderOrder = 24
            this.dmuOverlay.add(m)
          }
          const curPt = origin.clone().addScaledVector(axis, jointGizmo.value)
          const bead = new T.Mesh(
            new T.SphereGeometry(Math.max(1.1, scaleRef * 0.018), 12, 12),
            new T.MeshBasicMaterial({ color: 0xf59e0b, depthTest: false }),
          )
          bead.position.copy(curPt)
          bead.renderOrder = 26
          this.dmuOverlay.add(bead)
        }
      }
    }

    if (nearestPoints) {
      const [p1, p2] = nearestPoints
      const pts = [new T.Vector3(...p1), new T.Vector3(...p2)]
      const lineGeo = new T.BufferGeometry().setFromPoints(pts)
      const lineMat = new T.LineDashedMaterial({
        color: clearanceLabel?.collision ? 0xef4444 : 0x22d3ee,
        dashSize: 2.0,
        gapSize: 1.0,
        depthTest: false,
      })
      const line = new T.Line(lineGeo, lineMat)
      line.computeLineDistances()
      line.renderOrder = 25
      this.dmuOverlay.add(line)

      const beadRadius = Math.max(0.6, Math.min(2.5, scaleRef * 0.014))
      for (const pt of pts) {
        const bead = new T.Mesh(
          new T.SphereGeometry(beadRadius, 12, 12),
          new T.MeshBasicMaterial({ color: clearanceLabel?.collision ? 0xef4444 : 0x22d3ee, depthTest: false }),
        )
        bead.position.copy(pt)
        bead.renderOrder = 26
        this.dmuOverlay.add(bead)
      }
    }

    if (clearanceLabel) {
      const pt: Point | null =
        clearanceLabel.point ||
        (nearestPoints
          ? [
              (nearestPoints[0][0] + nearestPoints[1][0]) / 2,
              (nearestPoints[0][1] + nearestPoints[1][1]) / 2,
              (nearestPoints[0][2] + nearestPoints[1][2]) / 2,
            ]
          : null)
      if (pt) {
        this.dmuLabel = { point: pt, text: clearanceLabel.text, collision: !!clearanceLabel.collision }
      }
    }

    if (dfaArrows?.length) {
      const arrowLen = Math.max(12, scaleRef * 0.18)
      for (const item of dfaArrows) {
        const origin = new T.Vector3(...item.origin)
        if (item.extractable && item.direction) {
          const dir = new T.Vector3(...item.direction).normalize()
          const arrow = new T.ArrowHelper(dir, origin, arrowLen, 0x10b981, arrowLen * 0.25, arrowLen * 0.14)
          arrow.renderOrder = 24
          this.dmuOverlay.add(arrow)
        } else {
          const lockGeo = new T.SphereGeometry(Math.max(1.5, scaleRef * 0.025), 14, 14)
          const lockMat = new T.MeshBasicMaterial({
            color: 0xef4444,
            transparent: true,
            opacity: 0.78,
            depthTest: false,
          })
          const marker = new T.Mesh(lockGeo, lockMat)
          marker.position.copy(origin)
          marker.renderOrder = 24
          this.dmuOverlay.add(marker)
        }
      }
    }

    const loadMesh = (url: string, color: number, opacity: number, order: number) => {
      void json<{ vertices: number[]; triangles: number[] }>(url)
        .then((data) => {
          if (seq !== this.dmuSeq || !data.vertices?.length || !data.triangles?.length) return
          const g = new T.BufferGeometry()
          g.setAttribute('position', new T.Float32BufferAttribute(data.vertices, 3))
          g.setIndex(data.triangles)
          g.computeVertexNormals()
          const m = new T.MeshPhysicalMaterial({
            color,
            transparent: true,
            opacity,
            roughness: 0.25,
            metalness: 0.05,
            side: T.DoubleSide,
            depthWrite: false,
          })
          const meshObj = new T.Mesh(g, m)
          meshObj.renderOrder = order
          this.dmuOverlay.add(meshObj)
          this.draw()
        })
        .catch(() => {})
    }

    if (trajectories?.length) {
      const markerR = Math.max(0.8, Math.min(2.6, scaleRef * 0.014))
      for (const traj of trajectories) {
        if (!traj.points || traj.points.length < 2) continue
        const color = traj.color ?? 0x38bdf8
        const vecs = traj.points.map((p) => new T.Vector3(...p))
        const line = new T.Line(
          new T.BufferGeometry().setFromPoints(vecs),
          new T.LineBasicMaterial({ color, transparent: true, opacity: 0.92, depthTest: false }),
        )
        line.renderOrder = 24
        this.dmuOverlay.add(line)
        for (const endPt of [vecs[0], vecs[vecs.length - 1]]) {
          const dot = new T.Mesh(
            new T.SphereGeometry(markerR, 10, 10),
            new T.MeshBasicMaterial({ color, depthTest: false }),
          )
          dot.position.copy(endPt)
          dot.renderOrder = 25
          this.dmuOverlay.add(dot)
        }
      }
    }

    if (envelopeUrl) loadMesh(envelopeUrl, 0x38bdf8, 0.16, 12)
    if (extraEnvelopeUrls?.length) {
      for (const url of extraEnvelopeUrls) loadMesh(url, 0x38bdf8, 0.18, 12)
    }
    if (overlapUrl) loadMesh(overlapUrl, 0xef4444, 0.58, 22)
    this.draw()
  }
  dispose() {
    this.clearDmuOverlay()
    this.controller.abort()
    this.observer.disconnect()
    this.controls.dispose()
    this.loadSeq++

    cancelAnimationFrame(this.frame)
    cancelAnimationFrame(this.hoverFrame)
    this.clear()
    this.marks.forEach((m) => this.disposeMesh(m))

    this.hoverMarks.forEach((m) => this.disposeMesh(m))
    this.section.dispose()
    this.disposeMesh(this.plane)
    this.sun.shadow.dispose()
    this.disposeMesh(this.grid)
    this.env.dispose()
    this.renderer.dispose()
    this.host.replaceChildren()
  }
}

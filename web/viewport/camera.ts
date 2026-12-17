/** Handles view orientation, navigation history and projection. All poses use world Z up. */
import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import type { Orientation, Point } from '../shared/types'
export type Pose = {
  eye: Point
  target: Point
  zoom: number
  perspective: boolean
  scale: number
  near: number
  far: number
}
type Listener = () => void
const directions: Record<Orientation, Point> = {
  front: [0, -1, 0],
  back: [0, 1, 0],
  left: [-1, 0, 0],
  right: [1, 0, 0],
  top: [0, -1e-6, 1],
  bottom: [0, -1e-6, -1],
  iso: [1, -1, 1],
  tri: [0.84, -1, 1.6],
}
export function direction(view: Orientation) {
  return new T.Vector3(...directions[view]).normalize()
}

export class Navigation {
  camera: T.OrthographicCamera | T.PerspectiveCamera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 100000)
  controls: OrbitControls
  history: Pose[] = []
  scale = 500
  width = 1
  height = 1
  insetLeft = 0
  insetRight = 0
  insetTop = 52
  insetBottom = 28
  lastStart = 0
  fitWidth = 0
  fitHeight = 0
  constructor(
    private canvas: HTMLCanvasElement,
    private draw: Listener,
    private changed: Listener,
  ) {
    this.camera.up.set(0, 0, 1)
    this.camera.position.copy(direction('tri')).multiplyScalar(1100)
    this.controls = this.bind()
  }
  private bind() {
    const orbit = new OrbitControls(this.camera, this.canvas)
    orbit.zoomToCursor = true
    orbit.minZoom = 0.03
    orbit.maxZoom = 150
    orbit.addEventListener('change', this.draw)
    orbit.addEventListener('start', () => {
      if (performance.now() - this.lastStart > 320) this.remember()
      this.lastStart = performance.now()
    })
    return orbit
  }
  get perspective() {
    return this.camera instanceof T.PerspectiveCamera
  }
  get pose(): Pose {
    const c = this.camera
    return {
      eye: c.position.toArray(),
      target: this.controls.target.toArray(),
      zoom: c.zoom,
      perspective: this.perspective,
      scale: this.scale,
      near: c.near,
      far: c.far,
    }
  }
  remember() {
    const pose = this.pose
    if (JSON.stringify(pose) !== JSON.stringify(this.history.at(-1))) this.history.push(pose)
    if (this.history.length > 32) this.history.shift()
  }
  back() {
    const now = this.pose
    while (this.history.length) {
      const pose = this.history.pop()!
      if (
        pose.perspective !== now.perspective ||
        Math.abs(now.zoom - pose.zoom) > 0.00001 ||
        Math.abs(now.scale - pose.scale) > 0.00001 ||
        pose.eye.some((x, i) => Math.abs(x - now.eye[i]) > 0.00001) ||
        pose.target.some((x, i) => Math.abs(x - now.target[i]) > 0.00001)
      ) {
        this.restore(pose)
        return
      }
    }
  }
  restore(p: Pose) {
    if (this.perspective !== p.perspective) {
      this.controls.dispose()
      this.camera = p.perspective ? new T.PerspectiveCamera(32) : new T.OrthographicCamera()
      this.camera.up.set(0, 0, 1)
      this.camera.position.fromArray(p.eye)
      this.controls = this.bind()
    }
    this.scale = p.scale
    this.camera.position.fromArray(p.eye)
    this.controls.target.fromArray(p.target)
    Object.assign(this.camera, { near: p.near, far: p.far, zoom: p.zoom })
    this.resize(this.width, this.height)
    this.controls.update()
    this.changed()
  }
  toggle() {
    this.remember()
    const p = this.pose
    const c = this.camera,
      t = this.controls.target,
      dir = c.position.clone().sub(t)
    const factor = (2 * Math.tan(T.MathUtils.degToRad(16)) * Math.min(this.width, this.height)) / this.height
    if (this.perspective) {
      p.scale = (dir.length() * factor) / c.zoom
      p.eye = dir
        .normalize()
        .multiplyScalar(Math.max(p.scale * 3, c.far * 0.08))
        .add(t)
        .toArray()
    } else {
      p.scale /= c.zoom
      p.eye = dir
        .normalize()
        .multiplyScalar(p.scale / factor)
        .add(t)
        .toArray()
    }
    p.near = Math.min(p.near, p.scale * 0.001)
    p.far = Math.max(p.far, p.scale * 60)
    this.restore({ ...p, perspective: !this.perspective, zoom: 1 })
  }
  resize(w: number, h: number) {
    if (this.fitWidth && this.fitHeight && (this.width !== w || this.height !== h)) {
      const span = (x: number, y: number) => Math.max(this.fitWidth / (x * 0.84), this.fitHeight / (y * 0.67))
      const ratio = span(w, h) / span(this.width, this.height)
      this.scale *= (ratio * Math.min(w, h)) / Math.min(this.width, this.height)
      if (this.perspective) {
        const t = this.controls.target
        this.camera.position
          .sub(t)
          .multiplyScalar((ratio * h) / this.height)
          .add(t)
        this.controls.update()
      }
    }
    this.width = w
    this.height = h
    const u = this.scale / Math.min(w, h) / 2
    if (this.camera instanceof T.PerspectiveCamera) this.camera.aspect = w / h
    else Object.assign(this.camera, { left: -w * u, right: w * u, top: h * u, bottom: -h * u })
    this.camera.updateProjectionMatrix()
    this.draw()
  }
  pixelSize(point: T.Vector3) {
    return this.camera instanceof T.PerspectiveCamera
      ? (2 * Math.tan(T.MathUtils.degToRad(this.camera.fov / 2)) * point.distanceTo(this.camera.position)) /
          this.height
      : this.scale / Math.min(this.width, this.height) / this.camera.zoom
  }
  frame(n: T.Vector3, points: (add: (v: T.Vector3) => void) => void, fullSize: number) {
    if (Math.abs(n.z) > 0.9999999) {
      n.x = 0
      n.y = -1e-6
      n.normalize()
    }
    const right = new T.Vector3().crossVectors(this.camera.up, n).normalize(),
      up = new T.Vector3().crossVectors(n, right)
    const bounds = new T.Box3(),
      v = new T.Vector3()
    points((p) => bounds.expandByPoint(v.set(p.dot(right), p.dot(up), p.dot(n))))
    if (bounds.isEmpty()) return
    const size = bounds.getSize(v)
    this.fitWidth = size.x
    this.fitHeight = size.y
    const safeW = Math.max(240, this.width - this.insetLeft - this.insetRight)
    const safeH = Math.max(200, this.height - this.insetTop - this.insetBottom)
    const scale =
      Math.max(size.x / (safeW * 0.82), size.y / (safeH * 0.72)) *
      Math.min(this.width, this.height)
    this.scale = scale < 1e-6 ? Math.max(fullSize * 0.12, 0.1) : scale
    const depth = size.z
    const mid = bounds.getCenter(v)
    const px = this.scale / Math.min(this.width, this.height)
    const shiftX = ((this.insetRight - this.insetLeft) / 2) * px
    const shiftY = ((this.insetTop - this.insetBottom) / 2) * px
    const t = this.controls.target
      .copy(right)
      .multiplyScalar(mid.x + shiftX)
      .addScaledVector(up, mid.y + shiftY)
      .addScaledVector(n, mid.z)
    const c = this.camera
    const dist =
      c instanceof T.PerspectiveCamera
        ? (this.scale * this.height) /
            Math.min(this.width, this.height) /
            (2 * Math.tan(T.MathUtils.degToRad(c.fov / 2))) +
          depth * 0.42
        : fullSize * 3
    c.position.copy(t).addScaledVector(n, dist)
    c.zoom = 1
    c.near = Math.min(fullSize, this.scale) * 0.0005
    c.far = Math.max(fullSize * 20, dist * 4)
    this.controls.update()
    this.resize(this.width, this.height)
  }
  cube(el: HTMLElement) {
    // CSS front/right/top = CAD -Y/+X/+Z. CSS Y increases downward.
    const view = this.camera.matrixWorldInverse
    const axes = [
      [1, 0, 0],
      [0, 0, -1],
      [0, -1, 0],
    ].flatMap((axis) => {
      const p = new T.Vector3().fromArray(axis).transformDirection(view)
      return [p.x, -p.y, p.z, 0]
    })
    el.style.transform = 'matrix3d(' + [...axes, 0, 0, 0, 1].join(',') + ')'
  }
}

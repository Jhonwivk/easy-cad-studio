/** A moving clipping plane, stencil cross-section fill, and translucent plane visual.
 * The plane is a viewport aid and never becomes a selectable CAD face. */
import * as T from 'three'
import type { Section } from '../shared/types'

export type SectionPlaneBox = {
  center: [number, number, number]
  normal: [number, number, number]
  span: number
}

export function computeSectionPlaneBox(cut: Section, bounds: T.Box3, minSize = 20): SectionPlaneBox {
  const axis = 'XYZ'.indexOf(cut.axis)
  const centerVec = bounds.isEmpty() ? new T.Vector3() : bounds.getCenter(new T.Vector3())
  const sizeVec = bounds.isEmpty() ? new T.Vector3() : bounds.getSize(new T.Vector3())
  const center: [number, number, number] = [centerVec.x, centerVec.y, centerVec.z]
  center[axis] = cut.offset
  const normal: [number, number, number] = [0, 0, 0]
  normal[axis] = cut.flip ? 1 : -1
  const dims = [sizeVec.x, sizeVec.y, sizeVec.z]
  const perpMax = Math.max(...dims.filter((_, i) => i !== axis))
  const span = Math.max(minSize, perpMax * 1.25)
  return { center, normal, span }
}

export class SectionView {
  readonly group = new T.Group()
  readonly plane = new T.Plane()
  readonly planeVisual = new T.Group()
  private readonly planeQuad = new T.Mesh(
    new T.PlaneGeometry(1, 1),
    new T.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.14,
      side: T.DoubleSide,
      depthWrite: false,
      toneMapped: false,
    }),
  )
  private readonly planeBorder = new T.LineLoop(
    new T.BufferGeometry().setFromPoints([
      new T.Vector3(-0.5, -0.5, 0),
      new T.Vector3(0.5, -0.5, 0),
      new T.Vector3(0.5, 0.5, 0),
      new T.Vector3(-0.5, 0.5, 0),
    ]),
    new T.LineBasicMaterial({
      color: 0x0ea5e9,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
      toneMapped: false,
    }),
  )
  readonly cap = new T.Mesh(
    new T.PlaneGeometry(1, 1),
    new T.MeshBasicMaterial({
      color: 0xf0ae5d,
      side: T.DoubleSide,
      stencilWrite: true,
      stencilRef: 0,
      stencilFunc: T.NotEqualStencilFunc,
      stencilFail: T.ReplaceStencilOp,
      stencilZFail: T.ReplaceStencilOp,
      stencilZPass: T.ReplaceStencilOp,
      toneMapped: false,
    }),
  )
  private mask(side: T.Side, op: T.StencilOp) {
    return new T.MeshBasicMaterial({
      side,
      colorWrite: false,
      depthWrite: false,
      depthTest: false,
      clippingPlanes: [this.plane],
      stencilWrite: true,
      stencilFunc: T.AlwaysStencilFunc,
      stencilFail: op,
      stencilZFail: op,
      stencilZPass: op,
    })
  }
  private back = this.mask(T.BackSide, T.IncrementWrapStencilOp)
  private front = this.mask(T.FrontSide, T.DecrementWrapStencilOp)
  constructor(scene: T.Scene) {
    this.group.visible = false
    this.planeVisual.visible = false
    this.planeVisual.name = 'section-plane-visual'
    this.planeQuad.renderOrder = 1
    this.planeBorder.renderOrder = 2
    this.planeVisual.add(this.planeQuad, this.planeBorder)
    scene.add(this.group, this.planeVisual)
  }
  apply(cut: Section | null, fill: boolean, bounds: T.Box3, parts: T.Mesh[] = [], size?: number) {
    this.group.clear()
    this.group.visible = !!cut
    this.planeVisual.visible = !!cut
    if (!cut) return
    const box = computeSectionPlaneBox(cut, bounds)
    const normal = new T.Vector3(...box.normal)
    this.plane.set(normal, cut.flip ? -cut.offset : cut.offset)
    this.planeVisual.position.set(...box.center)
    this.planeVisual.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal)
    this.planeVisual.scale.set(box.span, box.span, 1)
    if (!fill) return
    for (const solid of parts) {
      for (const mat of [this.back, this.front]) {
        const mask = new T.Mesh(solid.geometry, mat)
        mask.renderOrder = -2
        mask.matrixAutoUpdate = false
        mask.matrix = solid.matrix
        this.group.add(mask)
      }
    }
    const capScale = size != null && size > 0 ? 2 * size : box.span * 2
    this.cap.scale.setScalar(capScale)
    this.cap.position.set(...box.center)
    this.cap.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal)
    this.cap.renderOrder = -1
    this.group.add(this.cap)
  }
  set(cut: Section | null, solids: T.Mesh[], size: number, bounds: T.Box3, fill: boolean) {
    this.apply(cut, fill, bounds, solids, size)
  }
  dispose() {
    this.group.clear()
    this.planeVisual.clear()
    this.planeQuad.geometry.dispose()
    this.planeQuad.material.dispose()
    this.planeBorder.geometry.dispose()
    this.planeBorder.material.dispose()
    this.cap.geometry.dispose()
    this.cap.material.dispose()
    this.back.dispose()
    this.front.dispose()
  }
}

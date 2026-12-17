/** A moving clipping plane and a stencil fill for the exposed cross-section.
 * The plane is a viewport aid and never becomes a selectable CAD face. */
import * as T from 'three'
import type { Section } from '../shared/types'

export class SectionView {
  readonly group = new T.Group()
  readonly plane = new T.Plane()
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
    scene.add(this.group)
  }
  set(cut: Section | null, solids: T.Mesh[], size: number, bounds: T.Box3, fill: boolean) {
    this.group.clear()
    this.group.visible = !!cut
    if (!cut) return
    const axis = 'XYZ'.indexOf(cut.axis)
    const normal = new T.Vector3().setComponent(axis, cut.flip ? 1 : -1)
    this.plane.set(normal, cut.flip ? -cut.offset : cut.offset)
    if (!fill) return
    for (const solid of solids) {
      for (const mat of [this.back, this.front]) {
        const mask = new T.Mesh(solid.geometry, mat)
        mask.renderOrder = -2
        mask.matrixAutoUpdate = false
        mask.matrix = solid.matrix
        this.group.add(mask)
      }
    }
    this.cap.scale.setScalar(2 * size)
    this.cap.position.copy(bounds.getCenter(new T.Vector3())).setComponent(axis, cut.offset)
    this.cap.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal)
    this.cap.renderOrder = -1
    this.group.add(this.cap)
  }
  dispose() {
    this.group.clear()
    this.cap.geometry.dispose()
    this.cap.material.dispose()
    this.back.dispose()
    this.front.dispose()
  }
}

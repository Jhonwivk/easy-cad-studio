/** Project CAD topology to the screen, snap in pixels and reject occluded or clipped candidates.
 * Display triangles locate faces. They never supply selectable edge or vertex identities. */
import * as T from 'three'
import type { Hit, MeshData, Mode, Point } from '../shared/types'
export type PickBody = { data: MeshData; solid: T.Mesh }
type Candidate = { hit: Hit; d: number; z: number }
const temp = new T.Vector3()
export function pickAt(
  x: number,
  y: number,
  w: number,
  h: number,
  camera: T.Camera,
  bodies: Map<string, PickBody>,
  mode: Mode,
  touch: boolean,
  clip: T.Plane | null,
  wire: boolean,
): Hit | null {
  const visible = [...bodies.values()].filter((b) => b.solid.visible)
  const meshes = visible.map((b) => b.solid)
  const ray = new T.Raycaster()
  const inSection = (v: T.Vector3) => !clip || clip.distanceToPoint(v) >= -1e-5
  function cast(px: number, py: number) {
    ray.setFromCamera(new T.Vector2((2 * px) / w - 1, 1 - (2 * py) / h), camera)
    return ray.intersectObjects(meshes, false).find((q) => inSection(q.point))
  }
  const main = cast(x, y)
  if (mode === 'vertex' || mode === 'edge' || mode === 'auto') {
    const candidates: Candidate[] = []
    const matrix = new T.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
    let world = new T.Matrix4()
    const project = (p: Point, v: T.Vector3) => {
      v.fromArray(p).applyMatrix4(world).applyMatrix4(matrix)
      v.x = ((v.x + 1) * w) / 2 - x
      v.y = ((1 - v.y) * h) / 2 - y
      return v
    }
    const radius = (mode === 'auto' ? 4.5 : 10) * (touch ? 1.65 : 1)
    const a = new T.Vector3(),
      b = new T.Vector3()
    for (const { data, solid } of visible) {
      const key = solid.name
      world = solid.matrixWorld
      if (mode !== 'edge')
        data.nodes.forEach((p, vertex) => {
          project(p, a)
          const d = Math.hypot(a.x, a.y)
          if (d <= radius && inSection(temp.fromArray(p).applyMatrix4(world)))
            candidates.push({ hit: { key, vertex, point: p }, d: d * 0.72, z: a.z })
        })
      if (mode === 'vertex') continue
      data.edges.forEach(({ curve, path }, edge) => {
        project(path[0], a)
        let best: Candidate | undefined
        for (let i = 1; i < path.length; i++) {
          project(path[i], b)
          const dx = b.x - a.x,
            dy = b.y - a.y
          const t = T.MathUtils.clamp(-(a.x * dx + a.y * dy) / (dx * dx + dy * dy || 1), 0, 1)
          const d = Math.hypot(a.x + t * dx, a.y + t * dy)
          if (d <= radius && (!best || best.d > d)) {
            const z = a.z + t * (b.z - a.z)
            // Reproject the snapped position. Works with both perspective and parallel views.
            const v = temp
              .set(((x + a.x + t * dx) * 2) / w - 1, 1 - ((y + a.y + t * dy) * 2) / h, z)
              .unproject(camera)
            if (inSection(v))
              best = {
                hit: { key, edge, curve, point: v.applyMatrix4(world.clone().invert()).toArray() },
                d,
                z,
              }
          }
          a.copy(b)
        }
        if (best) candidates.push(best)
      })
    }
    candidates.sort(
      (a, b) => a.d + (a.hit.edge != null ? 1.6 : 0) - (b.d + (b.hit.edge != null ? 1.6 : 0)) || a.z - b.z,
    )
    for (const { hit } of candidates.slice(0, 16)) {
      if (wire) return hit
      world = bodies.get(hit.key)!.solid.matrixWorld
      project(hit.point!, a)
      const blocker = cast(x + a.x, y + a.y)
      const distance = temp
        .fromArray(hit.point!)
        .applyMatrix4(world)
        .sub(ray.ray.origin)
        .dot(ray.ray.direction)
      if (!blocker || distance <= blocker.distance + 0.12) return hit
    }
    if (mode !== 'auto') return null
  }
  if (!main || main.faceIndex == null) return null
  const key = main.object.name,
    { data } = bodies.get(key)!
  const face = data.faces.findIndex((row) => row[0] > main.faceIndex!)
  if (face < 0) return null
  const point = main.object.worldToLocal(main.point.clone()).toArray()
  if (mode === 'solid') {
    const solid = data.faceSolid[face]
    return solid == null ? null : { key, solid, body: data.solids[solid], point }
  }
  return { key, point, face, surface: data.faces[face][1] }
}

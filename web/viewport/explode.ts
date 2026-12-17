/** Studio adaptation of EasyCAD's radial explode vectors and damped display translations.
 * Coaxial parts get different stations so concentric pieces do not move together. */
import * as T from 'three'
import type { Part, MeshData } from '../shared/types'

/** Each immediate child receives one translation, shared by all of its visible descendants. */
export function explodeOffsets(bodies: Map<string, { part: Part; data: MeshData }>, groups: string[][]) {
  const bounds = new T.Box3()
  const items = groups
    .map((keys) => {
      const box = new T.Box3()
      for (const key of keys) {
        const { part } = bodies.get(key)!
        box.expandByPoint(new T.Vector3(...part.lo))
        box.expandByPoint(new T.Vector3(...part.hi))
      }
      bounds.union(box)
      const p = box.getCenter(new T.Vector3())
      const size = box.getSize(new T.Vector3()).length()
      // A child's individual cylinder axis does not describe a whole subassembly.
      const cylinder =
        keys.length === 1
          ? bodies
              .get(keys[0])!
              .data.faces.map((f) => f[1])
              .filter((f) => f.axis)
              .sort((a, b) => (b.area || 0) - (a.area || 0))[0]
          : undefined
      const axis = cylinder?.axis ? new T.Vector3(...cylinder.axis) : null
      if (axis && (axis.z || axis.y || axis.x) < 0) axis.negate()
      return { key: keys[0], keys, p, size, axis }
    })
    .sort((a, b) => b.size - a.size)
  const center = bounds.getCenter(new T.Vector3())
  const diameter = bounds.getSize(new T.Vector3()).length()
  const result = new Map<string, T.Vector3>()
  if (items.length < 2) return []
  // With a pair, keep one member at the mounting position. Translating both
  // in opposite directions can bury the supporting member in its parent.
  if (items.length === 2 || items[0].size > 1.7 * items[1].size) result.set(items[0].key, new T.Vector3())
  for (const item of items) {
    if (result.has(item.key)) continue
    const { axis, p, size } = item
    const peers = axis
      ? items.filter((q) => {
          if (!q.axis || result.has(q.key) || Math.abs(axis.dot(q.axis)) < 0.995) return false
          const delta = q.p.clone().sub(p)
          return (
            delta.length() < Math.max(size, q.size) * 0.8 &&
            delta.cross(axis).length() < Math.min(size, q.size) * 0.05
          )
        })
      : []
    if (axis && peers.length > 1) {
      const step = Math.min(diameter * 0.24, Math.max(size * 0.93, diameter * 0.125))
      peers.sort((a, b) => a.p.dot(axis) - b.p.dot(axis) || b.size - a.size)
      peers.forEach((q, i) => {
        const slot = i - Math.floor(peers.length / 2)
        result.set(q.key, axis.clone().multiplyScalar(step * (slot >= 0 ? slot + 1 : slot)))
      })
    } else {
      const radial = p.clone().sub(items.length === 2 ? items[0].p : center)
      if (radial.lengthSq() < 1e-8) radial.copy(axis || new T.Vector3(0, 0, 1))
      result.set(item.key, radial.normalize().multiplyScalar(diameter * 0.36))
    }
  }
  return items.map(({ key, keys, p }) => ({ keys, start: p, offset: result.get(key)! }))
}

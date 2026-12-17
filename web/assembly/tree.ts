/** Resolve STEP occurrences by ID. Geometry and measurements continue to use leaf keys. */
import type { Hit, ModelNode, Report } from '../shared/types'

export type TreeItem = {
  key: string
  label: string
  color?: string
  path: string[]
  children: TreeItem[]
  leaves: string[]
}

export function indexTree({ parts, roots }: Report) {
  const byKey = new Map<string, TreeItem>()
  const geometry = new Map(parts.map((p) => [p.key, p]))
  function index(n: ModelNode, path: string[] = []): TreeItem {
    const children = n.children.map((child) => index(child, [...path, n.label || n.key]))
    const part = geometry.get(n.key)
    const item = {
      key: n.key,
      path,
      label: n.label || part?.label || n.key,
      color: part?.color,
      children,
      leaves: children.length ? children.flatMap((c) => c.leaves) : [n.key],
    }
    byKey.set(n.key, item)
    return item
  }
  const tree = roots.map((root) => index(root))
  // Only qualify repeated labels. Two different occurrences can have identical paths.
  const counts = new Map<string, number>()
  for (const part of parts) counts.set(part.label, (counts.get(part.label) ?? 0) + 1)
  const names = new Map<string, string>()
  const paths = new Set<string>()
  const duplicates = new Set<string>()
  for (const part of parts) {
    const node = byKey.get(part.key)
    const name =
      node && counts.get(part.label)! > 1
        ? [...node.path.slice(tree.length === 1 ? 1 : 0), part.label].join(' / ')
        : part.label
    if (paths.has(name)) duplicates.add(name)
    paths.add(name)
    names.set(part.key, name)
  }
  function partLabel(key: string) {
    const name = names.get(key) ?? byKey.get(key)?.label ?? key
    return duplicates.has(name) ? name + ' · ' + key : name
  }
  return { roots: tree, byKey, partLabel }
}

export function geometryPicks(nodes: Map<string, TreeItem>, picks: Hit[]): Hit[] {
  return picks.flatMap((hit) => {
    const node = nodes.get(hit.key)
    return node?.children.length ? node.leaves.map((key) => ({ key })) : [hit]
  })
}

export type ExplosionScope = { key: string; label: string; groups: string[][] }
export function explosionScope(
  nodes: Map<string, TreeItem>,
  selected: Hit[],
  hidden: string[],
): ExplosionScope | null {
  if (selected.length !== 1) return null
  const parent = nodes.get(selected[0].key)
  if (!parent || parent.children.length < 2) return null
  const invisible = new Set(hidden)
  const groups = parent.children
    .map((c) => c.leaves.filter((key) => !invisible.has(key)))
    .filter((group) => group.length)
  return groups.length >= 2 ? { key: parent.key, label: parent.label, groups } : null
}

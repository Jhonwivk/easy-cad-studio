import { useMemo, useRef, useState, type ReactNode } from 'react'
import { Boxes, ChevronDown, ChevronRight, ChevronsDownUp, ChevronsUpDown, Eye, EyeOff, Lock, Search, Unlock } from 'lucide-react'
import { Tool } from '../shared/Tool'
import type { TreeItem } from './tree'
import type { Hit, MeshData, Part } from '../shared/types'
import type { Assembly } from './assembly'
import { JointIcon } from './JointIcon'
import { renderPartThumbnailDataUrl } from './thumbnail'

export function ModelTree({
  roots,
  parts,
  assembly,
  getMesh,
  meshVersion,
  expanded,
  setExpanded,
  hidden,
  locked,
  onToggleLock,
  keys,
  select,
  hide,
  multi,
  setTree,
}: {
  roots: TreeItem[]
  parts: Part[]
  assembly?: Assembly | null
  getMesh?: (key: string) => MeshData | undefined
  meshVersion?: number
  expanded: Set<string>
  setExpanded: (next: Set<string>) => void
  hidden: string[]
  locked: string[]
  onToggleLock?: (key: string) => void
  keys: Set<string>
  select: (hit: Hit, extend: boolean) => void
  hide: (item: TreeItem) => void
  multi: boolean
  setTree: (open: boolean) => void
}) {
  const partByKey = new Map(parts.map((p) => [p.key, p]))
  const lockedSet = new Set(locked)
  const jointsByPart = useMemo(() => {
    const map = new Map<string, Assembly['joints']>()
    for (const joint of assembly?.joints || []) {
      for (const endpoint of [joint.a, joint.b]) {
        if (!endpoint) continue
        const list = map.get(endpoint)
        if (list) list.push(joint)
        else map.set(endpoint, [joint])
      }
    }
    return map
  }, [assembly])

  // Thumbnails render lazily for visible rows only; collapsed subassemblies cost nothing
  const thumbCache = useRef(new Map<string, string>())
  const thumbVersion = useRef<number | undefined>(undefined)
  if (thumbVersion.current !== meshVersion) {
    thumbVersion.current = meshVersion
    thumbCache.current = new Map()
  }
  const thumbFor = (key: string, label: string, color?: string) => {
    const hit = thumbCache.current.get(key)
    if (hit) return hit
    const part = partByKey.get(key) || { key, label, color: color || '#91a3b2' }
    const url = renderPartThumbnailDataUrl(part, getMesh?.(key))
    thumbCache.current.set(key, url)
    return url
  }

  const [query, setQuery] = useState('')
  const needle = query.trim().toLowerCase()
  const matches = useMemo(() => {
    if (!needle) return null
    const keep = new Set<string>()
    const walk = (node: TreeItem): boolean => {
      const self = node.label.toLowerCase().includes(needle) || node.key.toLowerCase().includes(needle)
      let child = false
      for (const c of node.children) if (walk(c)) child = true
      if (self || child) keep.add(node.key)
      return self || child
    }
    roots.forEach(walk)
    return keep
  }, [needle, roots])
  const branchKeys = useMemo(() => {
    const out: string[] = []
    const walk = (n: TreeItem) => {
      if (n.children.length) {
        out.push(n.key)
        n.children.forEach(walk)
      }
    }
    roots.forEach(walk)
    return out
  }, [roots])
  const allOpen = branchKeys.length > 0 && branchKeys.every((k) => expanded.has(k))
  const showTools = parts.length >= 8

  function row(node: TreeItem, depth = 0): ReactNode {
    const branch = node.children.length > 0
    const isMissing = node.key.startsWith('@missing-')
    const open = expanded.has(node.key) || !!matches
    const invisible = !isMissing && node.leaves.length > 0 && node.leaves.every((key) => hidden.includes(key))
    const isLocked = !branch && !isMissing && lockedSet.has(node.key)
    const meta = !branch ? partByKey.get(node.key) : undefined
    const isRef = meta?.role === 'reference'
    const partJoints = !branch ? jointsByPart.get(node.key) || [] : []
    if (matches && !matches.has(node.key)) return null
    const thumbUrl = !branch ? thumbFor(node.key, node.label, node.color) : ''
    return (
      <div
        key={node.key}
        role="treeitem"
        aria-label={node.label}
        aria-selected={keys.has(node.key)}
        aria-expanded={branch ? open : undefined}
        data-node={node.key}
      >
        <div
          className={
            'partrow ' +
            (keys.has(node.key) ? 'active ' : '') +
            (invisible ? 'hidden ' : '') +
            (isLocked ? 'locked' : '')
          }
          style={{ paddingLeft: depth * 14 }}
        >
          {branch ? (
            <button
              className="disclosure"
              title={(open ? '折叠' : '展开') + node.label}
              onClick={() => {
                const next = new Set(expanded)
                if (open) next.delete(node.key)
                else next.add(node.key)
                setExpanded(next)
              }}
            >
              {open ? <ChevronDown /> : <ChevronRight />}
            </button>
          ) : (
            <span className="disclosure" />
          )}
          <button
            className={branch ? 'part group-label' : 'part'}
            title={node.label}
            disabled={isMissing}
            style={isMissing ? { opacity: 0.72, color: '#f59e0b', cursor: 'default' } : undefined}
            onClick={(e) => {
              if (isMissing) return
              select({ key: node.key }, e.shiftKey || e.metaKey || e.ctrlKey)
              if (innerWidth < 920 && !multi && !branch) setTree(false)
            }}
          >
            {branch ? (
              <Boxes />
            ) : (
              <img
                className={'part-thumb' + (isRef ? ' reference' : '')}
                data-part-thumb={node.key}
                width={20}
                height={20}
                src={thumbUrl}
                alt=""
              />
            )}
            <span>{node.label}</span>
            {!branch && partJoints.length > 0 && (
              <span className="part-joints" title={partJoints.map((j) => j.label || j.kind).join(' · ')}>
                {partJoints.slice(0, 2).map((j, idx) => (
                  <JointIcon key={`${j.kind}-${idx}`} kind={j.kind} title={j.label || j.kind} />
                ))}
                {partJoints.length > 2 && (
                  <em className="part-joints-more" data-joint-more="">
                    +{partJoints.length - 2}
                  </em>
                )}
              </span>
            )}
            {branch && <small>{node.children.length}</small>}
          </button>
          {!isMissing && (
            <div className="partrow-actions">
              {!branch && onToggleLock && (
                <Tool
                  title={isLocked ? '取消锁定保护' : '锁定该件（后续修改禁止改动）'}
                  className={isLocked ? 'locked' : ''}
                  onClick={() => onToggleLock(node.key)}
                >
                  {isLocked ? <Lock /> : <Unlock />}
                </Tool>
              )}
              <Tool title={(invisible ? '显示' : '隐藏') + node.label} onClick={() => hide(node)}>
                {invisible ? <EyeOff /> : <Eye />}
              </Tool>
            </div>
          )}
        </div>
        {branch && open && <div role="group">{node.children.map((child) => row(child, depth + 1))}</div>}
      </div>
    )
  }

  return (
    <div role="tree" aria-label="模型树">
      {showTools && (
        <div className="tree-tools" style={{ display: 'flex', alignItems: 'center', gap: 4, padding: '2px 4px 6px' }}>
          <label
            style={{
              flex: 1,
              display: 'flex',
              alignItems: 'center',
              gap: 4,
              height: 24,
              padding: '0 6px',
              borderRadius: 5,
              background: 'var(--slot)',
              border: '1px solid var(--rule)',
            }}
          >
            <Search style={{ width: 12, height: 12, opacity: 0.6 }} />
            <input
              data-tree-search=""
              type="search"
              aria-label="搜索零件或子装配"
              placeholder="搜索零件或子装配…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ flex: 1, minWidth: 0, fontSize: 11, background: 'transparent', border: 0, outline: 'none', color: 'inherit' }}
            />
          </label>
          {branchKeys.length > 0 && (
            <Tool
              title={allOpen ? '全部折叠' : '全部展开'}
              onClick={() => setExpanded(allOpen ? new Set(roots.map((r) => r.key)) : new Set(branchKeys))}
            >
              {allOpen ? <ChevronsDownUp /> : <ChevronsUpDown />}
            </Tool>
          )}
        </div>
      )}
      {roots.map((root) => row(root))}
      {matches && matches.size === 0 && <p style={{ fontSize: 11, opacity: 0.7, padding: '4px 8px' }}>没有匹配的零件</p>}
    </div>
  )
}

import { useMemo, type ReactNode } from 'react'
import { Boxes, ChevronDown, ChevronRight, Eye, EyeOff, Lock, Unlock } from 'lucide-react'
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

  const thumbs = useMemo(() => {
    void meshVersion
    const map = new Map<string, string>()
    for (const part of parts) {
      map.set(part.key, renderPartThumbnailDataUrl(part, getMesh?.(part.key)))
    }
    return map
  }, [parts, getMesh, meshVersion])

  function row(node: TreeItem, depth = 0): ReactNode {
    const branch = node.children.length > 0
    const isMissing = node.key.startsWith('@missing-')
    const open = expanded.has(node.key)
    const invisible = !isMissing && node.leaves.length > 0 && node.leaves.every((key) => hidden.includes(key))
    const isLocked = !branch && !isMissing && lockedSet.has(node.key)
    const meta = !branch ? partByKey.get(node.key) : undefined
    const isRef = meta?.role === 'reference'
    const partJoints = !branch ? jointsByPart.get(node.key) || [] : []
    const thumbUrl = !branch
      ? (thumbs.get(node.key) ??
        renderPartThumbnailDataUrl(
          { key: node.key, label: node.label, color: node.color || '#91a3b2' },
          getMesh?.(node.key),
        ))
      : ''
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
                {partJoints.map((j, idx) => (
                  <JointIcon key={`${j.kind}-${idx}`} kind={j.kind} title={j.label || j.kind} />
                ))}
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
      {roots.map((root) => row(root))}
    </div>
  )
}

import type { ReactNode } from 'react'
import { Boxes, ChevronDown, ChevronRight, Eye, EyeOff, Lock, Unlock } from 'lucide-react'
import { Tool } from '../shared/Tool'
import type { TreeItem } from './tree'
import type { Hit, Part } from '../shared/types'

export function ModelTree({
  roots,
  parts,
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

  function row(node: TreeItem, depth = 0): ReactNode {
    const branch = node.children.length > 0
    const open = expanded.has(node.key)
    const invisible = node.leaves.every((key) => hidden.includes(key))
    const isLocked = !branch && lockedSet.has(node.key)
    const meta = !branch ? partByKey.get(node.key) : undefined
    const isRef = meta?.role === 'reference'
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
            onClick={(e) => {
              select({ key: node.key }, e.shiftKey || e.metaKey || e.ctrlKey)
              if (innerWidth < 920 && !multi && !branch) setTree(false)
            }}
          >
            {branch ? (
              <Boxes />
            ) : (
              <span
                className={'part-swatch' + (isRef ? ' reference' : '')}
                style={{ backgroundColor: node.color || '#64748b' }}
              />
            )}
            <span>{node.label}</span>
            {branch && <small>{node.children.length}</small>}
          </button>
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

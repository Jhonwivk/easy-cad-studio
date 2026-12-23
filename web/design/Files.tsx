import { useState } from 'react'
import { FilePlus2, FolderOpen, Box, Download, History, Check, Pencil, RefreshCw, X } from 'lucide-react'
import type { SessionControl } from './session'

export function Files({
  visibleId,
  reviewing,
  session,
  open,
  reimport,
  close,
}: {
  visibleId: string
  reviewing: boolean
  session: SessionControl
  open: () => void
  reimport?: () => void
  close: () => void
}) {
  const { state, busy, pending, act, head } = session
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draftTitle, setDraftTitle] = useState('')
  const [renameError, setRenameError] = useState('')
  const [saving, setSaving] = useState(false)

  if (!state) return null
  const { project, projects, active } = state
  const action = (route: string, options?: Record<string, unknown>) => {
    close()
    void act(route, options)
  }

  const startRename = (id: string, currentName: string) => {
    setEditingId(id)
    setDraftTitle(currentName)
    setRenameError('')
  }

  const cancelRename = () => {
    setEditingId(null)
    setDraftTitle('')
    setRenameError('')
  }

  const saveRename = async (id: string) => {
    const clean = draftTitle.trim()
    if (!clean) {
      setRenameError('工程名称不能为空')
      return
    }
    if (clean.length > 70) {
      setRenameError('工程名称不能超过 70 个字符')
      return
    }
    setSaving(true)
    setRenameError('')
    try {
      const ok = await act('rename', { project: id, title: clean })
      if (ok) {
        setEditingId(null)
        setDraftTitle('')
      } else {
        setRenameError('重命名失败，请检查名称')
      }
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="popover file-menu">
      <button type="button" disabled={busy} onClick={() => action('new')}>
        <FilePlus2 />
        新建设计
      </button>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          close()
          open()
        }}
      >
        <FolderOpen />
        打开 STEP 文件 / 装配包
      </button>
      {visibleId && reimport && (
        <button
          type="button"
          data-reimport-step=""
          disabled={busy}
          onClick={() => {
            close()
            reimport()
          }}
        >
          <RefreshCw />
          导入新版 STEP（换版对账）
        </button>
      )}
      <button type="button" disabled={busy} onClick={() => action('view/example')}>
        <Box />
        打开示例
      </button>
      {visibleId && !busy && (
        <a download href={'/geometry/' + visibleId + '/model.step'} onClick={close}>
          <Download />
          {reviewing ? '导出上一稿 STEP' : '导出当前 STEP'}
        </a>
      )}
      {project.versions.length > 1 && !project.draft && (
        <>
          <small>
            <History />
            已采用版本
          </small>
          {[...project.versions].reverse().map((v, i) => (
            <button
              type="button"
              key={v.id}
              disabled={busy || v.id === head}
              onClick={() => action('restore', { version: v.id })}
            >
              <span>
                V{project.versions.length - i} · {v.name}
              </span>
              {v.id === head && <Check />}
            </button>
          ))}
        </>
      )}
      <small>我的设计</small>
      {[...projects].reverse().map((p) =>
        editingId === p.id ? (
          <div key={p.id} className="file-rename-group">
            <div className="file-rename-row">
              <input
                type="text"
                className="file-rename-input"
                aria-label="设计名称"
                maxLength={70}
                autoFocus
                disabled={saving}
                value={draftTitle}
                onChange={(e) => {
                  setDraftTitle(e.target.value)
                  if (renameError) setRenameError('')
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    void saveRename(p.id)
                  } else if (e.key === 'Escape') {
                    e.preventDefault()
                    e.stopPropagation()
                    cancelRename()
                  }
                }}
              />
              <button
                type="button"
                className="file-rename-btn"
                title="保存名称"
                aria-label="保存名称"
                disabled={saving}
                onClick={() => void saveRename(p.id)}
              >
                <Check />
              </button>
              <button
                type="button"
                className="file-rename-btn"
                title="取消重命名"
                aria-label="取消重命名"
                disabled={saving}
                onClick={cancelRename}
              >
                <X />
              </button>
            </div>
            {renameError && (
              <div className="file-rename-error" role="alert">
                {renameError}
              </div>
            )}
          </div>
        ) : (
          <div key={p.id} className="file-project-row">
            <button
              type="button"
              className="file-project-switch"
              disabled={busy || p.id === active}
              onClick={() => action('switch', { project: p.id })}
            >
              <span>{p.name}</span>
              {p.id === active && <Check />}
            </button>
            <button
              type="button"
              className="file-project-edit"
              title="重命名设计"
              aria-label={`重命名 ${p.name}`}
              disabled={Boolean(pending) || saving}
              onClick={() => startRename(p.id, p.name)}
            >
              <Pencil />
            </button>
          </div>
        ),
      )}
    </div>
  )
}

import { FilePlus2, FolderOpen, Box, Download, History, Check } from 'lucide-react'
import type { SessionControl } from './session'
export function Files({
  visibleId,
  reviewing,
  session,
  open,
  close,
}: {
  visibleId: string
  reviewing: boolean
  session: SessionControl
  open: () => void
  close: () => void
}) {
  const { state, busy, act, head } = session
  if (!state) return null
  const { project, projects, active } = state
  const action = (route: string, options?: Record<string, unknown>) => {
    close()
    void act(route, options)
  }
  return (
    <div className="popover file-menu">
      <button disabled={busy} onClick={() => action('new')}>
        <FilePlus2 />
        新建设计
      </button>
      <button
        disabled={busy}
        onClick={() => {
          close()
          open()
        }}
      >
        <FolderOpen />
        打开 STEP 文件
      </button>
      <button disabled={busy} onClick={() => action('view/example')}>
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
      {[...projects].reverse().map((p) => (
        <button
          key={p.id}
          disabled={busy || p.id === active}
          onClick={() => action('switch', { project: p.id })}
        >
          <span>{p.name}</span>
          {p.id === active && <Check />}
        </button>
      ))}
    </div>
  )
}

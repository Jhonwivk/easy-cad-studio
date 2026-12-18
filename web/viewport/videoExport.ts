import type { EvolutionStep } from '../design/session'

export const EVOLUTION_SPEEDS = [0.5, 1, 2] as const
export type EvolutionSpeed = (typeof EVOLUTION_SPEEDS)[number]

export type VideoFormat = 'mp4' | 'webm'

export type EvolutionExportPayload = {
  project: string
  format: VideoFormat
  fps: number
  hold_sec: number
  width: number
  height: number
  frames?: string[]
  step_titles: string[]
}

export type ExportRenderResult = {
  blob: Blob
  dataUrl: string
  filename: string
}

export function nextPlaybackIndex(
  currentIndex: number,
  total: number,
  direction: 1 | -1 = 1,
  loop = true,
): number {
  if (total <= 0) return 0
  const safeCurrent = Math.max(0, Math.min(total - 1, Math.trunc(currentIndex)))
  const raw = safeCurrent + direction
  if (loop) return ((raw % total) + total) % total
  return Math.max(0, Math.min(total - 1, raw))
}

export function playbackIntervalMs(speed: number, baseMs = 1400): number {
  const safeSpeed = Number.isFinite(speed) && speed > 0 ? speed : 1
  return Math.max(250, Math.round(baseMs / safeSpeed))
}

export function buildEvolutionExportPayload({
  project,
  steps,
  frames,
  format = 'mp4',
  fps = 24,
  holdSec = 1.0,
  width = 1280,
  height = 720,
}: {
  project: string
  steps: EvolutionStep[]
  frames?: string[]
  format?: VideoFormat
  fps?: number
  holdSec?: number
  width?: number
  height?: number
}): EvolutionExportPayload {
  const payload: EvolutionExportPayload = {
    project,
    format,
    fps,
    hold_sec: holdSec,
    width,
    height,
    step_titles: steps.map((s) => s.title || s.revision),
  }
  if (frames && frames.length > 0) {
    payload.frames = frames
  }
  return payload
}

function triggerBrowserDownload(blob: Blob, filename: string) {
  if (typeof document === 'undefined' || typeof URL === 'undefined') return
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export async function captureEvolutionFramesAndExport({
  project,
  steps,
  selectRevision,
  waitForRevision,
  exportRenderImage,
  format = 'mp4',
  fps = 24,
  holdSec = 1.0,
  width = 1280,
  height = 720,
  dark = true,
  onProgress,
  fetchImpl = fetch,
  onDownload = triggerBrowserDownload,
}: {
  project: string
  steps: EvolutionStep[]
  selectRevision: (revision: string) => void | Promise<void>
  waitForRevision: (revision: string) => Promise<void>
  exportRenderImage: (options?: { width?: number; height?: number; dark?: boolean }) => Promise<ExportRenderResult>
  format?: VideoFormat
  fps?: number
  holdSec?: number
  width?: number
  height?: number
  dark?: boolean
  onProgress?: (current: number, total: number) => void
  fetchImpl?: typeof fetch
  onDownload?: (blob: Blob, filename: string) => void
}): Promise<{ blob: Blob; filename: string; frameCount: number }> {
  if (!steps.length) {
    throw new Error('当前工程没有可导出的演化步骤')
  }

  const frames: string[] = []
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    onProgress?.(i + 1, steps.length)
    await selectRevision(step.revision)
    await waitForRevision(step.revision)
    const rendered = await exportRenderImage({ width, height, dark })
    if (rendered?.dataUrl) {
      frames.push(rendered.dataUrl)
    }
  }

  const payload = buildEvolutionExportPayload({
    project,
    steps,
    frames,
    format,
    fps,
    holdSec,
    width,
    height,
  })

  const res = await fetchImpl('/api/projects/export_video', {
    method: 'POST',
    headers: {
      'X-EasyCAD': '1',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })

  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : '导出视频失败，请稍后重试'
    throw new Error(detail)
  }

  const blob = await res.blob()
  const filename = `EasyCAD-evolution.${format}`
  onDownload(blob, filename)
  return { blob, filename, frameCount: frames.length }
}

import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import ts from 'typescript'
import React from 'react'
import * as jsxRuntime from 'react/jsx-runtime'
import * as lucide from 'lucide-react'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  EVOLUTION_SPEEDS,
  buildEvolutionExportPayload,
  captureEvolutionFramesAndExport,
  nextPlaybackIndex,
  playbackIntervalMs,
} from '../../web/viewport/videoExport.ts'

const sampleSteps = [
  {
    id: 'evo-1-rev1',
    seq: 1,
    revision: 'rev1',
    title: '初始导入',
    kind: 'import',
    parts_count: 1,
    labels: ['底座'],
    timestamp: 1000,
  },
  {
    id: 'evo-2-rev2',
    seq: 2,
    revision: 'rev2',
    title: '参数调整',
    kind: 'build',
    parts_count: 2,
    labels: ['底座', '凸台'],
    timestamp: 1010,
  },
  {
    id: 'evo-3-rev3',
    seq: 3,
    revision: 'rev3',
    title: '最终候选',
    kind: 'candidate',
    parts_count: 2,
    labels: ['底座', '凸台'],
    timestamp: 1020,
  },
]

async function loadEvolutionPlayer() {
  const srcPath = path.resolve('web/design/EvolutionPlayer.tsx')
  const source = await fs.readFile(srcPath, 'utf8')
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      esModuleInterop: true,
    },
    fileName: srcPath,
  })
  const mod = { exports: {} }
  const nodeRequire = createRequire(import.meta.url)
  const deps = {
    react: React,
    'react/jsx-runtime': jsxRuntime,
    'lucide-react': lucide,
  }
  const req = (id) => (id in deps ? deps[id] : nodeRequire(id))
  const fn = new Function('exports', 'require', 'module', '__filename', '__dirname', outputText)
  fn(mod.exports, req, mod, srcPath, path.dirname(srcPath))
  return mod.exports.EvolutionPlayer
}

test('nextPlaybackIndex and playbackIntervalMs progress deterministically across steps', () => {
  assert.deepEqual(EVOLUTION_SPEEDS, [0.5, 1, 2])
  assert.equal(nextPlaybackIndex(0, 3, 1), 1)
  assert.equal(nextPlaybackIndex(1, 3, 1), 2)
  assert.equal(nextPlaybackIndex(2, 3, 1, true), 0)
  assert.equal(nextPlaybackIndex(2, 3, 1, false), 2)
  assert.equal(nextPlaybackIndex(0, 3, -1, true), 2)
  assert.equal(nextPlaybackIndex(0, 3, -1, false), 0)
  assert.equal(nextPlaybackIndex(0, 0, 1), 0)

  assert.equal(playbackIntervalMs(0.5, 1400), 2800)
  assert.equal(playbackIntervalMs(1, 1400), 1400)
  assert.equal(playbackIntervalMs(2, 1400), 700)
})

test('buildEvolutionExportPayload builds contract-compliant video export JSON', () => {
  const withoutFrames = buildEvolutionExportPayload({
    project: 'proj-1',
    steps: sampleSteps,
  })
  assert.deepEqual(withoutFrames, {
    project: 'proj-1',
    format: 'mp4',
    fps: 24,
    hold_sec: 1.0,
    width: 1280,
    height: 720,
    step_titles: ['初始导入', '参数调整', '最终候选'],
  })
  assert.equal('frames' in withoutFrames, false)

  const withFrames = buildEvolutionExportPayload({
    project: 'proj-1',
    steps: sampleSteps,
    frames: ['data:image/png;base64,AAA', 'data:image/png;base64,BBB'],
    format: 'webm',
    fps: 30,
    holdSec: 0.8,
    width: 960,
    height: 540,
  })
  assert.equal(withFrames.format, 'webm')
  assert.equal(withFrames.fps, 30)
  assert.equal(withFrames.hold_sec, 0.8)
  assert.deepEqual(withFrames.frames, ['data:image/png;base64,AAA', 'data:image/png;base64,BBB'])
})

test('captureEvolutionFramesAndExport visits every step in order and posts frames to backend', async () => {
  const visited = []
  const progressLog = []
  const downloaded = []
  let posted = null

  const out = await captureEvolutionFramesAndExport({
    project: 'proj-1',
    steps: sampleSteps,
    selectRevision: async (rev) => {
      visited.push('select:' + rev)
    },
    waitForRevision: async (rev) => {
      visited.push('wait:' + rev)
    },
    exportRenderImage: async () => ({
      blob: new Blob(['png']),
      dataUrl: `data:image/png;base64,FRAME_${visited.length}`,
      filename: 'shot.png',
    }),
    onProgress: (cur, total) => progressLog.push([cur, total]),
    fetchImpl: async (url, init) => {
      posted = { url, init }
      return new Response(new Blob(['fake-mp4-bytes'], { type: 'video/mp4' }), { status: 200 })
    },
    onDownload: (blob, filename) => downloaded.push({ size: blob.size, filename }),
  })

  assert.deepEqual(visited, [
    'select:rev1',
    'wait:rev1',
    'select:rev2',
    'wait:rev2',
    'select:rev3',
    'wait:rev3',
  ])
  assert.deepEqual(progressLog, [
    [1, 3],
    [2, 3],
    [3, 3],
  ])
  assert.equal(posted.url, '/api/projects/export_video')
  assert.equal(posted.init.method, 'POST')
  assert.equal(posted.init.headers['X-EasyCAD'], '1')
  const parsedBody = JSON.parse(posted.init.body)
  assert.equal(parsedBody.frames.length, 3)
  assert.deepEqual(parsedBody.step_titles, ['初始导入', '参数调整', '最终候选'])
  assert.equal(out.frameCount, 3)
  assert.equal(out.filename, 'EasyCAD-evolution.mp4')
  assert.deepEqual(downloaded, [{ size: 14, filename: 'EasyCAD-evolution.mp4' }])

  await assert.rejects(
    () =>
      captureEvolutionFramesAndExport({
        project: 'proj-1',
        steps: sampleSteps,
        selectRevision: async () => {},
        waitForRevision: async () => {},
        exportRenderImage: async () => ({ blob: new Blob(), dataUrl: 'data:image/png;base64,AA', filename: 'a.png' }),
        fetchImpl: async () =>
          new Response(JSON.stringify({ detail: '当前工程没有可导出的几何' }), {
            status: 422,
            headers: { 'Content-Type': 'application/json' },
          }),
      }),
    /当前工程没有可导出的几何/,
  )
})

test('EvolutionPlayer renders step counter, title, controls, scrubber dots, export and exit buttons', async () => {
  const EvolutionPlayer = await loadEvolutionPlayer()
  const noop = () => {}

  const html = renderToStaticMarkup(
    React.createElement(EvolutionPlayer, {
      steps: sampleSteps,
      activeIndex: 1,
      playing: false,
      speed: 1,
      exporting: false,
      onSelectIndex: noop,
      onSelectRevision: noop,
      onTogglePlay: noop,
      onChangeSpeed: noop,
      onExportVideo: noop,
      onExit: noop,
    }),
  )

  assert.match(html, /data-evolution-player=""/)
  assert.match(html, /2 \/ 3/)
  assert.match(html, /参数调整/)
  assert.match(html, /data-evo-kind="build"/)
  assert.match(html, />建模</)
  assert.match(html, /aria-label="播放演化"/)
  assert.match(html, /aria-label="上一步"/)
  assert.match(html, /aria-label="下一步"/)
  assert.match(html, /0\.5x/)
  assert.match(html, /1x/)
  assert.match(html, /2x/)
  assert.match(html, /data-evo-dot="0"/)
  assert.match(
    html,
    /(?:aria-selected="true"[^>]*data-evo-dot="1"|data-evo-dot="1"[^>]*aria-selected="true")/,
  )
  assert.match(html, /data-evo-dot="2"/)
  assert.match(html, /导出视频/)
  assert.match(html, /退出回放/)

  const playingExportHtml = renderToStaticMarkup(
    React.createElement(EvolutionPlayer, {
      steps: sampleSteps,
      activeIndex: 2,
      playing: true,
      speed: 2,
      exporting: true,
      exportProgress: { current: 2, total: 3 },
      onSelectIndex: noop,
      onTogglePlay: noop,
      onChangeSpeed: noop,
      onExportVideo: noop,
      onExit: noop,
    }),
  )
  assert.match(playingExportHtml, /3 \/ 3/)
  assert.match(playingExportHtml, /aria-label="暂停回放"/)
  assert.match(playingExportHtml, /导出中 2\/3/)
})

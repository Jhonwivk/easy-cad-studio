import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { registerHooks } from 'node:module'
import ts from 'typescript'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(__dirname, '../..')

function resolveWithExts(specifier, parentURL) {
  if (!specifier.startsWith('.') && !specifier.startsWith('/')) return null
  const baseDir = parentURL ? path.dirname(fileURLToPath(parentURL)) : ROOT
  const rawPath = path.resolve(baseDir, specifier)
  const candidates = [
    rawPath,
    `${rawPath}.tsx`,
    `${rawPath}.ts`,
    `${rawPath}.jsx`,
    `${rawPath}.js`,
    path.join(rawPath, 'index.tsx'),
    path.join(rawPath, 'index.ts'),
  ]
  for (const cand of candidates) {
    if (fs.existsSync(cand) && fs.statSync(cand).isFile()) {
      return pathToFileURL(cand).href
    }
  }
  return null
}

registerHooks({
  resolve(specifier, context, nextResolve) {
    const resolved = resolveWithExts(specifier, context.parentURL)
    if (resolved) return { url: resolved, shortCircuit: true }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    if (url.endsWith('.css')) {
      return { format: 'module', shortCircuit: true, source: 'export default {}' }
    }
    if ((url.endsWith('.tsx') || url.endsWith('.ts')) && url.startsWith(pathToFileURL(ROOT).href)) {
      const filePath = fileURLToPath(url)
      const source = fs.readFileSync(filePath, 'utf8')
      const out = ts.transpileModule(source, {
        fileName: filePath,
        compilerOptions: {
          module: ts.ModuleKind.ESNext,
          target: ts.ScriptTarget.ES2022,
          jsx: ts.JsxEmit.ReactJSX,
          moduleResolution: ts.ModuleResolutionKind.Bundler,
          esModuleInterop: true,
        },
      })
      return { format: 'module', shortCircuit: true, source: out.outputText }
    }
    return nextLoad(url, context)
  },
})

const { ThinkingBlock, ThinkingStream } = await import(
  pathToFileURL(path.join(ROOT, 'web/design/ThinkingBlock.tsx')).href
)
const { MemoryPanel, MemoryProposalList } = await import(
  pathToFileURL(path.join(ROOT, 'web/design/MemoryPanel.tsx')).href
)
const { DesignPanel } = await import(
  pathToFileURL(path.join(ROOT, 'web/design/DesignPanel.tsx')).href
)

test('ThinkingStream renders all 3+ thinking entries in chronological order without overwriting', () => {
  const entries = [
    {
      id: 't0-think-1',
      seq: 1,
      title: '分析约束',
      text: '第一步：核对基座与法兰定位基准',
      active: false,
      duration_ms: 420,
    },
    {
      id: 't0-think-2',
      seq: 2,
      title: '构建特征',
      text: '第二步：计算沉头孔边距并避免薄壁穿透',
      active: false,
      duration_ms: 850,
    },
    {
      id: 't1-think-1',
      seq: 3,
      title: '补充转向',
      text: '第三步：根据补充要求把倒角收紧到 1.2mm',
      active: true,
    },
  ]

  const html = renderToStaticMarkup(
    React.createElement(ThinkingStream, { entries, hasReply: false }),
  )

  assert.ok(html.includes('data-thinking-count="3"'))
  assert.ok(html.includes('1/3'))
  assert.ok(html.includes('2/3'))
  assert.ok(html.includes('3/3'))

  const i1 = html.indexOf('第一步：核对基座与法兰定位基准')
  const i2 = html.indexOf('第二步：计算沉头孔边距并避免薄壁穿透')
  const i3 = html.indexOf('第三步：根据补充要求把倒角收紧到 1.2mm')
  assert.ok(i1 !== -1 && i2 !== -1 && i3 !== -1, 'all 3 thinking entries must be present')
  assert.ok(i1 < i2 && i2 < i3, 'entries must stay in chronological order')
  assert.ok(html.includes('think-box active open'), 'active entry should auto-open with active state')
  assert.ok(html.includes('think-spin'), 'active entry should render active spinner')
})

test('ThinkingStream falls back to legacy thinking string and ThinkingBlock remains compatible', () => {
  const legacyHtml = renderToStaticMarkup(
    React.createElement(ThinkingStream, {
      fallbackText: '单段旧版思考内容',
      fallbackDurationMs: 1200,
      hasReply: true,
    }),
  )
  assert.ok(legacyHtml.includes('data-thinking-count="1"'))
  assert.ok(legacyHtml.includes('单段旧版思考内容'))
  assert.ok(!legacyHtml.includes('1/1'))

  const blockHtml = renderToStaticMarkup(
    React.createElement(ThinkingBlock, {
      text: '独立思考卡片',
      active: true,
      hasReply: false,
      durationMs: 600,
    }),
  )
  assert.ok(blockHtml.includes('独立思考卡片'))
  assert.ok(blockHtml.includes('正在思考'))
})

test('MemoryProposalList renders confirm/dismiss controls and status badges', () => {
  const proposals = [
    {
      id: 'p-pending',
      title: '薄壁圆角安全比例',
      problem: '圆角半径大于边长一半会导致 OCCT 失败',
      solution: '将圆角半径限制在相邻最小边长的 40% 以内',
      tags: ['fillet', '稳健性'],
      status: 'pending',
    },
    {
      id: 'p-confirmed',
      title: '已采纳规范',
      problem: '旧问题',
      solution: '已确认做法',
      tags: ['confirmed'],
      status: 'confirmed',
      memory_id: 'mem-1',
    },
    {
      id: 'p-dismissed',
      title: '已忽略建议',
      problem: '一次性问题',
      solution: '不保存',
      tags: [],
      status: 'dismissed',
    },
  ]

  const html = renderToStaticMarkup(
    React.createElement(MemoryProposalList, {
      proposals,
      interactive: true,
      onConfirm: () => {},
      onDismiss: () => {},
    }),
  )

  assert.ok(html.includes('薄壁圆角安全比例'))
  assert.ok(html.includes('确认保存记忆'))
  assert.ok(html.includes('暂不保存'))
  assert.ok(html.includes('已保存记忆'))
  assert.ok(html.includes('fillet'))
  assert.ok(html.includes('已忽略建议'))

  const liveJobHtml = renderToStaticMarkup(
    React.createElement(MemoryProposalList, {
      proposals: [proposals[0]],
      interactive: false,
    }),
  )
  assert.ok(liveJobHtml.includes('本轮生成完成后可确认保存'))
  assert.ok(!liveJobHtml.includes('确认保存记忆'))
})

test('MemoryPanel renders drawer list, search bar, and delete controls when open', () => {
  const closedHtml = renderToStaticMarkup(
    React.createElement(MemoryPanel, {
      open: false,
      onClose: () => {},
      memories: [],
      onDelete: () => {},
    }),
  )
  assert.equal(closedHtml, '')

  const openHtml = renderToStaticMarkup(
    React.createElement(MemoryPanel, {
      open: true,
      onClose: () => {},
      memories: [
        {
          id: 'm1',
          title: '扫掠截面法向对齐',
          problem: '未对齐路径切线时出现自交',
          solution: 'Plane(origin=path @ 0, z_dir=path % 0)',
          tags: ['sweep', '法向'],
          project_name: '导管支架',
          created_at: 1700000000,
          updated_at: 1700000000,
        },
      ],
      onDelete: () => {},
    }),
  )
  assert.ok(openHtml.includes('建模经验记忆'))
  assert.ok(openHtml.includes('搜索问题、方案或标签'))
  assert.ok(openHtml.includes('扫掠截面法向对齐'))
  assert.ok(openHtml.includes('来自 导管支架'))
  assert.ok(openHtml.includes('删除记忆：扫掠截面法向对齐'))
})

test('DesignPanel integrates ThinkingStream, proposal cards, and memory drawer trigger', () => {
  const session = {
    busy: false,
    running: false,
    pending: false,
    head: 'rev-1',
    act: async () => true,
    state: {
      active: 'proj-1',
      connected: true,
      engine: 'codex',
      engines: ['codex'],
      projects: [{ id: 'proj-1', name: '测试工程' }],
      memories: [
        {
          id: 'mem-1',
          title: '孔距留边',
          problem: '孔靠边过近破裂',
          solution: '留边 >= 1.5x 壁厚',
          tags: ['孔距'],
          created_at: 1,
          updated_at: 1,
        },
      ],
      model: { id: 'rev-1', name: '测试工程', parts: [], roots: [], complete: true },
      project: {
        brief: '',
        locked: [],
        current: 'rev-1',
        versions: [{ id: 'rev-1', name: 'v1' }],
        draft: null,
        messages: [
          { role: 'user', text: '生成支架' },
          {
            role: 'ai',
            text: '已完成建模。',
            version: 'rev-1',
            thinking_entries: [
              { id: 'e1', seq: 1, text: '先检查底板包络', active: false, duration_ms: 300 },
              { id: 'e2', seq: 2, text: '再确定加强筋位置', active: false, duration_ms: 400 },
            ],
            memory_proposals: [
              {
                id: 'prop-1',
                title: '加强筋根部倒角经验',
                problem: '尖角集中应力',
                solution: '根部增加 R2 圆角',
                tags: ['加强筋'],
                status: 'pending',
              },
            ],
          },
        ],
      },
      job: {
        id: 'job-1',
        changing: false,
        status: '正在核验几何',
        note: '',
        thinking_entries: [
          { id: 'j1', seq: 1, text: '正在执行步骤一检查', active: false, duration_ms: 200 },
          { id: 'j2', seq: 2, text: '正在执行步骤二复核', active: true },
        ],
      },
    },
  }

  const html = renderToStaticMarkup(
    React.createElement(DesignPanel, {
      displayedId: 'rev-1',
      canSend: true,
      reviewing: false,
      switchView: () => {},
      choosePart: () => {},
      clearIssue: () => {},
      relation: '',
      clearRelation: () => {},
      session,
      picks: [],
      label: (h) => h.key,
      drop: () => {},
      close: () => {},
      send: async () => true,
      ready: true,
    }),
  )

  assert.ok(html.includes('memory-trigger'))
  assert.ok(html.includes('记忆'))
  assert.ok(html.includes('先检查底板包络'))
  assert.ok(html.includes('再确定加强筋位置'))
  assert.ok(html.includes('加强筋根部倒角经验'))
  assert.ok(html.includes('确认保存记忆'))
  assert.ok(html.includes('暂不保存'))
  assert.ok(html.includes('正在执行步骤一检查'))
  assert.ok(html.includes('正在执行步骤二复核'))
})

test('ThinkingStream aggregates consecutive grouped entries (×N) and renders inline view thumbnails', () => {
  const entries = [
    {
      id: 'g-1',
      seq: 1,
      title: '查阅建模工程指南',
      text: 'skeleton · 模块化工程组织',
      active: false,
      group_key: 'guidance',
      duration_ms: 120,
    },
    {
      id: 'g-2',
      seq: 2,
      title: '查阅建模工程指南',
      text: 'mates · Mate Connector 装配',
      active: false,
      group_key: 'guidance',
      duration_ms: 80,
    },
    {
      id: 'v-1',
      seq: 3,
      title: '视觉检查模型视图',
      text: 'iso / front · 聚焦 knuckle',
      active: false,
      group_key: 'render',
      images: [{ url: '/geometry/rev1/view-focus.png', caption: 'iso / front · 聚焦 knuckle' }],
    },
  ]

  const html = renderToStaticMarkup(
    React.createElement(ThinkingStream, { entries, hasReply: true }),
  )

  assert.ok(html.includes('data-thinking-count="2"'), '2 consecutive guidance entries should collapse into 1')
  assert.ok(html.includes('×2'), 'collapsed guidance card should display ×2 badge')
  assert.ok(html.includes('/geometry/rev1/view-focus.png'), 'inline verification thumbnail must render')
  assert.ok(html.includes('think-thumb'), 'thumbnail image class must be present')
})

test('ThinkingStream merges consecutive active grouped code-writing entries into a single live ×N row', () => {
  const entries = [
    {
      id: 'c-1',
      seq: 1,
      title: '编写建模脚本',
      text: 'skeleton.py',
      active: false,
      group_key: 'code',
      duration_ms: 300,
    },
    {
      id: 'c-2',
      seq: 2,
      title: '编写建模脚本',
      text: 'parts/base.py',
      active: true,
      group_key: 'code',
    },
  ]

  const html = renderToStaticMarkup(
    React.createElement(ThinkingStream, { entries, hasReply: false }),
  )

  assert.ok(html.includes('data-thinking-count="1"'), 'active tail entry in same group should merge into 1 live card')
  assert.ok(html.includes('×2'), 'merged live code-writing card should show ×2 badge')
  assert.ok(html.includes('think-box active open'), 'merged card should stay active and auto-open while writing')
  assert.ok(html.includes('parts/base.py'), 'latest filename must be visible')
})

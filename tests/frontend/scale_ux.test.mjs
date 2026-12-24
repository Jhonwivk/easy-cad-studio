import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import ts from 'typescript'
import React from 'react'
import * as jsxRuntime from 'react/jsx-runtime'
import { renderToStaticMarkup } from 'react-dom/server'
import * as lucide from 'lucide-react'
import * as dmuTypes from '../../web/assembly/dmuTypes.ts'
import * as checkResults from '../../web/checks/results.ts'

async function loadTsx(relPath, extraDeps = {}) {
  const filePath = path.resolve(relPath)
  const source = await readFile(filePath, 'utf8')
  const { outputText } = ts.transpileModule(source, {
    fileName: filePath,
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
      esModuleInterop: true,
    },
  })
  const mod = { exports: {} }
  const req = (spec) => {
    if (spec === 'react') return React
    if (spec === 'react/jsx-runtime') return jsxRuntime
    if (spec === 'lucide-react') return lucide
    if (spec.endsWith('.css')) return {}
    if (spec in extraDeps) return extraDeps[spec]
    throw new Error(`Unexpected require in test: ${spec}`)
  }
  new Function('exports', 'require', 'module', outputText)(mod.exports, req, mod)
  return mod.exports
}

test('transformMeshData applies rigid 4x4 rotation and translation to vertices, faces, edges, and solids', async () => {
  // Load only the pure transformMeshData function from viewport.ts without DOM/WebGL imports
  const src = await readFile(path.resolve('web/viewport/viewport.ts'), 'utf8')
  const start = src.indexOf('export function transformMeshData(')
  const end = src.indexOf('\nconst solidEdges =', start)
  const slice = src.slice(start, end)
  const { outputText } = ts.transpileModule(slice, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  })
  const mod = { exports: {} }
  new Function('exports', outputText)(mod.exports)

  const base = {
    vertices: [1, 0, 0, 0, 2, 0],
    triangles: [0, 1, 0],
    nodes: [[1, 0, 0]],
    edges: [{ path: [[0, 0, 0], [1, 0, 0]], curve: { type: 'LINE', start: [0, 0, 0], end: [1, 0, 0], axis: [1, 0, 0] } }],
    faces: [[1, { type: 'PLANE', origin: [0, 0, 0], normal: [1, 0, 0], bounds_mm: [[0, 0, 0], [1, 2, 3]] }]],
    faceSolid: [0],
    solids: [{ lo: [0, 0, 0], hi: [1, 2, 3], volume: 6 }],
  }
  // 90 deg rotation around +Z plus translation (10, 20, 30)
  const m = [
    0, -1, 0, 10,
    1, 0, 0, 20,
    0, 0, 1, 30,
    0, 0, 0, 1,
  ]
  const out = mod.exports.transformMeshData(base, m)
  assert.deepEqual(out.vertices, [10, 21, 30, 8, 20, 30])
  assert.deepEqual(out.nodes, [[10, 21, 30]])
  assert.deepEqual(out.edges[0].curve.axis, [0, 1, 0])
  assert.deepEqual(out.faces[0][1].normal, [0, 1, 0])
  assert.deepEqual(out.faces[0][1].origin, [10, 20, 30])
  assert.deepEqual(out.solids[0].lo, [8, 20, 30])
  assert.deepEqual(out.solids[0].hi, [10, 21, 33])
})

test('ModelTree shows search bar for >=8 parts and caps inline joint icons at 2 + +N badge', async () => {
  const { JointIcon } = await loadTsx('web/assembly/JointIcon.tsx')
  const Tool = ({ title, children, onClick }) => React.createElement('button', { title, onClick }, children)
  const { ModelTree } = await loadTsx('web/assembly/ModelTree.tsx', {
    '../shared/Tool': { Tool },
    './JointIcon': { JointIcon },
    './thumbnail': { renderPartThumbnailDataUrl: (p) => `data:image/svg+xml,${p.key}` },
  })
  const parts = Array.from({ length: 10 }, (_, i) => ({ key: `p${i}`, label: `零件${i}`, color: '#94a3b8' }))
  const roots = [
    {
      key: 'root',
      label: '总装配',
      leaves: parts.map((p) => p.key),
      children: parts.map((p) => ({ key: p.key, label: p.label, leaves: [p.key], children: [] })),
    },
  ]
  const assembly = {
    grounded: ['p0'],
    joints: [
      { a: 'p0', b: 'p1', kind: 'revolute', label: 'J1' },
      { a: 'p0', b: 'p2', kind: 'revolute', label: 'J2' },
      { a: 'p0', b: 'p3', kind: 'slider', label: 'J3' },
      { a: 'p0', b: 'p4', kind: 'rigid', label: 'J4' },
    ],
    constraints: [],
    issues: [],
    unlinked: [],
  }
  const html = renderToStaticMarkup(
    React.createElement(ModelTree, {
      roots,
      parts,
      assembly,
      expanded: new Set(['root']),
      setExpanded: () => {},
      hidden: [],
      locked: [],
      keys: new Set(),
      select: () => {},
      hide: () => {},
      multi: false,
      setTree: () => {},
    }),
  )
  assert.match(html, /data-tree-search=""/)
  assert.match(html, /data-joint-more="">\+2<\/em>/)
})

test('AssemblyPanel renders couplings section and ChecksPanel renders tight clearances, interface drifts, and coupled DMU', async () => {
  const { JointIcon } = await loadTsx('web/assembly/JointIcon.tsx')
  const { AssemblyPanel } = await loadTsx('web/assembly/assembly.tsx', {
    '../shared/types': { fmt: (v) => String(v), json: async () => ({}) },
    '../shared/PrecisionUI': { VernierSlider: () => null },
    './JointIcon': { JointIcon },
  })
  const asmHtml = renderToStaticMarkup(
    React.createElement(AssemblyPanel, {
      project: 'p1',
      version: 'v1',
      parts: [{ key: 'f', label: '机架' }, { key: 'c1', label: '曲柄1' }, { key: 'c2', label: '曲柄2' }],
      members: new Set(),
      active: null,
      inspect: () => {},
      disabled: false,
      onResetRelations: async () => true,
      assembly: {
        grounded: ['f'],
        overridden: true,
        has_native_assembly: true,
        joints: [
          { a: 'f', b: 'c1', kind: 'revolute', label: '工位1曲柄' },
          { a: 'f', b: 'c2', kind: 'revolute', label: '工位2曲柄' },
        ],
        constraints: [],
        couplings: [{ kind: 'phase', joint_a: 0, joint_b: 1, phase: 30, label: '30°相位同步' }],
        issues: [],
        unlinked: [],
      },
    }),
  )
  assert.match(asmHtml, /data-couplings=""/)
  assert.match(asmHtml, /30°相位同步/)
  assert.match(asmHtml, /data-dmu-reset-btn=""/)
  assert.match(asmHtml, /恢复原始配合/)

  const { ChecksPanel } = await loadTsx('web/checks/ChecksPanel.tsx', {
    './results': checkResults,
    '../assembly/dmuTypes': dmuTypes,
  })
  const chkHtml = renderToStaticMarkup(
    React.createElement(ChecksPanel, {
      open: true,
      toggle: () => {},
      run: () => {},
      choose: () => {},
      label: (k) => k,
      model: {
        id: 'v1',
        parts: [{ key: 'slider', label: '滑块' }, { key: 'rail', label: '导轨' }, { key: 'arm', label: '控制臂' }],
        checks: {
          status: 'done',
          total: 3,
          excluded: 0,
          tested: 3,
          pairs: [],
          targets: [{ kind: 'hardpoints_frozen', keys: ['arm'], tolerance: 0.05, actual: 0.0, met: true }],
          tight_clearances: [{ a: 'slider', b: 'rail', distance_mm: 0.1, required_mm: 0.3, deficit_mm: 0.2 }],
          interface_drifts: [{ part: 'arm', interface: 'ball_joint', kind: 'connector_shifted', shift_mm: 0.4, angle_deg: 0.1, detail: '' }],
        },
        dmu: {
          status: 'done',
          sweeps: [],
          coupled_sweep: {
            drivers: [0, 1],
            labels: ['上跳', '转向'],
            samples_count: 25,
            has_collision: true,
            collisions: [{ values: [50, 30], overlaps: [{ a: 'wheel', b: 'arm', overlap_mm3: 12.3 }] }],
          },
        },
      },
    }),
  )
  assert.match(chkHtml, /data-tight-clearances=""/)
  assert.match(chkHtml, /间隙不足告警/)
  assert.match(chkHtml, /data-interface-drifts=""/)
  assert.match(chkHtml, /安装接口偏移提醒/)
  assert.match(chkHtml, /安装硬点保持/)
  assert.match(chkHtml, /data-dmu-coupled=""/)
  assert.match(chkHtml, /多动作组合检查/)
})

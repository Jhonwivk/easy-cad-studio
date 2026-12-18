import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, existsSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { registerHooks } from 'node:module'
import ts from 'typescript'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { Tooltip } from 'radix-ui'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..')

function resolveLocalFile(specifier, parentURL) {
  if (!parentURL || (!specifier.startsWith('./') && !specifier.startsWith('../'))) return null
  const parentPath = fileURLToPath(parentURL)
  const base = resolve(dirname(parentPath), specifier)
  const candidates = [base, `${base}.tsx`, `${base}.ts`, `${base}.jsx`, `${base}.js`]
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate
  }
  return null
}

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.endsWith('.css')) {
      return { shortCircuit: true, url: `data:text/javascript,export default {}` }
    }
    const local = resolveLocalFile(specifier, context.parentURL)
    if (local) {
      return { shortCircuit: true, url: pathToFileURL(local).href }
    }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    if (url.startsWith('file://') && (url.endsWith('.tsx') || url.endsWith('.ts'))) {
      const filename = fileURLToPath(url)
      const source = readFileSync(filename, 'utf8')
      const result = ts.transpileModule(source, {
        fileName: filename,
        compilerOptions: {
          target: ts.ScriptTarget.ES2022,
          module: ts.ModuleKind.ESNext,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
      })
      return { shortCircuit: true, format: 'module', source: result.outputText }
    }
    return nextLoad(url, context)
  },
})

const { JointIcon } = await import('../../web/assembly/JointIcon.tsx')
const { AssemblyPanel } = await import('../../web/assembly/assembly.tsx')
const { ModelTree } = await import('../../web/assembly/ModelTree.tsx')
const { renderPartThumbnailDataUrl } = await import('../../web/assembly/thumbnail.ts')
const { indexTree } = await import('../../web/assembly/tree.ts')

const JOINT_KINDS = ['rigid', 'revolute', 'slider', 'cylindrical', 'ball', 'planar']
const CONSTRAINT_KINDS = ['fixed', 'coaxial', 'coincident', 'parallel', 'perpendicular', 'distance']

function extractIconGeometrySignature(html, kind) {
  const re = new RegExp(`<svg[^>]*data-joint-icon="${kind}"[^>]*>([\\s\\S]*?)<\\/svg>`)
  const match = html.match(re)
  assert.ok(match, `Expected <svg data-joint-icon="${kind}"> in rendered HTML`)
  return match[1].replace(/<title>[\s\S]*?<\/title>/g, '').trim()
}

function makeTestCubeMesh() {
  const vertices = [
    0, 0, 0,
    20, 0, 0,
    20, 14, 0,
    0, 14, 0,
    0, 0, 10,
    20, 0, 10,
    20, 14, 10,
    0, 14, 10,
  ]
  const triangles = [
    0, 2, 1, 0, 3, 2, // bottom
    4, 5, 6, 4, 6, 7, // top
    0, 1, 5, 0, 5, 4, // -Y
    1, 2, 6, 1, 6, 5, // +X
    2, 3, 7, 2, 7, 6, // +Y
    3, 0, 4, 3, 4, 7, // -X
  ]
  return {
    vertices,
    triangles,
    faces: [],
    nodes: [],
    edges: [],
    faceSolid: [],
    solids: [{ lo: [0, 0, 0], hi: [20, 14, 10], volume: 2800 }],
  }
}

test('JointIcon renders distinct vector geometry signatures for all 6 joints and 6 constraints', () => {
  const jointSignatures = new Set()
  for (const kind of JOINT_KINDS) {
    const html = renderToStaticMarkup(React.createElement(JointIcon, { kind }))
    const sig = extractIconGeometrySignature(html, kind)
    assert.ok(sig.length > 0)
    jointSignatures.add(sig)
  }
  assert.equal(jointSignatures.size, 6)

  const allSignatures = new Set(jointSignatures)
  for (const kind of CONSTRAINT_KINDS) {
    const html = renderToStaticMarkup(React.createElement(JointIcon, { kind }))
    const sig = extractIconGeometrySignature(html, kind)
    assert.ok(sig.length > 0)
    allSignatures.add(sig)
  }
  assert.equal(allSignatures.size, 12)
})

test('AssemblyPanel and ModelTree render all 6 distinct joint icons and part thumbnails before labels', () => {
  const parts = [
    { key: 'p1', label: 'Base Housing', color: '#8c96a3', material: 'steel', lo: [0, 0, 0], hi: [40, 30, 12], volume: 14400, solids: 1 },
    { key: 'p2', label: 'Pivot Arm', color: '#d4a84f', material: 'brass', lo: [10, 5, 12], hi: [35, 20, 22], volume: 3750, solids: 1 },
    { key: 'p3', label: 'Guide Carriage', color: '#cbd5e1', material: 'aluminum', lo: [20, 0, 22], hi: [50, 18, 34], volume: 6480, solids: 1 },
    { key: 'p4', label: 'Ball Link', color: '#c87551', material: 'copper', lo: [35, 8, 12], hi: [48, 22, 26], volume: 2548, solids: 1 },
    { key: 'p5', label: 'Planar Plate', color: '#bae6fd', material: 'acrylic', lo: [0, 32, 0], hi: [30, 52, 6], volume: 3600, solids: 1 },
    { key: 'p6', label: 'Piston Rod', color: '#9ca3af', material: 'titanium', lo: [45, 25, 10], hi: [65, 35, 30], volume: 4000, solids: 1 },
    { key: 'p7', label: 'End Cap', color: '#525866', material: 'cast_iron', lo: [65, 25, 10], hi: [72, 35, 30], volume: 1400, solids: 1 },
  ]

  const roots = [
    {
      key: 'asm-root',
      label: 'Mechanism',
      children: parts.map((p) => ({ key: p.key, label: p.label, children: [] })),
    },
  ]

  const assembly = {
    grounded: ['p1'],
    joints: [
      { a: 'p1', b: 'p2', kind: 'rigid', label: 'Mount Weld' },
      { a: 'p2', b: 'p3', kind: 'revolute', label: 'Hinge Pin' },
      { a: 'p3', b: 'p4', kind: 'slider', label: 'Linear Rail' },
      { a: 'p4', b: 'p5', kind: 'cylindrical', label: 'Sleeve Shaft' },
      { a: 'p5', b: 'p6', kind: 'ball', label: 'Gimbal Socket' },
      { a: 'p6', b: 'p7', kind: 'planar', label: 'Slide Pad' },
    ],
    constraints: [{ a: 'p1', b: 'p3', kind: 'parallel', label: 'Datum Parallel' }],
    issues: [],
    unlinked: [],
  }

  const assemblyHtml = renderToStaticMarkup(
    React.createElement(AssemblyPanel, {
      project: 'proj-1',
      version: 'rev-1',
      assembly,
      parts,
      members: new Set(),
      active: { id: 'j1', link: assembly.joints[1], value: 0 },
      inspect: () => {},
      disabled: false,
    }),
  )

  const indexed = indexTree({ roots, parts, complete: true })
  const cubeMesh = makeTestCubeMesh()
  const treeHtml = renderToStaticMarkup(
    React.createElement(
      Tooltip.Provider,
      null,
      React.createElement(ModelTree, {
        roots: indexed.roots,
        parts,
        assembly,
        getMesh: (key) => (key === 'p1' ? cubeMesh : undefined),
        meshVersion: 1,
        expanded: new Set(['asm-root']),
        setExpanded: () => {},
        hidden: [],
        locked: [],
        keys: new Set(),
        select: () => {},
        hide: () => {},
        multi: false,
        setTree: () => {},
      }),
    ),
  )

  const assemblySigs = new Set()
  const treeSigs = new Set()
  for (const kind of JOINT_KINDS) {
    assemblySigs.add(extractIconGeometrySignature(assemblyHtml, kind))
    treeSigs.add(extractIconGeometrySignature(treeHtml, kind))
  }
  assert.equal(assemblySigs.size, 6)
  assert.equal(treeSigs.size, 6)

  // Verify active relation detail also renders JointIcon
  assert.match(assemblyHtml, /class="relation-detail"[\s\S]*data-joint-icon="revolute"/)

  // Verify every part node renders <img class="part-thumb" data-part-thumb="..." src="data:image/svg+xml;charset=utf-8,..."> BEFORE <span>label</span>
  for (const part of parts) {
    const thumbMatch = treeHtml.match(
      new RegExp(`<img[^>]*class="part-thumb"[^>]*data-part-thumb="${part.key}"[^>]*src="([^"]+)"[^>]*>`),
    )
    assert.ok(thumbMatch, `Expected part-thumb img for ${part.key}`)
    const src = thumbMatch[1]
    assert.ok(src.startsWith('data:image/svg+xml;charset=utf-8,'), `Expected utf-8 encoded SVG data URI for ${part.key}`)
    assert.equal(src.includes('#'), false, `data URI must not contain unencoded # for ${part.key}`)

    const imgIdx = treeHtml.indexOf(`data-part-thumb="${part.key}"`)
    const labelIdx = treeHtml.indexOf(`<span>${part.label}</span>`)
    assert.ok(imgIdx > -1 && labelIdx > -1 && imgIdx < labelIdx, `Thumbnail must appear before label for ${part.key}`)
  }
})

test('renderPartThumbnailDataUrl generates valid encoded SVG for MeshData, AABB, and minimal Part fixtures', () => {
  // 1. Real MeshData (including decimation of > 360 triangles)
  const manyTriangles = []
  const cube = makeTestCubeMesh()
  for (let i = 0; i < 40; i++) {
    manyTriangles.push(...cube.triangles)
  }
  const bigMesh = { ...cube, triangles: manyTriangles }
  const meshUrl = renderPartThumbnailDataUrl(
    { key: 'gear', label: 'Gear', color: '#d4a84f', material: 'brass', lo: [0, 0, 0], hi: [20, 14, 10], volume: 2800, solids: 1 },
    bigMesh,
  )
  assert.ok(meshUrl.startsWith('data:image/svg+xml;charset=utf-8,'))
  assert.equal(meshUrl.includes('#'), false)
  const meshSvg = decodeURIComponent(meshUrl.slice('data:image/svg+xml;charset=utf-8,'.length))
  assert.ok(meshSvg.startsWith('<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 32 32">'))
  const polyCount = (meshSvg.match(/<polygon /g) || []).length
  assert.ok(polyCount > 0 && polyCount <= 360, `Expected decimated polygon count <= 360, got ${polyCount}`)

  // 2. Minimal fallback Part fixture without lo/hi/color/material
  const minimalUrl = renderPartThumbnailDataUrl({ key: 'minimal', label: 'Minimal' })
  assert.ok(minimalUrl.startsWith('data:image/svg+xml;charset=utf-8,'))
  assert.equal(minimalUrl.includes('#'), false)
  const minimalSvg = decodeURIComponent(minimalUrl.slice('data:image/svg+xml;charset=utf-8,'.length))
  assert.ok(minimalSvg.includes('<polygon '))
  assert.ok(minimalSvg.endsWith('</svg>'))

  // 3. AABB fallback with custom color
  const boxUrl = renderPartThumbnailDataUrl({
    key: 'box',
    label: 'Box',
    color: '#3b82f6',
    lo: [-10, -5, 0],
    hi: [10, 5, 12],
    volume: 2400,
    solids: 1,
  })
  assert.ok(boxUrl.startsWith('data:image/svg+xml;charset=utf-8,'))
  assert.equal(boxUrl.includes('#'), false)
  const boxSvg = decodeURIComponent(boxUrl.slice('data:image/svg+xml;charset=utf-8,'.length))
  assert.equal((boxSvg.match(/<polygon /g) || []).length, 3)
})

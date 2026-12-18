import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import * as T from 'three'
import ts from 'typescript'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { computeSectionPlaneBox, SectionView } from '../../web/viewport/section.ts'

const ROOT = path.resolve(import.meta.dirname, '../..')

test('ActionTimelineHUD.tsx is removed and zero .hud- rules remain in viewport.css', () => {
  assert.equal(existsSync(path.join(ROOT, 'web/design/ActionTimelineHUD.tsx')), false)
  const css = readFileSync(path.join(ROOT, 'web/viewport/viewport.css'), 'utf8')
  assert.equal(/\.hud-/.test(css), false)
})

test('Style in web/shared/types.ts only allows edges and wire', () => {
  const src = readFileSync(path.join(ROOT, 'web/shared/types.ts'), 'utf8')
  const match = src.match(/export\s+type\s+Style\s*=\s*([^\n;]+)/)
  assert.ok(match, 'Style type definition should exist')
  const rhs = match[1].trim()
  assert.ok(rhs.includes("'edges'"), 'Style should include edges')
  assert.ok(rhs.includes("'wire'"), 'Style should include wire')
  assert.equal(rhs.includes('shaded'), false, 'Style must not include shaded')
})

test('computeSectionPlaneBox computes center, normal, and span across X/Y/Z and flip', () => {
  const bounds = new T.Box3(new T.Vector3(-10, -20, -5), new T.Vector3(30, 40, 15))
  // center of bounds = (10, 10, 5), size = (40, 60, 20)

  const x0 = computeSectionPlaneBox({ axis: 'X', offset: 12, flip: false }, bounds)
  assert.deepEqual(x0.center, [12, 10, 5])
  assert.deepEqual(x0.normal, [-1, 0, 0])
  assert.equal(x0.span, 75) // max(60, 20) * 1.25

  const x1 = computeSectionPlaneBox({ axis: 'X', offset: 12, flip: true }, bounds)
  assert.deepEqual(x1.center, [12, 10, 5])
  assert.deepEqual(x1.normal, [1, 0, 0])
  assert.equal(x1.span, 75)

  const y0 = computeSectionPlaneBox({ axis: 'Y', offset: -3, flip: false }, bounds)
  assert.deepEqual(y0.center, [10, -3, 5])
  assert.deepEqual(y0.normal, [0, -1, 0])
  assert.equal(y0.span, 50) // max(40, 20) * 1.25

  const y1 = computeSectionPlaneBox({ axis: 'Y', offset: -3, flip: true }, bounds)
  assert.deepEqual(y1.normal, [0, 1, 0])

  const z0 = computeSectionPlaneBox({ axis: 'Z', offset: 7, flip: false }, bounds)
  assert.deepEqual(z0.center, [10, 10, 7])
  assert.deepEqual(z0.normal, [0, 0, -1])
  assert.equal(z0.span, 75) // max(40, 60) * 1.25

  const z1 = computeSectionPlaneBox({ axis: 'Z', offset: 7, flip: true }, bounds)
  assert.deepEqual(z1.normal, [0, 0, 1])

  const emptyBox = new T.Box3()
  const tiny = computeSectionPlaneBox({ axis: 'Z', offset: 4, flip: false }, emptyBox, 25)
  assert.deepEqual(tiny.center, [0, 0, 4])
  assert.equal(tiny.span, 25)
})

test('SectionView toggles planeVisual.visible independently of fill and hides when cut is null', () => {
  const scene = new T.Scene()
  const sv = new SectionView(scene)
  try {
    assert.ok(scene.children.includes(sv.planeVisual))
    assert.equal(sv.planeVisual.visible, false)
    assert.equal(sv.group.visible, false)

    const quad = sv.planeVisual.children.find((c) => c instanceof T.Mesh)
    const border = sv.planeVisual.children.find((c) => c instanceof T.LineLoop)
    assert.ok(quad, 'planeVisual must include translucent plane mesh')
    assert.ok(border, 'planeVisual must include LineLoop border frame')
    assert.equal(quad.material.transparent, true)
    assert.equal(quad.material.side, T.DoubleSide)
    assert.equal(quad.material.depthWrite, false)

    const bounds = new T.Box3(new T.Vector3(0, 0, 0), new T.Vector3(40, 20, 10))
    const partMesh = new T.Mesh(new T.BoxGeometry(40, 20, 10), new T.MeshBasicMaterial())

    // Active cut with fill=false (e.g. wireframe or ghost mode): planeVisual MUST still be visible!
    sv.apply({ axis: 'X', offset: 15, flip: false }, false, bounds, [partMesh])
    assert.equal(sv.planeVisual.visible, true)
    assert.equal(sv.group.visible, true)
    assert.equal(sv.group.children.length, 0)
    assert.deepEqual(sv.planeVisual.position.toArray(), [15, 10, 5])
    const orientedNormal = new T.Vector3(0, 0, 1).applyQuaternion(sv.planeVisual.quaternion)
    assert.ok(orientedNormal.distanceTo(new T.Vector3(-1, 0, 0)) < 1e-6)

    // Active cut with fill=true and flip=true
    sv.apply({ axis: 'Y', offset: 8, flip: true }, true, bounds, [partMesh])
    assert.equal(sv.planeVisual.visible, true)
    assert.ok(sv.group.children.length > 0)
    assert.deepEqual(sv.planeVisual.position.toArray(), [20, 8, 5])
    const flippedNormal = new T.Vector3(0, 0, 1).applyQuaternion(sv.planeVisual.quaternion)
    assert.ok(flippedNormal.distanceTo(new T.Vector3(0, 1, 0)) < 1e-6)

    // Null cut hides planeVisual and group
    sv.apply(null, true, bounds, [partMesh])
    assert.equal(sv.planeVisual.visible, false)
    assert.equal(sv.group.visible, false)
    assert.equal(sv.group.children.length, 0)

    partMesh.geometry.dispose()
    partMesh.material.dispose()
  } finally {
    sv.dispose()
  }
})

test('Files.tsx provides inline rename controls without window.prompt', async () => {
  const filesPath = path.join(ROOT, 'web/design/Files.tsx')
  const source = readFileSync(filesPath, 'utf8')
  assert.equal(/\bprompt\s*\(/.test(source), false, 'Files.tsx must never call window.prompt')
  assert.ok(source.includes("act('rename'"), 'Files.tsx must invoke rename action')

  // Transpile TSX using TypeScript and render initial markup to verify inline rename triggers exist
  const js = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
    },
  }).outputText

  const modUrl = `data:text/javascript;base64,${Buffer.from(
    js
      .replace(/from\s+['"]react\/jsx-runtime['"]/g, `from '${pathToFileURL(path.join(ROOT, 'node_modules/react/jsx-runtime.js')).href}'`)
      .replace(/from\s+['"]react['"]/g, `from '${pathToFileURL(path.join(ROOT, 'node_modules/react/index.js')).href}'`)
      .replace(/from\s+['"]lucide-react['"]/g, `from '${pathToFileURL(path.join(ROOT, 'node_modules/lucide-react/dist/esm/lucide-react.js')).href}'`),
  ).toString('base64')}`

  const { Files } = await import(modUrl)
  const html = renderToStaticMarkup(
    React.createElement(Files, {
      visibleId: 'v1',
      reviewing: false,
      open: () => {},
      close: () => {},
      session: {
        busy: false,
        pending: false,
        running: false,
        head: 'v1',
        act: async () => true,
        state: {
          active: 'p1',
          projects: [
            { id: 'p1', name: '行星减速器' },
            { id: 'p2', name: '新设计 2' },
          ],
          project: { current: 'v1', versions: [], draft: null, messages: [] },
          job: null,
          model: { id: 'v1', name: '行星减速器', parts: [], roots: [], complete: true },
          connected: true,
        },
      },
    }),
  )
  assert.ok(html.includes('aria-label="重命名 行星减速器"'))
  assert.ok(html.includes('aria-label="重命名 新设计 2"'))
})

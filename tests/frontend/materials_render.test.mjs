import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import ts from 'typescript'
import React from 'react'
import * as jsxRuntime from 'react/jsx-runtime'
import { renderToStaticMarkup } from 'react-dom/server'
import * as lucide from 'lucide-react'
import * as materials from '../../web/viewport/materials.ts'
import * as sharedTypes from '../../web/shared/types.ts'

async function loadAppearancePanel() {
  const filePath = path.resolve('web/viewport/AppearancePanel.tsx')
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
    if (spec === './materials') return materials
    if (spec === '../shared/types') return sharedTypes
    throw new Error(`Unexpected require in test: ${spec}`)
  }
  new Function('exports', 'require', 'module', outputText)(mod.exports, req, mod)
  return mod.exports.AppearancePanel
}

test('MATERIAL_PRESETS exposes all 14 metal and non-metal presets with distinct PBR values', () => {
  assert.equal(materials.MATERIAL_PRESET_LIST.length, 14)
  const steel = materials.resolveMaterialPreset('steel')
  const abs = materials.resolveMaterialPreset('abs')
  const acrylic = materials.resolveMaterialPreset('acrylic')
  assert.equal(steel.category, 'metal')
  assert.ok(steel.metalness > 0.8)
  assert.equal(abs.category, 'polymer')
  assert.equal(abs.metalness, 0)
  assert.equal(acrylic.category, 'glass')
  assert.equal(acrylic.opacity, 0.45)
  assert.equal(materials.resolveMaterialPreset(undefined).id, 'aluminum')
})

test('AppearancePanel renders metal and non-metal preset swatches and custom hex input', async () => {
  const AppearancePanel = await loadAppearancePanel()
  const html = renderToStaticMarkup(
    React.createElement(AppearancePanel, {
      part: { key: 'housing', label: '外壳', color: '#cbd5e1', material: 'aluminum' },
      project: 'p1',
      version: 'v1',
    }),
  )
  assert.match(html, /外壳/)
  assert.match(html, /碳钢/)
  assert.match(html, /黄铜/)
  assert.match(html, /ABS/)
  assert.match(html, /亚克力/)
  assert.match(html, /#cbd5e1/i)
})

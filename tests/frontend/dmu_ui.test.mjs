import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import ts from 'typescript'
import React from 'react'
import * as jsxRuntime from 'react/jsx-runtime'
import { renderToStaticMarkup } from 'react-dom/server'
import * as lucide from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import * as dmuTypes from '../../web/assembly/dmuTypes.ts'
import * as markdownUtils from '../../web/design/markdownUtils.ts'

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
    if (spec === 'react-markdown') return { default: ReactMarkdown, __esModule: true }
    if (spec === 'remark-gfm') return { default: remarkGfm, __esModule: true }
    if (spec in extraDeps) return extraDeps[spec]
    throw new Error(`Unexpected require in test: ${spec}`)
  }
  new Function('exports', 'require', 'module', outputText)(mod.exports, req, mod)
  return mod.exports
}

test('applyHardStopSnap clamps at physical stop unless Alt bypasses or snap is disabled', () => {
  const stops = [
    {
      value: 29.71,
      hit_value: 29.715,
      unit: 'deg',
      clearance_mm: 0.001,
      pair: ['base', 'arm'],
      contact_point_mm: [60, 30, 5],
      direction: 'positive',
    },
  ]
  const clamped = dmuTypes.applyHardStopSnap(38.0, stops, true, false)
  assert.equal(clamped.value, 29.71)
  assert.equal(clamped.snappedStop?.value, 29.71)

  const bypassed = dmuTypes.applyHardStopSnap(38.0, stops, true, true)
  assert.equal(bypassed.value, 38.0)
  assert.equal(bypassed.snappedStop, null)

  const disabled = dmuTypes.applyHardStopSnap(38.0, stops, false, false)
  assert.equal(disabled.value, 38.0)
})

test('buildHeatmapSegments partitions safe, warn, and collision bands across range', () => {
  const segs = dmuTypes.buildHeatmapSegments(
    [
      { value: 0, min_distance_mm: 10, min_pair: null, nearest_points_mm: null, has_collision: false, overlap_count: 0, overlaps: [] },
      { value: 20, min_distance_mm: 1.2, min_pair: null, nearest_points_mm: null, has_collision: false, overlap_count: 0, overlaps: [] },
      { value: 40, min_distance_mm: 0, min_pair: null, nearest_points_mm: null, has_collision: true, overlap_count: 1, overlaps: [] },
    ],
    [0, 40],
  )
  assert.equal(segs.length, 2)
  assert.equal(segs[0].level, 'warn')
  assert.equal(segs[1].level, 'collision')
})

test('MotionScrubber renders sparkline, heatmap track, readout, and pose citation trigger', async () => {
  const { MotionScrubber } = await loadTsx('web/assembly/MotionScrubber.tsx', {
    './dmuTypes': dmuTypes,
  })
  const noop = () => {}
  const html = renderToStaticMarkup(
    React.createElement(MotionScrubber, {
      jointLabel: '主摇臂转轴',
      unit: 'deg',
      range: [0, 45],
      value: 28.4,
      envelopeVisible: false,
      partLabel: (k) => k,
      onChangeValue: noop,
      onToggleEnvelope: noop,
      onRunSweep: noop,
      onCitePoseIssue: noop,
      onClose: noop,
      sweep: {
        joint: 0,
        kind: 'revolute',
        label: '主摇臂转轴',
        limits: [0, 45],
        unit: 'deg',
        samples_count: 2,
        has_collision: false,
        min_clearance_mm: 1.85,
        min_clearance_at: 28.4,
        min_clearance_pair: ['arm', 'guard'],
        hard_stops: [],
        overlap_meshes: [],
        envelope_mesh: 'env-j0.json',
        max_pos_residual_mm: 1e-7,
        max_rot_residual_rad: 1e-8,
        spectrum: [
          { value: 0, min_distance_mm: 8.0, min_pair: ['arm', 'guard'], nearest_points_mm: null, has_collision: false, overlap_count: 0, overlaps: [] },
          { value: 28.4, min_distance_mm: 1.85, min_pair: ['arm', 'guard'], nearest_points_mm: null, has_collision: false, overlap_count: 0, overlaps: [] },
        ],
      },
      dynamics: {
        solver: 'exudyn',
        joint: 0,
        kind: 'revolute',
        label: '主摇臂转轴',
        limits: [0, 45],
        unit: 'deg',
        peak_torque_nmm: 412,
        peak_torque_nm: 0.412,
        peak_torque_at: 28.4,
        peak_force_n: 0,
        peak_force_at: 0,
        peak_bearing_force_n: 12.5,
        peak_bearing_at: 28.4,
        peak_power_w: 1.3,
        equilibrium_positions: [],
        curve: [
          { value: 0, drive_torque_nmm: 300, drive_torque_nm: 0.3, drive_force_n: 0, bearing_force_n: 10, bearing_moment_nmm: 0, power_w: 1 },
          { value: 28.4, drive_torque_nmm: 412, drive_torque_nm: 0.412, drive_force_n: 0, bearing_force_n: 12.5, bearing_moment_nmm: 0, power_w: 1.3 },
        ],
        assumptions: { gravity_mm_s2: [0, 0, -9806.65], rpm: 30, external_torque_nmm: 0, friction: '无摩擦', density_note: '' },
      },
    }),
  )
  assert.match(html, /data-motion-scrubber=""/)
  assert.match(html, /主摇臂转轴/)
  assert.match(html, /28\.40°/)
  assert.match(html, /1\.85 mm/)
  assert.match(html, /412\.0 N·mm/)
  assert.match(html, /data-dmu-heatmap=""/)
  assert.match(html, /data-dmu-cite=""/)
  assert.match(html, /引用此工况修改/)
})

test('AssistantMarkdown renders embedded DMU prompt card and clickable @pose capsule', async () => {
  const { AssistantMarkdown } = await loadTsx('web/design/AssistantMarkdown.tsx', {
    '../assembly/dmuTypes': dmuTypes,
    './markdownUtils': markdownUtils,
  })
  const md = [
    '在 @pose[主摇臂转轴=42.18°] 处发生接触。',
    '',
    '```dmu-prompt',
    '{"kind":"verify","summary":"检测到转动副机构，是否执行自动 DMU？","joints":1}',
    '```',
  ].join('\n')

  const html = renderToStaticMarkup(
    React.createElement(AssistantMarkdown, {
      text: md,
      parts: [],
      onFocusPart: () => {},
      onRunDmu: () => {},
      onSelectPose: () => {},
    }),
  )
  assert.match(html, /data-dmu-pose-chip=""/)
  assert.match(html, /主摇臂转轴=42\.18°/)
  assert.match(html, /data-dmu-prompt-card=""/)
  assert.match(html, /全行程干涉与撞停/)
  assert.match(html, /含拆装通道检查/)
  assert.match(html, /含驱动力矩分析/)
})

test('ChecksPanel renders live DMU progress with cancel button and multi-step DFA sequence', async () => {
  const resultsMod = await loadTsx('web/checks/results.ts')
  const { ChecksPanel } = await loadTsx('web/checks/ChecksPanel.tsx', {
    './results': resultsMod,
    './checks.css': {},
  })
  const noop = () => {}

  const runningHtml = renderToStaticMarkup(
    React.createElement(ChecksPanel, {
      model: {
        id: 'rev1',
        name: 'test',
        parts: [{ key: 'a', label: '底座', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' }],
        roots: [],
        complete: true,
        dmu: {
          status: 'running',
          progress: { stage: 'sweep', detail: '扫掠 主摆臂 @ 12.00deg（已采 24 帧）' },
        },
      },
      open: true,
      toggle: noop,
      run: noop,
      choose: noop,
      label: (k) => k,
      dmuRunning: true,
      onCancelDmu: noop,
    }),
  )
  assert.match(runningHtml, /data-dmu-running=""/)
  assert.match(runningHtml, /已采 24 帧/)
  assert.match(runningHtml, /data-dmu-cancel=""/)
  assert.match(runningHtml, /停止仿真计算/)

  const seqHtml = renderToStaticMarkup(
    React.createElement(ChecksPanel, {
      model: {
        id: 'rev1',
        name: 'test',
        parts: [
          { key: 'cap', label: '上盖', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' },
          { key: 'inner', label: '内芯', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' },
        ],
        roots: [],
        complete: true,
        dmu: {
          status: 'done',
          sweeps: [],
          dynamics: [],
          disassembly: {
            parts: [],
            all_extractable: true,
            trapped_parts: [],
            disassembly_sequence: [
              { step: 1, keys: ['cap'] },
              { step: 2, keys: ['inner'] },
            ],
          },
        },
      },
      open: true,
      toggle: noop,
      run: noop,
      choose: noop,
      label: (k) => (k === 'cap' ? '上盖' : '内芯'),
    }),
  )
  assert.match(seqHtml, /data-dmu-dfa-sequence=""/)
  assert.match(seqHtml, /① 上盖 → ② 内芯/)
})

test('AssemblyPanel renders inline live DMU progress bar and completed summary card', async () => {
  const { JointIcon } = await loadTsx('web/assembly/JointIcon.tsx')
  const typesMod = await loadTsx('web/shared/types.ts')
  const { AssemblyPanel } = await loadTsx('web/assembly/assembly.tsx', {
    '../shared/types': typesMod,
    '../shared/PrecisionUI': { VernierSlider: () => null },
    './JointIcon': { JointIcon },
    './dmuTypes': dmuTypes,
    './assembly.css': {},
  })
  const noop = () => {}
  const baseProps = {
    project: 'p1',
    version: 'v1',
    parts: [
      { key: 'a', label: '底座', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' },
      { key: 'b', label: '摆臂', color: '#888', box: [0, 0, 10, 10, 10, 20], role: 'solid' },
    ],
    assembly: {
      grounded: ['a'],
      joints: [{ a: 'a', b: 'b', kind: 'revolute', label: 'J1_腰座回转', limits: [-90, 90] }],
      constraints: [],
      issues: [],
      unlinked: [],
    },
    members: new Set(),
    active: null,
    inspect: noop,
    disabled: false,
    onRunDmu: noop,
    onCancelDmu: noop,
    onOpenDmuReport: noop,
  }

  const runningHtml = renderToStaticMarkup(
    React.createElement(AssemblyPanel, {
      ...baseProps,
      dmuRunning: true,
      dmuReport: {
        status: 'running',
        progress: { stage: 'sweep', detail: '运动碰撞检查 (1/8) · J1_腰座回转 @ 30°', fraction: 0.42 },
      },
    }),
  )
  assert.match(runningHtml, /data-dmu-live-progress=""/)
  assert.match(runningHtml, /运动碰撞检查 \(1\/8\)/)
  assert.match(runningHtml, /42%/)

  const doneHtml = renderToStaticMarkup(
    React.createElement(AssemblyPanel, {
      ...baseProps,
      dmuRunning: false,
      dmuReport: {
        status: 'done',
        sweeps: [
          {
            joint: 0,
            kind: 'revolute',
            label: 'J1_腰座回转',
            limits: [-90, 90],
            unit: 'deg',
            samples_count: 20,
            has_collision: false,
            min_clearance_mm: 4.5,
            min_clearance_at: 0,
            min_clearance_pair: ['a', 'b'],
            hard_stops: [],
            overlap_meshes: [],
            envelope_mesh: null,
            max_pos_residual_mm: 0,
            max_rot_residual_rad: 0,
            spectrum: [],
          },
        ],
        dynamics: [],
      },
    }),
  )
  assert.match(doneHtml, /data-dmu-summary-card=""/)
  assert.match(doneHtml, /1 个运动副无碰撞/)
  assert.match(doneHtml, /查看报告/)

  // Verify joint-type switcher and multi-DOF toggle render when 2+ movable joints exist
  const multiHtml = renderToStaticMarkup(
    React.createElement(AssemblyPanel, {
      ...baseProps,
      assembly: {
        grounded: ['a'],
        joints: [
          { a: 'a', b: 'b', kind: 'revolute', label: 'J1_腰座回转', limits: [-90, 90] },
          { a: 'b', b: 'a', kind: 'slider', label: 'J2_滑台平移', limits: [0, 20] },
        ],
        constraints: [],
        issues: [],
        unlinked: [],
      },
      active: {
        id: 'j0',
        link: { a: 'a', b: 'b', kind: 'revolute', label: 'J1_腰座回转', limits: [-90, 90] },
        value: 0,
      },
      onUpdateJointKind: async () => true,
    }),
  )
  assert.match(multiHtml, /data-multi-dof-toggle=""/)
  assert.match(multiHtml, /多轴联动/)
  assert.match(multiHtml, /data-joint-kind-select=""/)
  assert.match(multiHtml, /固定副 \(0 自由度\)/)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import ts from 'typescript'
import React from 'react'
import * as jsxRuntime from 'react/jsx-runtime'
import { renderToStaticMarkup } from 'react-dom/server'
import * as lucide from 'lucide-react'
import * as dmuTypesV2 from '../../web/dmu/types.ts'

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
    if (spec === './types') return dmuTypesV2
    if (spec in extraDeps) return extraDeps[spec]
    throw new Error(`Unexpected require in test: ${spec}`)
  }
  new Function('exports', 'require', 'module', outputText)(mod.exports, req, mod)
  return mod.exports
}

function makeFixtureDmuControl(overrides = {}) {
  const noop = () => {}
  const asyncNoop = async () => null
  const study = {
    id: 'st_1',
    project_id: 'p1',
    name: '双横臂全行程算例',
    description: '标准轮跳校核',
    study_revision: 2,
    driver_revision: 1,
    rule_revision: 2,
    precision: 'standard',
    analysis_mode: 'full_path',
    dynamics_level: 'rigid_dynamic',
    include_static_clash: true,
    include_envelope: true,
    include_disassembly: true,
    envelope_level: 'L3',
    envelope_safety_mm: 2.0,
    envelope_parts: ['arm'],
    rpm: 30,
    external_torque_nmm: 0,
    gravity_mm_s2: [0, 0, -9806.65],
    drivers: [{ joint: 0, label: '主摆臂', range: [-20, 30], steps: 21 }],
    cases: [
      { id: 'c1', name: '单轴轮跳', kind: 'single_sweep', drivers: [0], grid_steps: 7, adaptive_refine: true, enabled: true },
      { id: 'c2', name: '轮跳×转向网格', kind: 'multi_grid', drivers: [0, 1], grid_steps: 3, adaptive_refine: true, enabled: true },
    ],
    sensors: [
      { id: 's_gap', name: '摆臂间隙', kind: 'min_dynamic_gap', part_a: 'arm', part_b: 'guard', unit: 'mm', enabled: true },
      { id: 's_traj', name: '臂端轨迹', kind: 'point_trajectory', part_a: 'arm', point_a: [60, 0, 4], unit: 'mm', enabled: true },
    ],
    rules: [
      { id: 'r1', code: 'CLR-001', name: '最小动态间隙 >= 2mm', kind: 'min_clearance', scope: 'pair', part_a: 'arm', part_b: 'guard', min_val: 2.0, unit: 'mm', priority: 100, enabled: true, exempt: false },
    ],
    watched_pairs: [['arm', 'guard']],
    design_locks: { locked_parts: ['base'], hardpoints_frozen: ['arm'], hardpoint_tol_mm: 0.05, lock_driver_limits: true, lock_rules: true },
  }
  const case1 = {
    case_id: 'c1',
    name: '单轴轮跳',
    kind: 'single_sweep',
    drivers: [0],
    driver_labels: ['主摆臂'],
    units: ['deg'],
    samples_count: 3,
    solved_count: 3,
    unsolved_count: 0,
    has_collision: true,
    min_clearance_mm: 0,
    peak_overlap_mm3: 18.5,
    status: 'completed',
    events: [
      {
        id: 'ev_1',
        case_id: 'c1',
        frame_index: 2,
        kind: 'first_contact',
        severity: 'critical',
        driver_values: { '0': 27.5 },
        primary_value: 27.5,
        unit: 'deg',
        parts: ['arm', 'guard'],
        metric_value: 18.5,
        metric_unit: 'mm³',
        title: '首次动态碰撞',
        detail: '27.5° 处摆臂与限位块重叠 18.5 mm³',
      },
    ],
    spectrum: [
      { index: 0, solved: true, drivers: { '0': -20 }, min_distance_mm: 12.4, min_pair: ['arm', 'guard'], has_collision: false, overlap_mm3: 0 },
      { index: 1, solved: true, drivers: { '0': 0 }, min_distance_mm: 1.5, min_pair: ['arm', 'guard'], has_collision: false, overlap_mm3: 0 },
      { index: 2, solved: true, drivers: { '0': 27.5 }, min_distance_mm: 0, min_pair: ['arm', 'guard'], has_collision: true, overlap_mm3: 18.5 },
    ],
    grid_cells: [
      { frame_index: 0, coords: [0, 0], drivers: { '0': -20, '1': -10 }, solved: true, min_distance_mm: 8.2, has_collision: false, overlap_mm3: 0 },
      { frame_index: 1, coords: [0, 1], drivers: { '0': -20, '1': 10 }, solved: true, min_distance_mm: 1.1, has_collision: false, overlap_mm3: 0 },
      { frame_index: 2, coords: [1, 0], drivers: { '0': 20, '1': -10 }, solved: true, min_distance_mm: 0, has_collision: true, overlap_mm3: 18.5 },
      { frame_index: 3, coords: [1, 1], drivers: { '0': 20, '1': 10 }, solved: false, min_distance_mm: null, has_collision: false, overlap_mm3: 0 },
    ],
  }
  const runDetail = {
    id: 'run_002',
    seq_label: 'Run_002',
    study_id: 'st_1',
    study_name: '双横臂全行程算例',
    created_ts: 1735000000,
    execution_status: 'completed',
    validity_status: 'partially_stale',
    engineering_status: 'fail',
    stale_reasons: ['工程规则 CLR-001 门槛已更新'],
    counts: { cases: 1, solved_frames: 3, unsolved_frames: 0, static_clashes: 0, dynamic_clashes: 1, issues: 1, rules_total: 1, rules_passed: 0 },
    snapshot: {
      project_id: 'p1',
      model_version_id: 'rev1',
      study_id: 'st_1',
      study_revision: 2,
      driver_revision: 1,
      rule_revision: 2,
      geometry_hash: 'abc',
      mechanism_hash: 'def',
      input_hash: 'ghi',
      precision: 'standard',
      analysis_mode: 'full_path',
      created_at: '2026-12-25',
    },
    disclosures: ['摩擦系数默认忽略'],
    cases: [case1],
    sensors_by_case: {
      c1: [
        { id: 's_gap', name: '摆臂间隙', kind: 'min_dynamic_gap', unit: 'mm', x_values: [-20, 0, 27.5], values: [12.4, 1.5, 0], min: 0, max: 12.4, span: 12.4 },
      ],
    },
    rule_verdicts: [
      { rule_id: 'r1', code: 'CLR-001', name: '最小动态间隙 >= 2mm', kind: 'min_clearance', scope: 'pair', status: 'fail', measured: 0, required: 2, unit: 'mm', detail: '发生碰撞' },
    ],
    issues: [
      {
        id: 'iss_1',
        kind: 'dynamic_clash',
        severity: 'critical',
        case_id: 'c1',
        rule_id: 'r1',
        rule_code: 'CLR-001',
        parts: ['arm', 'guard'],
        at_pose: { '0': 27.5 },
        measured: 0,
        required: 2,
        unit: 'mm',
        summary: '27.5° 时摆臂与限位块干涉 18.5 mm³',
        recommendation: '后移限位块 3 mm',
      },
    ],
    envelopes: [
      { id: 'env_1', run_id: 'run_002', study_id: 'st_1', level: 'L3', source_parts: ['arm'], safety_margin_mm: 2, conservative: true, is_closed: true, valid_solid: true, volume_mm3: 12500, mesh_file: 'env_1.json', step_file: 'env_1.step' },
    ],
    disassembly: { all_extractable: true, trapped_parts: [], parts: [] },
    dynamics_level: 'rigid_dynamic',
    report_files: { html: 'dmu_report.html', cases_csv: 'dmu_cases.csv', curve_csvs: { c1: 'dmu_curves_c1.csv' } },
  }
  const mechanism = {
    groups: [
      { id: 'g0', leader: 'base', label: '底座', grounded: true, representative_part: 'base', members: ['base'], member_count: 1, volume_mm3: 40000 },
      { id: 'g1', leader: 'arm', label: '摆臂', grounded: false, representative_part: 'arm', members: ['arm'], member_count: 1, volume_mm3: 5000 },
    ],
    joints: [
      { index: 0, kind: 'revolute', label: '主摆臂转轴', a: 'base', b: 'arm', group_a: 'g0', group_b: 'g1', dof: 1, source_kind: 'pending_confirmation', blocking: false },
    ],
    couplings: [{ kind: 'gear', joint_a: 0, joint_b: 1, ratio: -2, label: '同步齿轮' }],
    cycles: [{ id: 'loop_1', groups: ['g0', 'g1'], joints: [0] }],
    pending_queue: [
      { index: 0, kind: 'revolute', label: '主摆臂转轴', a: 'base', b: 'arm', group_a: 'g0', group_b: 'g1', dof: 1, source_kind: 'pending_confirmation', blocking: false },
    ],
    diagnosis: { status: 'ok', dof: 1, closed_loop: true, over_constrained: 0, zero_residual: 1e-8 },
  }

  return {
    loading: false,
    executing: false,
    mechanism,
    studies: [study],
    selectedStudy: study,
    selectedStudyId: study.id,
    setSelectedStudyId: noop,
    runs: [
      { id: 'run_002', seq_label: 'Run_002', study_id: 'st_1', study_name: study.name, created_ts: 2, execution_status: 'completed', validity_status: 'partially_stale', engineering_status: 'fail' },
      { id: 'run_001', seq_label: 'Run_001', study_id: 'st_1', study_name: study.name, created_ts: 1, execution_status: 'completed', validity_status: 'valid', engineering_status: 'pass' },
    ],
    selectedRunId: 'run_002',
    runDetail,
    keepouts: [{ key: 'keepout_1', envelope_id: 'env_1', run_id: 'run_002', level: 'L3', source_parts: ['arm'], safety_margin_mm: 2 }],
    activeCase: case1,
    activeCaseId: 'c1',
    activeFrameIndex: 2,
    frameCount: 3,
    currentFrame: case1.spectrum[2],
    playing: false,
    setPlaying: noop,
    playSpeed: 1,
    setPlaySpeed: noop,
    leftTab: 'mechanism',
    setLeftTab: noop,
    rightTab: 'results',
    setRightTab: noop,
    bottomTab: 'timeline',
    setBottomTab: noop,
    bottomCollapsed: false,
    setBottomCollapsed: noop,
    inspectorTarget: { kind: 'study' },
    setInspectorTarget: noop,
    selectedIssue: null,
    setSelectedIssue: noop,
    comparison: {
      base_run_id: 'run_001',
      target_run_id: 'run_002',
      guardrail_clean: false,
      guardrail_violations: [{ kind: 'travel_range_shrunk', joint: 0, detail: '驱动副 #0 行程范围被缩小' }],
      verdict: 'guardrail_violated',
      resolved: [],
      remaining: [],
      introduced: [],
      unverified_rules: [],
      sensor_diffs: [],
      summary: { resolved_count: 1, remaining_count: 0, introduced_count: 0, unverified_count: 0, guardrail_violation_count: 1 },
    },
    comparing: false,
    generatingEnvelope: false,
    checkingTool: false,
    toolAccessResult: null,
    visibleEnvelopeIds: ['env_1'],
    toggleEnvelopeVisibility: noop,
    visibleTrajectoryIds: ['s_traj'],
    toggleTrajectoryVisibility: noop,
    visibleDfa: false,
    setVisibleDfa: noop,
    refresh: asyncNoop,
    selectRun: asyncNoop,
    selectCase: noop,
    seekFrame: noop,
    createStudy: asyncNoop,
    updateStudy: asyncNoop,
    duplicateStudy: asyncNoop,
    deleteStudy: async () => true,
    executeStudy: asyncNoop,
    cancelExecution: asyncNoop,
    compareRuns: asyncNoop,
    generateEnvelope: asyncNoop,
    checkToolAccess: asyncNoop,
    ...overrides,
  }
}

test('useDmuWorkspace pure helpers format poses, classify clearances, and build DMU AI context', async () => {
  const mod = await loadTsx('web/dmu/useDmuWorkspace.ts', {
    '../shared/types': { json: async () => ({}) },
  })
  assert.equal(mod.formatDriverPose({ '0': 27.5 }, ['主摆臂'], ['deg']), '主摆臂=27.50°')
  assert.equal(
    mod.formatDriverPose({ '43': -90 }, ['转动副 (同轴端面配合，待确认是否锁死)'], ['deg']),
    '转动副=-90.00°',
  )
  assert.equal(
    mod.pickDefaultCaseId([
      { case_id: 'c_fail', solved_count: 0, samples_count: 0 },
      { case_id: 'c_ok', solved_count: 19, samples_count: 19 },
    ]),
    'c_ok',
  )
  assert.equal(mod.classifyClearanceLevel(false, false, 5), 'unsolved')
  assert.equal(mod.classifyClearanceLevel(true, true, 0), 'clash')
  assert.equal(mod.classifyClearanceLevel(true, false, 1.2), 'warn')
  assert.equal(mod.classifyClearanceLevel(true, false, 5.0), 'safe')

  const ctrl = makeFixtureDmuControl()
  const ctx = mod.buildDmuContextPayload({
    study: ctrl.selectedStudy,
    run: ctrl.runDetail,
    activeCase: ctrl.activeCase,
    frameIndex: 2,
    currentFrame: ctrl.currentFrame,
    focusedParts: ['arm', 'guard'],
    selectedIssue: ctrl.runDetail.issues[0],
  })
  assert.equal(ctx.workspace_mode, 'dmu')
  assert.equal(ctx.run_seq_label, 'Run_002')
  assert.equal(ctx.validity_status, 'partially_stale')
  assert.deepEqual(ctx.focused_parts, ['arm', 'guard'])
})

test('DmuCommandBar renders 3 orthogonal status pills, fast re-eval label, and report link', async () => {
  const hookMod = await loadTsx('web/dmu/useDmuWorkspace.ts', { '../shared/types': { json: async () => ({}) } })
  const { DmuCommandBar } = await loadTsx('web/dmu/DmuCommandBar.tsx', { './useDmuWorkspace': hookMod })
  const html = renderToStaticMarkup(
    React.createElement(DmuCommandBar, {
      project: 'p1',
      dmu: makeFixtureDmuControl(),
      onExitDmu: () => {},
    }),
  )
  assert.match(html, /data-dmu-cmdbar=""/)
  assert.match(html, /秒级重评/)
  assert.match(html, /data-dmu-exec-pill=""/)
  assert.match(html, /data-dmu-validity-pill=""/)
  assert.match(html, /data-dmu-eng-pill=""/)
  assert.match(html, /dmu_report\.html/)
  assert.match(html, /DOF 1/)
})

test('DmuLeftDock renders mechanism, 2D SVG schematic, and study analysis tabs cleanly', async () => {
  const { JointIcon } = await loadTsx('web/assembly/JointIcon.tsx')
  const { DmuLeftDock } = await loadTsx('web/dmu/DmuLeftDock.tsx', {
    '../assembly/JointIcon': { JointIcon },
    '../shared/PrecisionUI': { DockResizer: () => null },
    '../shared/Tool': { Tool: ({ children }) => React.createElement('button', null, children) },
  })
  const baseProps = {
    leftW: 260,
    setLeftW: () => {},
    resetLeftW: () => {},
    partLabel: (k) => (k === 'base' ? '底座' : k === 'arm' ? '摆臂' : k),
    assemblyTreeNode: React.createElement('div', null, 'tree'),
    hiddenCount: 0,
    priorActive: false,
    hasPicks: false,
    partsCount: 2,
    onShowAll: () => {},
    onIsolate: () => {},
    onCollapse: () => {},
    onFocusParts: () => {},
    onInferDmu: async () => null,
    onConfirmRelations: async () => true,
    onResetRelations: async () => true,
    onAiInferRelations: () => {},
    onUpdateJointKind: async () => true,
  }

  const mechHtml = renderToStaticMarkup(
    React.createElement(DmuLeftDock, { ...baseProps, dmu: makeFixtureDmuControl({ leftTab: 'mechanism' }) }),
  )
  assert.match(mechHtml, /待确认配合 \(1\)/)
  assert.match(mechHtml, /刚体运动组 \(2\)/)
  assert.match(mechHtml, /同步齿轮/)
  assert.match(mechHtml, /loop_1/)

  const schemHtml = renderToStaticMarkup(
    React.createElement(DmuLeftDock, { ...baseProps, dmu: makeFixtureDmuControl({ leftTab: 'schematic' }) }),
  )
  assert.match(schemHtml, /dmu-schematic-svg/)
  assert.match(schemHtml, /底座/)
  assert.match(schemHtml, /摆臂/)

  const analysisHtml = renderToStaticMarkup(
    React.createElement(DmuLeftDock, {
      ...baseProps,
      project: 'p1',
      dmu: makeFixtureDmuControl({
        leftTab: 'analysis',
        runDetail: {
          ...makeFixtureDmuControl().runDetail,
          envelopes: [
            {
              id: 'env_l3_1',
              level: 'L3',
              source_parts: ['arm'],
              safety_margin_mm: 2,
              step_file: 'env_l3_1.step',
              mesh_file: 'env_l3_1.json',
            },
          ],
        },
      }),
    }),
  )
  assert.match(analysisHtml, /CLR-001/)
  assert.match(analysisHtml, /计算历史 \(2\)/)
  assert.match(analysisHtml, /env_l3_1\.step/)
})

test('DmuRightDock renders telemetry, issues, guardrail alert, and persistent AI context bar', async () => {
  const hookMod = await loadTsx('web/dmu/useDmuWorkspace.ts', { '../shared/types': { json: async () => ({}) } })
  const { DmuRightDock } = await loadTsx('web/dmu/DmuRightDock.tsx', {
    './useDmuWorkspace': hookMod,
    '../shared/PrecisionUI': { DockResizer: () => null },
  })
  const html = renderToStaticMarkup(
    React.createElement(DmuRightDock, {
      project: 'p1',
      dmu: makeFixtureDmuControl({
        rightTab: 'results',
        runDetail: {
          ...makeFixtureDmuControl().runDetail,
          issues: [
            ...makeFixtureDmuControl().runDetail.issues,
            {
              id: 'iss_unsolved',
              kind: 'unsolved_case',
              severity: 'warning',
              rule_code: '',
              parts: [],
              summary: '工况存在未闭合姿态',
              at_pose: {},
            },
          ],
          dynamics: [
            {
              joint: 43,
              kind: 'revolute',
              label: '转动副 (同轴端面)',
              peak_torque_nm: 0.238,
              peak_torque_at: -45,
              peak_bearing_force_n: 5.56,
              confidence_level: 'quasi_static_L1',
            },
          ],
        },
      }),
      parts: [
        { key: 'base', label: '底座', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' },
        { key: 'arm', label: '摆臂', color: '#888', box: [0, 0, 0, 10, 10, 10], role: 'solid' },
      ],
      picks: [],
      partLabel: (k) => (k === 'arm' ? '摆臂' : k === 'guard' ? '限位块' : k),
      rightW: 360,
      setRightW: () => {},
      resetRightW: () => {},
      aiHost: React.createElement('div', { 'data-mock-ai': '' }, 'AI_PANEL'),
      onFocusParts: () => {},
      onUpdateJointKind: async () => true,
      onSendQuickPrompt: () => {},
    }),
  )
  assert.match(html, /data-dmu-results-tab=""/)
  assert.match(html, /交给 AI 修复/)
  assert.match(html, /KIN-UNSOLVED/)
  assert.match(html, /data-dmu-dynamics-section=""/)
  assert.match(html, /0\.238 N·m/)
  assert.match(html, /5\.56 N/)
  assert.match(html, /data-dmu-guardrail-alert=""/)
  assert.match(html, /驱动副 #0 行程范围被缩小/)
  assert.match(html, /data-dmu-ai-context=""/)
  assert.match(html, /data-mock-ai=""/)
})

test('DmuBottomDeck renders timeline, XY chart, 2D heatmap grid, and cases matrix', async () => {
  const hookMod = await loadTsx('web/dmu/useDmuWorkspace.ts', { '../shared/types': { json: async () => ({}) } })
  const { DmuBottomDeck } = await loadTsx('web/dmu/DmuBottomDeck.tsx', { './useDmuWorkspace': hookMod })

  const chartHtml = renderToStaticMarkup(
    React.createElement(DmuBottomDeck, {
      dmu: makeFixtureDmuControl({ bottomTab: 'charts' }),
      partLabel: (k) => (k === 'base' ? '底座' : k === 'arm' ? '摆臂' : k),
    }),
  )
  assert.match(chartHtml, /dmu-chart-svg/)
  assert.match(chartHtml, /摆臂间隙/)

  const hmHtml = renderToStaticMarkup(
    React.createElement(DmuBottomDeck, {
      dmu: makeFixtureDmuControl({
        bottomTab: 'heatmap',
        activeCase: {
          ...makeFixtureDmuControl().activeCase,
          drivers: [0, 1],
          driver_labels: ['轮跳', '转向'],
        },
      }),
      partLabel: (k) => (k === 'base' ? '底座' : k === 'arm' ? '摆臂' : k),
    }),
  )
  assert.match(hmHtml, /data-dmu-heatmap-panel=""/)
  assert.match(hmHtml, /dmu-hm-cell clash/)
  assert.match(hmHtml, /dmu-hm-cell unsolved/)

  const casesHtml = renderToStaticMarkup(
    React.createElement(DmuBottomDeck, {
      dmu: makeFixtureDmuControl({ bottomTab: 'cases' }),
      partLabel: (k) => (k === 'base' ? '底座' : k === 'arm' ? '摆臂' : k),
    }),
  )
  assert.match(casesHtml, /data-dmu-cases-table=""/)
  assert.match(casesHtml, /单轴轮跳/)

  // Verify canonical backend `heatmap.cells` shape renders 2D parameter grid & disambiguates identical joint labels
  const backendHmHtml = renderToStaticMarkup(
    React.createElement(DmuBottomDeck, {
      dmu: makeFixtureDmuControl({
        bottomTab: 'heatmap',
        activeCase: {
          ...makeFixtureDmuControl().activeCase,
          kind: 'multi_grid',
          drivers: [9, 12],
          driver_labels: ['转动副 (同轴+端面)', '转动副 (同轴+端面)'],
          units: ['deg', 'deg'],
          grid_cells: undefined,
          heatmap: {
            drivers: [9, 12],
            labels: ['转动副 (同轴+端面)', '转动副 (同轴+端面)'],
            units: ['deg', 'deg'],
            cells: [
              { frame_index: 0, values: [-45, -45], solved: true, has_collision: false, min_distance_mm: 7.9, overlap_mm3: 0 },
              { frame_index: 1, values: [-45, 45], solved: true, has_collision: true, min_distance_mm: 0, overlap_mm3: 12.5 },
              { frame_index: 2, values: [45, -45], solved: false, has_collision: false, min_distance_mm: null, overlap_mm3: 0 },
              { frame_index: 3, values: [45, 45], solved: true, has_collision: false, min_distance_mm: 4.2, overlap_mm3: 0 },
            ],
          },
        },
      }),
      partLabel: (k) => k,
    }),
  )
  assert.match(backendHmHtml, /data-dmu-heatmap-grid=""/)
  assert.match(backendHmHtml, /J9 · 转动副/)
  assert.match(backendHmHtml, /J12 · 转动副/)
  assert.match(backendHmHtml, /data-heatmap-frame="1"/)
  assert.match(backendHmHtml, /dmu-hm-cell clash/)
  assert.match(backendHmHtml, /dmu-hm-cell unsolved/)
  assert.match(backendHmHtml, /data-dmu-frame-readout=""/)
})

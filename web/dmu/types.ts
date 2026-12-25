/** TypeScript contracts for the EasyCAD Studio DMU Professional Workspace (Study + Immutable Run V2). */
import type { Point } from '../shared/types'

export type WorkspaceMode = 'design' | 'dmu'

export type PrecisionTier = 'fast' | 'standard' | 'exact'
export type AnalysisMode = 'hard_stop' | 'full_path' | 'extrema_search'
export type DynamicsLevel = 'kinematic' | 'quasi_static' | 'rigid_dynamic' | 'flexible_planned'

export type ExecutionStatus = 'not_run' | 'running' | 'completed' | 'partial' | 'cancelled' | 'failed'
export type ValidityStatus =
  | 'not_run'
  | 'running'
  | 'valid'
  | 'partially_stale'
  | 'stale'
  | 'pending_confirmation'
  | 'failed'
export type EngineeringStatus = 'pass' | 'warning' | 'fail' | 'unverified'

export type DmuLeftTab = 'assembly' | 'mechanism' | 'schematic' | 'analysis'
export type DmuRightTab = 'properties' | 'results' | 'ai'
export type DmuBottomTab = 'timeline' | 'charts' | 'heatmap' | 'cases'

export interface DmuDriverSpec {
  joint: number
  label: string
  range?: [number, number] | null
  law?: 'linear' | 'sine' | 'table'
  steps: number
  max_step?: number | null
}

export interface DmuLoadCase {
  id: string
  name: string
  kind: 'single_sweep' | 'multi_grid' | 'discrete_pose'
  drivers: number[]
  values?: Record<string, number> | null
  ranges?: Record<string, [number, number]> | null
  grid_steps: number
  adaptive_refine: boolean
  enabled: boolean
}

export type SensorKind =
  | 'point_distance'
  | 'point_plane_distance'
  | 'plane_distance'
  | 'axis_angle'
  | 'relative_rotation'
  | 'relative_translation'
  | 'directional_displacement'
  | 'point_trajectory'
  | 'body_pose'
  | 'min_dynamic_gap'
  | 'expression'

export interface DmuSensor {
  id: string
  name: string
  kind: SensorKind
  part_a?: string | null
  part_b?: string | null
  point_a?: Point | null
  point_b?: Point | null
  plane_origin?: Point | null
  plane_normal?: Point | null
  axis_a?: Point | null
  axis_b?: Point | null
  direction?: Point | null
  expression?: string | null
  unit: string
  enabled: boolean
}

export type RuleKind =
  | 'min_clearance'
  | 'max_swing_angle'
  | 'stroke_range'
  | 'no_clash'
  | 'hardpoints_frozen'
  | 'sensor_bound'

export type RuleScope = 'template' | 'global' | 'category' | 'pair' | 'case_pair' | 'sensor'

export interface DmuRule {
  id: string
  code: string
  name: string
  kind: RuleKind
  scope: RuleScope
  part_a?: string | null
  part_b?: string | null
  category_a?: string | null
  category_b?: string | null
  case_id?: string | null
  sensor_id?: string | null
  joint_index?: number | null
  min_val?: number | null
  max_val?: number | null
  unit: string
  priority: number
  enabled: boolean
  exempt: boolean
  exempt_kind?: string
  exempt_reason?: string
}

export interface DmuDesignLocks {
  locked_parts: string[]
  hardpoints_frozen: string[]
  hardpoint_tol_mm: number
  lock_driver_limits: boolean
  lock_rules: boolean
}

export interface DmuStudy {
  id: string
  project_id: string
  name: string
  description: string
  study_revision: number
  driver_revision: number
  rule_revision: number
  precision: PrecisionTier
  analysis_mode: AnalysisMode
  dynamics_level: DynamicsLevel
  include_static_clash: boolean
  include_envelope: boolean
  include_disassembly: boolean
  envelope_level: 'L1' | 'L2' | 'L3'
  envelope_safety_mm: number
  envelope_parts: string[]
  rpm: number
  external_torque_nmm: number
  gravity_mm_s2: Point
  drivers: DmuDriverSpec[]
  cases: DmuLoadCase[]
  sensors: DmuSensor[]
  rules: DmuRule[]
  watched_pairs: Array<[string, string]>
  design_locks: DmuDesignLocks
  created_at?: number
  updated_at?: number
}

export interface MechanismGroup {
  id: string
  leader: string
  label: string
  grounded: boolean
  representative_part: string
  members: string[]
  member_count: number
  volume_mm3: number
}

export interface MechanismJointEdge {
  index: number
  kind: string
  label: string
  a: string
  b: string
  group_a: string
  group_b: string
  origin?: Point | null
  axis?: Point | null
  limits?: [number, number] | null
  dof: number
  source_kind: 'native' | 'confirmed' | 'pending_confirmation'
  confidence?: number | null
  ambiguity?: string | null
  candidates?: Array<{ kind: string; confidence?: number; reason?: string } | string>
  blocking: boolean
}

export interface MechanismCycle {
  id: string
  groups: string[]
  joints: number[]
}

export interface MechanismGraphData {
  groups: MechanismGroup[]
  part_to_group?: Record<string, string>
  joints: MechanismJointEdge[]
  couplings: Array<{
    kind: string
    joint_a: number
    joint_b: number
    ratio?: number
    pitch_mm?: number
    label?: string
  }>
  cycles: MechanismCycle[]
  pending_queue: MechanismJointEdge[]
  overridden?: boolean
  has_native_assembly?: boolean
  diagnosis?: {
    status: string
    dof: number
    closed_loop: boolean
    over_constrained: number
    zero_residual: number
    blocking_joints?: Array<{ index: number; label?: string; kind?: string }>
  } | null
}

export interface StaticClashPair {
  a: string
  b: string
  classification: 'hard_clash' | 'allowed_interference' | 'tight_clearance' | 'normal_contact'
  overlap_mm3: number
  distance_mm: number
  required_gap_mm?: number
  bbox_span_mm?: Point | null
  min_separation_vector_mm?: Point | null
  directional_retreat_mm?: { axis: string; distance_mm: number } | null
  nearest_points_mm?: [Point, Point] | null
  mesh?: string | null
  reason?: string
}

export interface DmuEventRecord {
  id: string
  case_id: string
  frame_index: number
  kind:
    | 'first_contact'
    | 'peak_overlap'
    | 'min_clearance'
    | 'hard_stop'
    | 'singularity'
    | 'unsolved_pose'
    | 'rule_violation'
  severity: 'critical' | 'warning' | 'info'
  driver_values: Record<string, number>
  primary_value?: number | null
  unit: string
  parts: string[]
  metric_value?: number | null
  metric_unit: string
  overlap_mm3?: number | null
  bbox_span_mm?: number[] | null
  min_separation_vector_mm?: number[] | null
  nearest_points_mm?: [Point, Point] | null
  mesh?: string | null
  title: string
  detail: string
}

export interface DmuSpectrumFrame {
  index?: number
  solved: boolean
  drivers: Record<string, number>
  primary?: number | null
  min_distance_mm?: number | null
  min_pair?: [string, string] | null
  nearest_points_mm?: [Point, Point] | null
  has_collision: boolean
  overlap_mm3: number
  overlaps?: Array<{ a: string; b: string; overlap_mm3: number; bbox_span_mm?: number[] }>
  cluster_poses?: Record<string, number[]>
}

export interface DmuGridCell {
  frame_index: number
  coords: number[]
  drivers: Record<string, number>
  solved: boolean
  min_distance_mm?: number | null
  min_pair?: [string, string] | null
  has_collision: boolean
  overlap_mm3: number
}

export interface DmuHeatmapCell {
  frame_index: number
  values: number[]
  solved: boolean
  min_distance_mm?: number | null
  min_pair?: [string, string] | null
  has_collision: boolean
  overlap_mm3: number
}

export interface DmuHeatmapPayload {
  drivers: number[]
  labels?: string[]
  units?: string[]
  axes?: number[][]
  total_cells?: number
  cells: DmuHeatmapCell[]
}

export interface DmuCaseResult {
  case_id: string
  name: string
  kind: 'single_sweep' | 'multi_grid' | 'discrete_pose'
  drivers: number[]
  driver_labels?: string[]
  units?: string[]
  limits?: Array<[number, number]>
  axes?: number[][]
  prescribed_kinematic_path?: boolean
  samples_count: number
  solved_count: number
  unsolved_count: number
  max_observed_step?: number
  unverified_intervals?: Array<{ from: number; to: number; reason: string }>
  has_collision: boolean
  min_clearance_mm?: number | null
  min_clearance_at?: Record<string, number> | null
  min_clearance_pair?: [string, string] | null
  peak_overlap_mm3?: number
  events: DmuEventRecord[]
  spectrum?: DmuSpectrumFrame[]
  grid_cells?: DmuGridCell[]
  heatmap?: DmuHeatmapPayload | null
  frame_cache?: {
    case_id: string
    frame_count: number
    cluster_count: number
    total_bytes: number
  }
  status: string
  error?: string
}

export interface DmuSensorResult {
  id: string
  name: string
  kind: SensorKind
  part_a?: string | null
  part_b?: string | null
  unit: string
  x_values: Array<number | null>
  values: Array<number | null>
  min?: number | null
  max?: number | null
  span?: number | null
  min_frame?: number | null
  max_frame?: number | null
  min_at?: Record<string, number> | null
  max_at?: Record<string, number> | null
  trajectory_mm?: Array<Point | null>
  arc_length_mm?: number
  euler_rpy_deg?: Array<Point | null>
  error?: string
}

export interface DmuRuleVerdict {
  rule_id: string
  code: string
  name: string
  kind: RuleKind
  scope: RuleScope
  status: 'pass' | 'fail' | 'warning' | 'exempt' | 'unverified'
  measured?: number | null
  required?: number | null
  unit: string
  parts?: string[]
  case_id?: string | null
  at_pose?: Record<string, number> | null
  detail: string
}

export interface DmuIssueRecord {
  id: string
  kind: 'hard_clash' | 'dynamic_clash' | 'tight_clearance' | 'rule_violation' | 'unsolved_case' | 'trapped_part'
  severity: 'critical' | 'warning'
  case_id?: string | null
  rule_id?: string | null
  rule_code: string
  parts: string[]
  at_pose: Record<string, number>
  measured?: number | null
  required?: number | null
  unit: string
  summary: string
  recommendation: string
}

export interface DmuEnvelopeRecord {
  id: string
  run_id: string
  study_id: string
  case_id?: string | null
  level: 'L1' | 'L2' | 'L3'
  source_parts: string[]
  safety_margin_mm: number
  conservative: boolean
  is_closed: boolean
  valid_solid: boolean
  volume_mm3?: number | null
  bounds_mm?: [Point, Point] | null
  mesh_file?: string | null
  step_file?: string | null
  mounted_keepout_key?: string | null
  neighbor_clearances?: Array<{ part: string; clearance_to_envelope_mm: number }>
}

export interface DmuRunSummary {
  id: string
  seq_label: string
  study_id: string
  study_name: string
  model_version_id?: string
  created_ts: number
  duration_ms?: number
  execution_status: ExecutionStatus
  validity_status: ValidityStatus
  engineering_status: EngineeringStatus
  stale_reasons?: string[]
  reused_frames_from?: string | null
  counts?: {
    cases?: number
    solved_frames?: number
    unsolved_frames?: number
    static_clashes?: number
    dynamic_clashes?: number
    issues?: number
    rules_total?: number
    rules_passed?: number
  }
}

export interface DmuRunDetail extends DmuRunSummary {
  snapshot: {
    project_id: string
    model_version_id: string
    study_id: string
    study_revision: number
    driver_revision: number
    rule_revision: number
    geometry_hash: string
    mechanism_hash: string
    input_hash: string
    precision: PrecisionTier
    analysis_mode: AnalysisMode
    created_at: string
  }
  disclosures: string[]
  static_clash?: {
    hard_clashes: StaticClashPair[]
    allowed_interferences: StaticClashPair[]
    tight_clearances: StaticClashPair[]
    normal_contacts: StaticClashPair[]
    pairs?: StaticClashPair[]
  } | null
  cases: DmuCaseResult[]
  sensors_by_case: Record<string, DmuSensorResult[]>
  rule_verdicts: DmuRuleVerdict[]
  issues: DmuIssueRecord[]
  envelopes: DmuEnvelopeRecord[]
  disassembly?: {
    all_extractable: boolean
    trapped_parts: string[]
    parts: Array<{
      key: string
      extractable: boolean
      sequence_step?: number | null
      origin: Point
      best_direction?: Point | null
      clearance_travel_mm?: number | null
      blocking_parts?: string[]
    }>
  } | null
  dynamics?: Array<{
    joint: number
    kind?: string
    label?: string
    unit?: string
    peak_torque_nm?: number
    peak_torque_nmm?: number
    peak_torque_at?: number
    peak_force_n?: number
    peak_force_at?: number
    peak_bearing_force_n?: number
    peak_bearing_at?: number
    peak_reaction_force_n?: number
    peak_power_w?: number
    confidence_level?: string
    error?: string
  }>
  dynamics_level: DynamicsLevel
  report_files?: {
    json?: string
    html?: string
    cases_csv?: string
    curve_csvs?: Record<string, string>
  }
}

export interface DmuComparison {
  base_run_id: string
  target_run_id: string
  base_version?: string
  target_version?: string
  guardrail_clean: boolean
  guardrail_violations: Array<{ kind: string; part?: string; joint?: number; rule_id?: string; detail: string }>
  verdict: 'pass' | 'fail' | 'warning' | 'unverified' | 'guardrail_violated'
  resolved: DmuIssueRecord[]
  remaining: DmuIssueRecord[]
  introduced: DmuIssueRecord[]
  unverified_rules: DmuRuleVerdict[]
  sensor_diffs: Array<{
    sensor_key: string
    name: string
    unit: string
    base_min: number
    target_min: number
    delta_min: number
    base_max?: number | null
    target_max?: number | null
    delta_max?: number | null
  }>
  summary: {
    resolved_count: number
    remaining_count: number
    introduced_count: number
    unverified_count: number
    guardrail_violation_count: number
  }
}

export interface DmuToolAccessResult {
  target_part: string
  tool_kind: 'wrench_sector' | 'socket'
  origin: Point
  axis: Point
  head_radius_mm: number
  tool_length_mm: number
  sweep_deg: number
  approach_axis: Point
  best_start_angle_deg: number
  accessible: boolean
  blockers: Array<{ part: string; overlap_mm3: number }>
}

export type DmuInspectorTarget =
  | { kind: 'study' }
  | { kind: 'locks' }
  | { kind: 'joint'; index: number }
  | { kind: 'case'; id: string }
  | { kind: 'sensor'; id?: string }
  | { kind: 'rule'; id?: string }
  | { kind: 'envelope' }
  | { kind: 'tool' }

export interface DmuContextPayload {
  workspace_mode: 'dmu'
  study_id?: string
  study_name?: string
  run_id?: string
  run_seq_label?: string
  validity_status?: ValidityStatus
  engineering_status?: EngineeringStatus
  case_id?: string
  case_name?: string
  frame_index?: number
  driver_values?: Record<string, number>
  min_distance_mm?: number | null
  focused_parts?: string[]
  selected_issue?: DmuIssueRecord | null
  design_locks?: DmuDesignLocks | null
}

export const VALIDITY_LABELS: Record<ValidityStatus, string> = {
  not_run: '未运行',
  running: '计算中',
  valid: '结果有效',
  partially_stale: '部分过期 · 可秒级重评',
  stale: '已过期 · 需重算',
  pending_confirmation: '含待确认配合',
  failed: '计算失败',
}

export const ENGINEERING_LABELS: Record<EngineeringStatus, string> = {
  pass: '工程通过',
  warning: '存在预警',
  fail: '未通过',
  unverified: '未核实',
}

export const EXECUTION_LABELS: Record<ExecutionStatus, string> = {
  not_run: '未执行',
  running: '求解中',
  completed: '已完成',
  partial: '部分闭合',
  cancelled: '已中止',
  failed: '执行异常',
}

export const SENSOR_KIND_LABELS: Record<SensorKind, string> = {
  min_dynamic_gap: '最小动态间隙 (B-Rep)',
  point_distance: '点到点距离',
  point_plane_distance: '点到基准面距离',
  plane_distance: '面到面法向距离',
  axis_angle: '轴线空间夹角',
  relative_rotation: '零件相对转角',
  relative_translation: '零件相对伸缩量',
  directional_displacement: '指定方向位移 (跳动/行程)',
  point_trajectory: '空间点三维轨迹',
  body_pose: '刚体三维姿态 (RPY)',
  expression: '自定义工程表达式',
}

export const RULE_KIND_LABELS: Record<RuleKind, string> = {
  min_clearance: '最小动态/静态间隙 ≥',
  no_clash: '全过程零硬干涉',
  max_swing_angle: '最大摆角限值 ≤',
  stroke_range: '运动行程范围',
  hardpoints_frozen: '安装硬点零漂移',
  sensor_bound: '测量传感器上下限',
}

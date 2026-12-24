/** Shared DMU report types and pure kinematic scrubber helpers (heatmap, magnetic hard-stop snap, pose chip). */
import type { Point } from '../shared/types'

export type DmuSingularity = {
  joint: number
  label: string
  at_value: number
  unit: string
  kind: 'kinematic_lockout' | 'dead_center'
  min_singular_value?: number
  detail: string
}

export type MechanismDiagnosis = {
  dof: number
  joint_variables: number
  constraint_equations: number
  jacobian_rank: number
  over_constrained: number
  closed_loop: boolean
  zero_residual: number
  min_singular_value?: number | null
  condition_number?: number | null
  singularities: DmuSingularity[]
  status: 'ok' | 'warning' | 'conflict' | 'empty'
  issues?: string[]
}

export type DmuHardStop = {
  value: number
  hit_value: number
  unit: string
  clearance_mm: number | null
  pair: [string, string] | null
  contact_point_mm: Point | null
  direction: 'positive' | 'negative'
}

export type DmuSpectrumSample = {
  value: number
  min_distance_mm: number | null
  min_pair: [string, string] | null
  nearest_points_mm: [Point, Point] | null
  has_collision: boolean
  overlap_count: number
  overlaps: Array<{ a: string; b: string; overlap_mm3: number }>
}

export type DmuTightClearance = {
  a: string
  b: string
  distance_mm: number
  required_mm: number
  deficit_mm: number
  at_value?: number
  at_values?: number[]
}

export type DmuCoupledSweep = {
  drivers: number[]
  labels?: string[]
  units?: string[]
  limits?: [number, number][]
  grid_steps?: number
  samples_count?: number
  unsolved_count?: number
  has_collision?: boolean
  min_clearance_mm?: number | null
  worst_pose?: number[] | null
  min_clearance_pair?: [string, string] | null
  collisions?: Array<{ values: number[]; overlaps: Array<{ a: string; b: string; overlap_mm3: number }> }>
  tight_clearances?: DmuTightClearance[]
  error?: string
}

export type DmuSweepResult = {
  joint: number
  kind: string
  label: string
  limits: [number, number]
  unit: string
  samples_count: number
  has_collision: boolean
  tight_clearances?: DmuTightClearance[]
  min_clearance_mm: number | null
  min_clearance_at: number | null
  min_clearance_pair: [string, string] | null
  hard_stops: DmuHardStop[]
  overlap_meshes: Array<{ value: number; unit: string; overlap_mm3: number; mesh: string }>
  envelope_mesh?: string | null
  max_pos_residual_mm: number
  max_rot_residual_rad: number
  spectrum: DmuSpectrumSample[]
  targets?: Array<{ kind: string; actual?: number | null; met?: boolean; mm?: number; value?: number }>
  error?: string
}

export type DmuDisassemblyPart = {
  key: string
  grounded: boolean
  extractable: boolean
  sequence_step?: number | null
  prerequisite_parts?: string[]
  best_direction: Point | null
  clearance_travel_mm: number | null
  origin: Point
  blocked_by: Array<{ direction: Point; blocker: string; blocked_at_mm: number }>
}

export type DmuDisassemblyResult = {
  parts: DmuDisassemblyPart[]
  all_extractable: boolean
  trapped_parts: string[]
  disassembly_sequence?: Array<{ step: number; keys: string[] }>
}

export type DmuDynamicsPoint = {
  value: number
  drive_torque_nmm: number
  drive_torque_nm: number
  drive_force_n: number
  bearing_force_n: number
  bearing_moment_nmm: number
  power_w: number
}

export type DmuDynamicsResult = {
  solver: string
  joint: number
  kind: string
  label: string
  limits: [number, number]
  unit: string
  peak_torque_nmm: number
  peak_torque_nm: number
  peak_torque_at: number
  peak_force_n: number
  peak_force_at: number
  peak_bearing_force_n: number
  peak_bearing_at: number
  peak_power_w: number
  equilibrium_positions: number[]
  curve: DmuDynamicsPoint[]
  assumptions: {
    gravity_mm_s2: number[]
    rpm: number
    external_torque_nmm: number
    friction: string
    density_note: string
  }
  error?: string
}

export type DmuProgress = {
  phase?: string
  stage?: string
  joint?: number
  label?: string
  value?: number
  unit?: string
  samples?: number
  fraction?: number
  detail?: string
}

export type DmuReport = {
  status: 'done' | 'partial' | 'not_run' | 'running' | 'cancelled' | 'error'
  version?: string
  generated_at?: number
  progress?: DmuProgress | null
  diagnosis?: MechanismDiagnosis | null
  sweeps?: DmuSweepResult[]
  disassembly?: DmuDisassemblyResult | null
  dynamics?: DmuDynamicsResult[]
  coupled_sweep?: DmuCoupledSweep | null
  invalid?: string[]
}

export type InferredJoint = {
  a: string
  b: string
  kind: string
  label: string
  origin?: Point
  axis?: Point
  limits?: [number, number]
  status: 'inferred'
  confidence: number
  ambiguity?: string
  ambiguous_kinds?: string[]
  evidence: Array<Record<string, unknown>>
}

export type InferredAssembly = {
  grounded: string[]
  joints: InferredJoint[]
  redundant_candidates?: Array<Record<string, unknown>>
  repeated_mechanisms?: Array<Record<string, unknown>>
  constraints: Array<Record<string, unknown>>
  preview_diagnosis?: MechanismDiagnosis | null
  unlinked_count?: number
  has_native_assembly?: boolean
  summary: { parts: number; contacts: number; redundant?: number; ambiguous?: number; grounded_reason?: string }
}

export type DmuRunOptions = {
  joint?: number | null
  sweep?: boolean
  find_stop?: boolean
  envelope?: boolean
  disassembly?: boolean
  dynamics?: { rpm?: number; external_torque_nmm?: number } | null
  min_gap_mm?: number
  max_step?: number | null
  coupled_joints?: number[] | null
}

/** Apply magnetic hard-stop damping unless bypassed (e.g. holding Alt or snap disabled). */
export function applyHardStopSnap(
  desired: number,
  hardStops: DmuHardStop[],
  snapEnabled: boolean,
  bypass: boolean,
): { value: number; snappedStop: DmuHardStop | null } {
  if (!snapEnabled || bypass || !hardStops.length) {
    return { value: desired, snappedStop: null }
  }
  for (const stop of hardStops) {
    if (stop.direction === 'positive' && desired >= stop.value) {
      return { value: stop.value, snappedStop: stop }
    }
    if (stop.direction === 'negative' && desired <= stop.value) {
      return { value: stop.value, snappedStop: stop }
    }
  }
  return { value: desired, snappedStop: null }
}

export type HeatmapSegment = {
  startPct: number
  endPct: number
  level: 'safe' | 'warn' | 'collision'
}

/** Build normalized [0..100%] heatmap segments from a swept DMU clearance spectrum. */
export function buildHeatmapSegments(
  spectrum: DmuSpectrumSample[],
  range: [number, number],
  warnThresholdMm = 2.0,
): HeatmapSegment[] {
  if (spectrum.length < 2) return []
  const [lo, hi] = range
  const span = Math.max(1e-6, hi - lo)
  const segments: HeatmapSegment[] = []
  for (let i = 0; i < spectrum.length - 1; i++) {
    const a = spectrum[i]
    const b = spectrum[i + 1]
    const startPct = Math.max(0, Math.min(100, ((a.value - lo) / span) * 100))
    const endPct = Math.max(startPct, Math.min(100, ((b.value - lo) / span) * 100))
    const minD = Math.min(a.min_distance_mm ?? Infinity, b.min_distance_mm ?? Infinity)
    const level: HeatmapSegment['level'] =
      a.has_collision || b.has_collision
        ? 'collision'
        : minD < warnThresholdMm
          ? 'warn'
          : 'safe'
    const prev = segments[segments.length - 1]
    if (prev && prev.level === level && Math.abs(prev.endPct - startPct) < 0.05) {
      prev.endPct = endPct
    } else {
      segments.push({ startPct, endPct, level })
    }
  }
  return segments
}

/** Format a pose-bound issue chip text for DesignPanel composer insertion. */
export function formatPoseIssueChip({
  jointLabel,
  value,
  unit,
  pairLabels,
  clearanceMm,
  hasCollision,
}: {
  jointLabel: string
  value: number
  unit: string
  pairLabels?: [string, string] | null
  clearanceMm?: number | null
  hasCollision?: boolean
}): string {
  const u = unit === 'deg' ? '°' : ` ${unit}`
  const pairText = pairLabels ? `${pairLabels[0]}↔${pairLabels[1]}` : '当前姿态'
  const stateText = hasCollision
    ? '干涉'
    : clearanceMm != null
      ? `间隙 ${clearanceMm.toFixed(2)}mm`
      : '工况异常'
  return `@DMU[${jointLabel}=${value.toFixed(2)}${u} | ${pairText} ${stateText}] `
}

/** Parse structured `dmu-prompt` block payload emitted by AI. */
export function parseDmuPromptBlock(raw: string): {
  kind: 'verify' | 'infer'
  summary: string
  joints?: number
} | null {
  try {
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return null
    const kind = parsed.kind === 'infer' ? 'infer' : 'verify'
    const summary = typeof parsed.summary === 'string' && parsed.summary.trim()
      ? parsed.summary.trim()
      : kind === 'infer'
        ? '当前装配尚未定义运动副，是否先自动识别几何配合？'
        : '检测到运动机构，是否执行自动 DMU 全行程核验？'
    return {
      kind,
      summary,
      joints: typeof parsed.joints === 'number' ? parsed.joints : undefined,
    }
  } catch {
    return null
  }
}

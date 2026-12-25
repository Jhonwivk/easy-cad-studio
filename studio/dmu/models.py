"""First-class engineering data models for the DMU workspace (Study + Immutable Run architecture).

Separates three orthogonal states on every Run:
1. execution_status: running | completed | partial | cancelled | failed
2. validity_status:  valid | partially_stale | stale | pending_confirmation | not_run
3. engineering_status: pass | warning | fail | unverified
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

Point3 = tuple[FiniteFloat, FiniteFloat, FiniteFloat]

PrecisionTier = Literal["fast", "standard", "exact"]
AnalysisMode = Literal["hard_stop", "full_path", "extrema_search"]
DynamicsLevel = Literal["kinematic", "quasi_static", "rigid_dynamic", "flexible_planned"]

ExecutionStatus = Literal["not_run", "running", "completed", "partial", "cancelled", "failed"]
ValidityStatus = Literal["not_run", "running", "valid", "partially_stale", "stale", "pending_confirmation", "failed"]
EngineeringStatus = Literal["pass", "warning", "fail", "unverified"]


class DmuDriverSpec(BaseModel):
    model_config = ConfigDict(extra="allow")
    joint: int = Field(ge=0)
    label: str = ""
    range: tuple[FiniteFloat, FiniteFloat] | None = None
    law: Literal["linear", "sine", "table"] = "linear"
    keyframes: list[tuple[FiniteFloat, FiniteFloat]] | None = None
    steps: int = Field(default=37, ge=2, le=3601)
    max_step: FiniteFloat | None = Field(default=None, gt=0)


class DmuLoadCase(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    kind: Literal["single_sweep", "multi_grid", "discrete_pose"] = "single_sweep"
    drivers: list[int] = Field(default_factory=list)
    values: dict[str, FiniteFloat] | None = None
    ranges: dict[str, tuple[FiniteFloat, FiniteFloat]] | None = None
    grid_steps: int = Field(default=9, ge=2, le=101)
    adaptive_refine: bool = True
    enabled: bool = True


SensorKind = Literal[
    "point_distance",
    "point_plane_distance",
    "plane_distance",
    "axis_angle",
    "relative_rotation",
    "relative_translation",
    "directional_displacement",
    "point_trajectory",
    "body_pose",
    "min_dynamic_gap",
    "expression",
]


class DmuSensor(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    kind: SensorKind
    part_a: str | None = None
    part_b: str | None = None
    point_a: Point3 | None = None
    point_b: Point3 | None = None
    plane_origin: Point3 | None = None
    plane_normal: Point3 | None = None
    axis_a: Point3 | None = None
    axis_b: Point3 | None = None
    direction: Point3 | None = None
    expression: str | None = None
    unit: str = "mm"
    enabled: bool = True


RuleKind = Literal[
    "min_clearance",
    "max_swing_angle",
    "stroke_range",
    "no_clash",
    "hardpoints_frozen",
    "sensor_bound",
]

RuleScope = Literal["template", "global", "category", "pair", "case_pair", "sensor"]


class DmuRule(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    code: str = ""
    name: str
    kind: RuleKind = "min_clearance"
    scope: RuleScope = "pair"
    part_a: str | None = None
    part_b: str | None = None
    category_a: str | None = None
    category_b: str | None = None
    case_id: str | None = None
    sensor_id: str | None = None
    joint_index: int | None = None
    min_val: FiniteFloat | None = None
    max_val: FiniteFloat | None = None
    unit: str = "mm"
    priority: int = 10
    enabled: bool = True
    exempt: bool = False
    exempt_kind: str = ""
    exempt_reason: str = ""


class DmuDesignLocks(BaseModel):
    model_config = ConfigDict(extra="allow")
    locked_parts: list[str] = Field(default_factory=list)
    hardpoints_frozen: list[str] = Field(default_factory=list)
    hardpoint_tol_mm: FiniteFloat = Field(default=0.05, ge=0.0)
    lock_driver_limits: bool = True
    lock_rules: bool = True


class DmuStudy(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    project_id: str
    name: str
    description: str = ""
    study_revision: int = 1
    driver_revision: int = 1
    rule_revision: int = 1
    precision: PrecisionTier = "standard"
    analysis_mode: AnalysisMode = "full_path"
    dynamics_level: DynamicsLevel = "kinematic"
    include_static_clash: bool = True
    include_envelope: bool = False
    include_disassembly: bool = False
    envelope_level: Literal["L1", "L2", "L3"] = "L1"
    envelope_safety_mm: FiniteFloat = Field(default=0.0, ge=0.0)
    envelope_parts: list[str] = Field(default_factory=list)
    rpm: FiniteFloat = Field(default=0.0, ge=0.0)
    external_torque_nmm: FiniteFloat = 0.0
    gravity_mm_s2: Point3 = (0.0, 0.0, -9806.65)
    drivers: list[DmuDriverSpec] = Field(default_factory=list)
    cases: list[DmuLoadCase] = Field(default_factory=list)
    sensors: list[DmuSensor] = Field(default_factory=list)
    rules: list[DmuRule] = Field(default_factory=list)
    watched_pairs: list[tuple[str, str]] = Field(default_factory=list)
    design_locks: DmuDesignLocks = Field(default_factory=DmuDesignLocks)
    created_at: float = 0.0
    updated_at: float = 0.0


class DmuRunSnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")
    project_id: str
    model_version_id: str
    study_id: str
    study_revision: int
    mechanism_revision: int = 1
    driver_revision: int = 1
    rule_revision: int = 1
    geometry_hash: str
    mechanism_hash: str
    input_hash: str
    kinematic_hash: str = ""
    solver_version: str = "easycad-dmu-2.0"
    computation_tolerance: FiniteFloat = 1e-6
    precision: PrecisionTier = "standard"
    analysis_mode: AnalysisMode = "full_path"
    units: str = "mm/deg"
    study_snapshot: dict[str, Any] = Field(default_factory=dict)
    locked_fingerprints: dict[str, Any] = Field(default_factory=dict)
    baseline_connectors: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class DmuEvent(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    case_id: str
    frame_index: int = 0
    kind: Literal[
        "first_contact",
        "peak_overlap",
        "min_clearance",
        "hard_stop",
        "singularity",
        "unsolved_pose",
        "rule_violation",
    ]
    severity: Literal["critical", "warning", "info"] = "warning"
    driver_values: dict[str, float] = Field(default_factory=dict)
    primary_value: float | None = None
    unit: str = "deg"
    parts: list[str] = Field(default_factory=list)
    metric_value: float | None = None
    metric_unit: str = "mm"
    overlap_mm3: float | None = None
    bbox_span_mm: list[float] | None = None
    min_separation_vector_mm: list[float] | None = None
    nearest_points_mm: list[list[float]] | None = None
    mesh: str | None = None
    title: str = ""
    detail: str = ""


class DmuIssue(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    kind: Literal["hard_clash", "dynamic_clash", "tight_clearance", "rule_violation", "unsolved_case", "trapped_part"]
    severity: Literal["critical", "warning"] = "critical"
    case_id: str | None = None
    rule_id: str | None = None
    rule_code: str = ""
    parts: list[str] = Field(default_factory=list)
    at_pose: dict[str, float] = Field(default_factory=dict)
    measured: float | None = None
    required: float | None = None
    unit: str = "mm"
    summary: str = ""
    recommendation: str = ""


class DmuEnvelopeMeta(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    run_id: str
    study_id: str
    case_id: str | None = None
    level: Literal["L1", "L2", "L3"] = "L1"
    source_parts: list[str] = Field(default_factory=list)
    driver_ranges: dict[str, list[float]] = Field(default_factory=dict)
    precision: PrecisionTier = "standard"
    safety_margin_mm: float = 0.0
    conservative: bool = False
    is_closed: bool = False
    valid_solid: bool = False
    volume_mm3: float | None = None
    bounds_mm: list[list[float]] | None = None
    mesh_file: str | None = None
    step_file: str | None = None
    source_version_id: str = ""
    source_geometry_hash: str = ""
    mounted_keepout_key: str | None = None
    created_at: float = 0.0

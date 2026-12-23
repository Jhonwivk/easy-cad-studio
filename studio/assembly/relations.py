"""Assembly evidence and rigid kinematics, independent of model authoring.

Inputs are versioned instance keys, world-space zero frames in mm and degrees,
and optionally pairs of exact face references. Outputs are checks and pose deltas.
No inference from part names, collision assumptions, force or compliance model.
"""

import json
from math import radians
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError
from scipy.spatial.transform import Rotation

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
DOF = {"rigid": 0, "revolute": 1, "slider": 1, "cylindrical": 2, "ball": 3, "planar": 3}
TOL = 1e-5


class Link(BaseModel):
    model_config = ConfigDict(extra="allow")
    a: str
    b: str
    label: str = ""


class Joint(Link):
    kind: Literal["rigid", "revolute", "slider", "cylindrical", "ball", "planar"]
    origin: Vector | None = None
    axis: Vector | None = None
    limits: tuple[FiniteFloat, FiniteFloat] | None = None
    status: Literal["declared", "inferred", "confirmed"] | None = None


class Mate(Link):
    kind: Literal["coaxial", "coincident", "parallel", "perpendicular", "distance"]
    face_a: int | None = Field(None, ge=0)
    face_b: int | None = Field(None, ge=0)
    value: FiniteFloat = 0


class CouplingTerm(BaseModel):
    model_config = ConfigDict(extra="allow")
    joint: int = Field(ge=0)
    coeff: FiniteFloat = 1.0


class Coupling(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = "gear"
    joint_a: int | None = Field(default=None, ge=0)
    joint_b: int | None = Field(default=None, ge=0)
    ratio: FiniteFloat = 1.0
    radius_mm: FiniteFloat | None = None
    pitch_mm: FiniteFloat | None = None
    phase_deg: FiniteFloat | None = None
    offset: FiniteFloat = 0.0
    terms: list[CouplingTerm] | None = None
    joint_sun: int | None = Field(default=None, ge=0)
    joint_ring: int | None = Field(default=None, ge=0)
    joint_carrier: int | None = Field(default=None, ge=0)
    z_sun: FiniteFloat | None = None
    z_ring: FiniteFloat | None = None
    label: str = ""


class Definition(BaseModel):
    model_config = ConfigDict(extra="allow")
    grounded: list[str] = Field(default_factory=list)
    joints: list[Joint] = Field(default_factory=list)
    constraints: list[Mate] = Field(default_factory=list)
    couplings: list[Coupling] = Field(default_factory=list)


def unit(v):
    v = np.asarray(v, dtype=float)
    size = np.linalg.norm(v)
    if size < 1e-10:
        raise ValueError("轴向量不能为零")
    return v / size


def mate_error(link, poses):
    """Residuals for the supporting axes/planes, not finite trimmed-face clearance."""
    o = []
    n = []
    for key, ref in zip((link["a"], link["b"]), link["references"], strict=True):
        delta = poses.get(key, np.eye(4))
        o.append(delta[:3, :3] @ ref["origin"] + delta[:3, 3])
        n.append(delta[:3, :3] @ ref["direction"])
    cross = np.cross(*n)
    kind = link["kind"]
    if kind == "perpendicular":
        return [float(np.dot(*n))]
    if kind == "parallel":
        return list(cross)
    sep = o[1] - o[0]
    if kind == "coaxial":
        return [*cross, *np.cross(n[0], sep)]
    value = link["value"] if kind == "distance" else 0
    return [*cross, abs(float(np.dot(sep, n[0]))) - value]


def evaluate(raw, parts, folder: Path):
    """Retain geometry even when engineering metadata is missing or inconsistent."""
    keys = {p["key"] for p in parts}
    checks = []
    try:
        definition = Definition.model_validate(raw)
    except ValidationError as exc:
        err = exc.errors(include_input=False)[0]
        return {
            "grounded": [],
            "joints": [],
            "constraints": [],
            "issues": [f"关系字段 {err['loc']} 无效：{err['msg']}"],
            "unlinked": sorted(keys),
        }
    result = definition.model_dump(mode="json")
    linked = set()

    def endpoints(link):
        if link["a"] == link["b"] or {link["a"], link["b"]} - keys:
            raise ValueError("关系需引用两个不同的有效零件实例")
        linked.update([link["a"], link["b"]])

    for key in result["grounded"]:
        if key not in keys:
            checks.append(f"固定件 {key} 不存在")
    for j in result["joints"]:
        j["dof"] = DOF[j["kind"]]
        try:
            endpoints(j)
            if j["kind"] not in ("rigid", "ball"):
                if j["axis"] is None:
                    raise ValueError("缺少轴方向")
                j["axis"] = unit(j["axis"]).tolist()
            if j["kind"] not in ("rigid", "slider") and j["origin"] is None:
                raise ValueError("缺少基准点")
            if j["limits"] is not None:
                lo, hi = j["limits"]
                if j["dof"] != 1 or not (lo <= 0 <= hi and lo < hi):
                    raise ValueError("单自由度行程必须包含零位")
        except ValueError as exc:
            checks.append(f"{j['a']} / {j['b']} · {exc}")
    faces = {}
    for m in result["constraints"]:
        m["status"] = "declared"
        try:
            endpoints(m)
            if m["face_a"] is None or m["face_b"] is None:
                continue
            refs = []
            for side in ["a", "b"]:
                key = m[side]
                if key not in faces:
                    faces[key] = json.loads((folder / f"p-{key}.json").read_bytes())["faces"]
                face = faces[key][m["face_" + side]][1]
                expected = "CYLINDER" if m["kind"] == "coaxial" else "PLANE"
                if face["type"] != expected:
                    raise ValueError("引用面的类型不相符")
                refs.append(
                    {
                        "origin": face["origin"],
                        "direction": unit(face.get("axis") or face.get("normal")).tolist(),
                    }
                )
            m["references"] = refs
            if max(abs(x) for x in mate_error(m, {})) > TOL:
                m["status"] = "conflict"
                checks.append(f"{m['a']} / {m['b']} · 零位配合不满足")
            else:
                m["status"] = "verified"
        except (IndexError, KeyError, ValueError, OSError):
            m["status"] = "invalid"
            checks.append(f"{m['a']} / {m['b']} · 请检查几何引用")
    n_joints = len(result["joints"])
    for c in result.get("couplings") or []:
        cname = c.get("label") or c.get("kind") or "coupling"
        if c.get("terms"):
            t_joints = [int(t["joint"]) for t in c["terms"]]
            if len(t_joints) < 1 or any(not (0 <= idx < n_joints) for idx in t_joints):
                checks.append(f"耦合副 {cname} 的 terms 引用了无效运动副序号")
        elif c.get("kind") == "planetary" or (c.get("z_sun") is not None and c.get("z_ring") is not None):
            ports = [
                int(idx)
                for idx in (c.get("joint_sun"), c.get("joint_ring"), c.get("joint_carrier"))
                if idx is not None
            ]
            if len(ports) < 2 or len(set(ports)) != len(ports) or any(not (0 <= idx < n_joints) for idx in ports):
                checks.append(f"行星耦合副 {cname} 需至少指定两个不重复的有效运动副序号")
        else:
            ja, jb = c.get("joint_a"), c.get("joint_b")
            if ja is None or jb is None or ja == jb or not (0 <= ja < n_joints and 0 <= jb < n_joints):
                checks.append(f"耦合副 {cname} 引用的运动副序号无效")
    result.update(issues=checks, unlinked=sorted(keys - linked - set(result["grounded"])))
    if not checks and result["joints"] and result["grounded"]:
        from studio.assembly.solver import diagnose_assembly

        result["diagnosis"] = diagnose_assembly(result)
    return result


def transform(j, q):
    """Relative rigid transformation from a shared zero frame."""
    kind = j["kind"]
    t = np.eye(4)
    if kind == "rigid":
        return t
    axis = np.asarray(j.get("axis") or [0, 0, 1])
    center = np.asarray(j.get("origin") or [0, 0, 0])
    if kind == "ball":
        rot = Rotation.from_rotvec(q, degrees=True).as_matrix()
    elif kind == "slider":
        t[:3, 3] = axis * q[0]
        return t
    else:
        rot = Rotation.from_rotvec(axis * radians(q[0])).as_matrix()
    t[:3, :3] = rot
    t[:3, 3] = center - rot @ center
    if kind == "cylindrical":
        t[:3, 3] += axis * q[1]
    if kind == "planar":
        u = unit(np.cross(axis, np.eye(3)[np.argmin(abs(axis))]))
        t[:3, 3] += u * q[1] + np.cross(axis, u) * q[2]
    return t


def drive(assembly, index, value):
    """Propagate an open chain, or solve remaining variables against closure equations via CasADi."""
    from studio.assembly.solver import solve_pose

    return solve_pose(assembly, index, float(value))["poses_flat"]


def drive_multi(assembly, drivers: dict[int, float]):
    """Drive multiple independent revolute/slider joints simultaneously via CasADi kinematics."""
    from studio.assembly.solver import solve_multi_pose

    clean = {int(k): float(v) for k, v in drivers.items()}
    return solve_multi_pose(assembly, clean)["poses_flat"]

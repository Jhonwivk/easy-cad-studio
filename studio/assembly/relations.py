"""Assembly evidence and rigid kinematics, independent of model authoring.

Inputs are versioned instance keys, world-space zero frames in mm and degrees,
and optionally pairs of exact face references. Outputs are checks and pose deltas.
No inference from part names, collision assumptions, force or compliance model.
"""

import json
from math import inf, radians
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]
DOF = {"rigid": 0, "revolute": 1, "slider": 1, "cylindrical": 2, "ball": 3, "planar": 3}
TOL = 1e-5


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a: str
    b: str
    label: str = ""


class Joint(Link):
    kind: Literal["rigid", "revolute", "slider", "cylindrical", "ball", "planar"]
    origin: Vector | None = None
    axis: Vector | None = None
    limits: tuple[FiniteFloat, FiniteFloat] | None = None


class Mate(Link):
    kind: Literal["coaxial", "coincident", "parallel", "perpendicular", "distance"]
    face_a: int | None = Field(None, ge=0)
    face_b: int | None = Field(None, ge=0)
    value: FiniteFloat = 0


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grounded: list[str] = Field(default_factory=list)
    joints: list[Joint] = Field(default_factory=list)
    constraints: list[Mate] = Field(default_factory=list)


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
    result.update(issues=checks, unlinked=sorted(keys - linked - set(result["grounded"])))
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
    """Propagate an open chain, or solve remaining variables against closure equations."""
    if not assembly or assembly["issues"]:
        raise ValueError("缺少有效关系或存在冲突，请先检查装配")
    joints = assembly["joints"]
    if not 0 <= index < len(joints) or joints[index]["kind"] not in ("slider", "revolute"):
        raise ValueError("仅可直接驱动移动副或转动副")
    driver = joints[index]
    low, high = driver["limits"] or (-inf, inf)
    if not low <= value <= high:
        raise ValueError("驱动值超出定义的行程")
    active = {driver["a"], driver["b"]}
    while True:
        count = len(active)
        for j in joints:
            if j["a"] in active or j["b"] in active:
                active.update((j["a"], j["b"]))
        if len(active) == count:
            break
    grounds = set(assembly["grounded"]) & active
    if not grounds:
        raise ValueError("该运动链没有固定基准，不能确定绝对位置")
    mates = [m for m in assembly["constraints"] if {m["a"], m["b"]} & active]
    if any(m["status"] != "verified" for m in mates):
        raise ValueError("有未核实的配合面，无法确认机构联动")
    connected = set(grounds)
    pending = [i for i, j in enumerate(joints) if j["a"] in active]
    edges = []
    while True:
        added = False
        for i in pending.copy():
            a, b = joints[i]["a"], joints[i]["b"]
            if (a in connected) == (b in connected):
                continue
            reverse = b in connected
            edges.append((i, b if reverse else a, a if reverse else b, reverse))
            pending.remove(i)
            connected.update([a, b])
            added = True
        if not added:
            break
    free = {}
    lower = []
    upper = []
    for i, j in enumerate(joints):
        if i == index or j["a"] not in active:
            continue
        start = len(lower)
        for _ in range(j["dof"]):
            lo, hi = j["limits"] or (-inf, inf)
            lower.append(lo)
            upper.append(hi)
        free[i] = slice(start, len(lower))

    def calculate(x):
        poses = {k: np.eye(4) for k in grounds}

        def delta(i):
            return transform(joints[i], [value] if i == index else x[free[i]])

        for i, parent, child, reverse in edges:
            rel = delta(i)
            poses[child] = poses[parent] @ (np.linalg.inv(rel) if reverse else rel)
        residual = []
        for i in pending:
            j = joints[i]
            gap = poses[j["a"]] @ delta(i) - poses[j["b"]]
            residual.extend(gap[:3, :].flatten())
        for m in mates:
            residual.extend(mate_error(m, poses))
        return poses, np.array(residual)

    init = np.zeros(len(lower))
    poses, err = calculate(init)
    if len(init) and np.max(abs(err), initial=0) > TOL:
        solution = least_squares(
            lambda x: calculate(x)[1], init, bounds=(lower, upper), max_nfev=120, gtol=1e-11
        )
        poses, err = calculate(solution.x)
    if np.max(abs(err), initial=0) > TOL:
        raise ValueError("该位置未能满足全部已定义的连接与配合，保留上一姿态")
    return {key: matrix.flatten().tolist() for key, matrix in poses.items()}

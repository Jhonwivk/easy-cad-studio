"""Onshape/zCAD-style local Mate Connectors, PartDef instancing/mirroring, and mate-driven placement.

Inputs: local-frame build123d shapes, named Connector frames, mirror planes, and mate declarations.
Outputs: exact world-space B-Rep shapes, 4x4 placement transforms, canonical ASSEMBLY metadata,
and zero-pose mate closure telemetry.
Non-goals: guessing engineering roles from part names or hardcoding industry templates.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from build123d import Compound, Shape
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

_VALID_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")
_MIRROR_NORMALS = {
    "YZ": np.array([1.0, 0.0, 0.0], dtype=np.float64),
    "X": np.array([1.0, 0.0, 0.0], dtype=np.float64),
    "XZ": np.array([0.0, 1.0, 0.0], dtype=np.float64),
    "Y": np.array([0.0, 1.0, 0.0], dtype=np.float64),
    "XY": np.array([0.0, 0.0, 1.0], dtype=np.float64),
    "Z": np.array([0.0, 0.0, 1.0], dtype=np.float64),
}
_MATE_KIND_MAP = {
    "fastened": "rigid",
    "rigid": "rigid",
    "revolute": "revolute",
    "slider": "slider",
    "cylindrical": "cylindrical",
    "ball": "ball",
    "planar": "planar",
}


def _unit(v: Any, fallback: tuple[float, float, float] | None = None) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(arr))
    if n < 1e-10:
        if fallback is not None:
            return np.asarray(fallback, dtype=np.float64)
        raise ValueError("轴向量长度不能为零")
    return arr / n


def _orthonormal_x(z: np.ndarray, x_hint: Any | None = None) -> np.ndarray:
    if x_hint is not None:
        raw = np.asarray(x_hint, dtype=np.float64).reshape(3)
        proj = raw - float(np.dot(raw, z)) * z
        n = float(np.linalg.norm(proj))
        if n > 1e-8:
            return proj / n
    ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    if abs(float(np.dot(z, ref))) > 0.9:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    proj = ref - float(np.dot(ref, z)) * z
    return proj / float(np.linalg.norm(proj))


def _rodrigues(axis: np.ndarray, angle_deg: float) -> np.ndarray:
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    k = _unit(axis)
    kx, ky, kz = float(k[0]), float(k[1]), float(k[2])
    K = np.array([[0.0, -kz, ky], [kz, 0.0, -kx], [-ky, kx, 0.0]], dtype=np.float64)
    return np.eye(3) + s * K + (1.0 - c) * (K @ K)


def _mirror_matrix(plane: str) -> tuple[np.ndarray, np.ndarray]:
    key = str(plane).strip().upper()
    if key not in _MIRROR_NORMALS:
        raise ValueError(f"不支持的镜像平面: {plane}（可选 XZ | YZ | XY）")
    n = _MIRROR_NORMALS[key]
    m3 = np.eye(3) - 2.0 * np.outer(n, n)
    return m3, n


def mirror_shape(shape: Shape, plane: str) -> Shape:
    """Mirror a build123d Shape across a principal origin plane while preserving valid B-Rep orientation."""
    _, n = _mirror_matrix(plane)
    trsf = gp_Trsf()
    trsf.SetMirror(gp_Ax2(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(float(n[0]), float(n[1]), float(n[2]))))
    mirrored = BRepBuilderAPI_Transform(shape.wrapped, trsf, True).Shape()
    return Compound.cast(mirrored)


def transform_shape_matrix(shape: Shape, mat4: np.ndarray) -> Shape:
    """Apply a 4x4 rigid SE(3) matrix to a build123d Shape."""
    m = np.asarray(mat4, dtype=np.float64).reshape(4, 4)
    if np.allclose(m, np.eye(4), atol=1e-9):
        return shape
    trsf = gp_Trsf()
    trsf.SetValues(
        float(m[0, 0]),
        float(m[0, 1]),
        float(m[0, 2]),
        float(m[0, 3]),
        float(m[1, 0]),
        float(m[1, 1]),
        float(m[1, 2]),
        float(m[1, 3]),
        float(m[2, 0]),
        float(m[2, 1]),
        float(m[2, 2]),
        float(m[2, 3]),
    )
    moved = BRepBuilderAPI_Transform(shape.wrapped, trsf, True).Shape()
    return Compound.cast(moved)


@dataclass(frozen=True)
class Connector:
    """Right-handed local datum coordinate frame attached to a PartDef (units: mm)."""

    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    z_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    x_axis: tuple[float, float, float] | None = None

    def __post_init__(self) -> None:
        o = np.asarray(self.origin, dtype=np.float64).reshape(3)
        z = _unit(self.z_axis)
        x = _orthonormal_x(z, self.x_axis)
        object.__setattr__(self, "origin", (float(o[0]), float(o[1]), float(o[2])))
        object.__setattr__(self, "z_axis", (float(z[0]), float(z[1]), float(z[2])))
        object.__setattr__(self, "x_axis", (float(x[0]), float(x[1]), float(x[2])))

    def matrix(self) -> np.ndarray:
        z = np.asarray(self.z_axis, dtype=np.float64)
        x = np.asarray(self.x_axis, dtype=np.float64)
        y = np.cross(z, x)
        mat = np.eye(4, dtype=np.float64)
        mat[0:3, 0] = x
        mat[0:3, 1] = y
        mat[0:3, 2] = z
        mat[0:3, 3] = np.asarray(self.origin, dtype=np.float64)
        return mat

    def transformed(self, mat4: np.ndarray) -> Connector:
        m = np.asarray(mat4, dtype=np.float64).reshape(4, 4)
        r = m[0:3, 0:3]
        t = m[0:3, 3]
        o = r @ np.asarray(self.origin, dtype=np.float64) + t
        z = r @ np.asarray(self.z_axis, dtype=np.float64)
        x = r @ np.asarray(self.x_axis, dtype=np.float64)
        return Connector(origin=tuple(o.tolist()), z_axis=tuple(z.tolist()), x_axis=tuple(x.tolist()))

    def mirrored(self, plane: str) -> Connector:
        """Reflect origin, z_axis, x_axis across `plane` and re-orthogonalize right-handed frame."""
        m3, _ = _mirror_matrix(plane)
        o = m3 @ np.asarray(self.origin, dtype=np.float64)
        z = m3 @ np.asarray(self.z_axis, dtype=np.float64)
        x = m3 @ np.asarray(self.x_axis, dtype=np.float64)
        return Connector(origin=tuple(o.tolist()), z_axis=tuple(z.tolist()), x_axis=tuple(x.tolist()))

    def to_dict(self) -> dict[str, list[float]]:
        return {
            "origin": [round(v, 8) for v in self.origin],
            "z_axis": [round(v, 8) for v in self.z_axis],
            "x_axis": [round(v, 8) for v in self.x_axis],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Connector:
        return cls(
            origin=tuple(data["origin"]),
            z_axis=tuple(data["z_axis"]),
            x_axis=tuple(data["x_axis"]) if data.get("x_axis") is not None else None,
        )

    @classmethod
    def coaxial(
        cls,
        shape: Shape,
        *,
        near: tuple[float, float, float] | None = None,
        axis: tuple[float, float, float] | None = None,
        end: str = "center",
    ) -> Connector:
        """Extract a Connector from the nearest analytical cylindrical or conical face."""
        if end not in ("center", "top", "bottom"):
            raise ValueError("end 仅支持 center | top | bottom")
        candidates: list[dict[str, Any]] = []
        axis_ref = _unit(axis) if axis is not None else None
        exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            adaptor = BRepAdaptor_Surface(face, True)
            stype = adaptor.GetType()
            if stype in (GeomAbs_Cylinder, GeomAbs_Cone):
                if stype == GeomAbs_Cylinder:
                    ax1 = adaptor.Cylinder().Axis()
                    v_scale = 1.0
                else:
                    cone = adaptor.Cone()
                    ax1 = cone.Axis()
                    v_scale = math.cos(float(cone.SemiAngle()))
                d = _unit(ax1.Direction().Coord())
                flipped_d = False
                if axis_ref is not None and abs(float(np.dot(d, axis_ref))) < 0.98:
                    exp.Next()
                    continue
                if axis_ref is not None and float(np.dot(d, axis_ref)) < 0:
                    d = -d
                    flipped_d = True
                loc = np.asarray(ax1.Location().Coord(), dtype=np.float64)
                # Exact axial bounds directly from OCCT surface V-parameters (invariant to 3D tilt!)
                v0 = float(adaptor.FirstVParameter()) * v_scale
                v1 = float(adaptor.LastVParameter()) * v_scale
                if flipped_d:
                    v0, v1 = -v0, -v1
                p_min, p_max = (min(v0, v1), max(v0, v1))
                p_mid = 0.5 * (p_min + p_max)
                props = GProp_GProps()
                BRepGProp.SurfaceProperties_s(face, props)
                cm = np.asarray(props.CentreOfMass().Coord(), dtype=np.float64)
                candidates.append(
                    {
                        "loc": loc,
                        "axis": d,
                        "p_min": p_min,
                        "p_max": p_max,
                        "p_mid": p_mid,
                        "cm": cm,
                        "area": abs(float(props.Mass())),
                    }
                )
            exp.Next()
        if not candidates:
            raise ValueError("未在实体中找到匹配的圆柱面或圆锥面")
        if near is not None:
            pt = np.asarray(near, dtype=np.float64).reshape(3)
            picked = min(candidates, key=lambda c: float(np.linalg.norm(c["cm"] - pt)))
        else:
            picked = max(candidates, key=lambda c: c["area"])
        s = picked["p_mid"] if end == "center" else (picked["p_max"] if end == "top" else picked["p_min"])
        origin = picked["loc"] + picked["axis"] * s
        return cls(origin=tuple(origin.tolist()), z_axis=tuple(picked["axis"].tolist()))

    @classmethod
    def planar(
        cls,
        shape: Shape,
        *,
        near: tuple[float, float, float] | None = None,
        normal: tuple[float, float, float] | None = None,
    ) -> Connector:
        """Extract a Connector from the nearest planar face with outward surface normal as z_axis."""
        candidates: list[dict[str, Any]] = []
        n_ref = _unit(normal) if normal is not None else None
        exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            adaptor = BRepAdaptor_Surface(face, True)
            if adaptor.GetType() == GeomAbs_Plane:
                pln = adaptor.Plane()
                n_vec = _unit(pln.Axis().Direction().Coord())
                if (face.Orientation() == TopAbs_REVERSED) != (not pln.Direct()):
                    n_vec = -n_vec
                if n_ref is not None and float(np.dot(n_vec, n_ref)) < 0.96:
                    exp.Next()
                    continue
                props = GProp_GProps()
                BRepGProp.SurfaceProperties_s(face, props)
                cm = np.asarray(props.CentreOfMass().Coord(), dtype=np.float64)
                candidates.append({"cm": cm, "normal": n_vec, "area": abs(float(props.Mass()))})
            exp.Next()
        if not candidates:
            raise ValueError("未在实体中找到匹配的平面")
        if near is not None:
            pt = np.asarray(near, dtype=np.float64).reshape(3)
            picked = min(candidates, key=lambda c: float(np.linalg.norm(c["cm"] - pt)))
        else:
            picked = max(candidates, key=lambda c: c["area"])
        return cls(origin=tuple(picked["cm"].tolist()), z_axis=tuple(picked["normal"].tolist()))

    @classmethod
    def spherical(
        cls,
        shape: Shape,
        *,
        near: tuple[float, float, float] | None = None,
    ) -> Connector:
        """Extract a Connector centered at the exact analytical center of the nearest spherical face."""
        candidates: list[dict[str, Any]] = []
        exp = TopExp_Explorer(shape.wrapped, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            adaptor = BRepAdaptor_Surface(face, True)
            if adaptor.GetType() == GeomAbs_Sphere:
                sph = adaptor.Sphere()
                center = np.asarray(sph.Location().Coord(), dtype=np.float64)
                props = GProp_GProps()
                BRepGProp.SurfaceProperties_s(face, props)
                candidates.append({"center": center, "area": abs(float(props.Mass()))})
            exp.Next()
        if not candidates:
            raise ValueError("未在实体中找到匹配的球面")
        if near is not None:
            pt = np.asarray(near, dtype=np.float64).reshape(3)
            picked = min(candidates, key=lambda c: float(np.linalg.norm(c["center"] - pt)))
        else:
            picked = max(candidates, key=lambda c: c["area"])
        return cls(origin=tuple(picked["center"].tolist()), z_axis=(0.0, 0.0, 1.0))


@dataclass
class PartDef:
    """Reusable part definition in its local coordinate frame with named Mate Connectors."""

    slug: str
    shape: Shape
    connectors: dict[str, Connector] = field(default_factory=dict)
    material: str | None = None
    color: str = "#91a3b2"
    role: str = "solid"
    allow_interference_with: list[str] = field(default_factory=list)


def define_part(
    slug: str,
    shape: Shape,
    *,
    connectors: dict[str, Connector] | None = None,
    material: str | None = None,
    color: str = "#91a3b2",
    role: str = "solid",
    allow_interference_with: list[str] | tuple[str, ...] | None = None,
) -> PartDef:
    if not isinstance(slug, str) or not _VALID_KEY.fullmatch(slug):
        raise ValueError(f"零件定义标识无效: {slug}")
    if role not in ("solid", "flexible", "reference"):
        raise ValueError("role 仅支持 solid | flexible | reference")
    if role in ("solid", "flexible"):
        if not isinstance(shape, Shape) or not shape.solids() or not shape.is_valid:
            raise ValueError(f"{slug} 未生成有效实体")
    else:
        if not isinstance(shape, Shape) or not shape.faces():
            raise ValueError(f"{slug} 参考几何缺少可显示的面")
    norm_connectors: dict[str, Connector] = {}
    for name, conn in (connectors or {}).items():
        if not isinstance(conn, Connector):
            raise TypeError(f"连接器 {name} 必须是 Connector 实例")
        norm_connectors[str(name)] = conn
    return PartDef(
        slug=slug,
        shape=shape,
        connectors=norm_connectors,
        material=material,
        color=color,
        role=role,
        allow_interference_with=list(allow_interference_with or []),
    )


def _location_to_mat4(at: Any) -> np.ndarray:
    if at is None:
        return np.eye(4, dtype=np.float64)
    if isinstance(at, np.ndarray):
        return np.asarray(at, dtype=np.float64).reshape(4, 4)
    if isinstance(at, (list, tuple)):
        arr = np.asarray(at, dtype=np.float64)
        if arr.size == 3:
            m = np.eye(4, dtype=np.float64)
            m[0:3, 3] = arr.reshape(3)
            return m
        if arr.size == 16:
            return arr.reshape(4, 4)
    if hasattr(at, "wrapped"):
        trsf = at.wrapped.Transformation()
        m = np.eye(4, dtype=np.float64)
        for r in range(3):
            for c in range(4):
                m[r, c] = float(trsf.Value(r + 1, c + 1))
        return m
    raise ValueError(f"不支持的位姿类型: {type(at).__name__}")


def _mate_adjust_matrix(
    *,
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotate_deg: float = 0.0,
    flip: bool = False,
) -> np.ndarray:
    """Adjustment transform applied in parent Connector frame before inverting child Connector."""
    adj = np.eye(4, dtype=np.float64)
    rot = np.eye(3, dtype=np.float64)
    if abs(rotate_deg) > 1e-12:
        rot = rot @ _rodrigues(np.array([0.0, 0.0, 1.0]), rotate_deg)
    if flip:
        # 180 deg around local X reverses Z (face-to-face mating) while staying right-handed
        rot = rot @ np.diag([1.0, -1.0, -1.0])
    adj[0:3, 0:3] = rot
    adj[0:3, 3] = np.asarray(offset, dtype=np.float64).reshape(3)
    return adj


def _inv_se3(mat: np.ndarray) -> np.ndarray:
    inv = np.eye(4, dtype=np.float64)
    r = mat[0:3, 0:3]
    t = mat[0:3, 3]
    inv[0:3, 0:3] = r.T
    inv[0:3, 3] = -(r.T @ t)
    return inv


@dataclass
class _PlacedInstance:
    key: str
    label: str
    part_def: PartDef
    local_shape: Shape
    connectors: dict[str, Connector]
    group: list[str] | None
    color: str
    material: str | None
    role: str
    mirror: str | None
    explicit_matrix: np.ndarray | None
    allow_interference_with: list[str]


class AssemblyBuilder:
    """Declarative Mate-Connector assembly graph that computes exact world SE(3) placements."""

    def __init__(self) -> None:
        self.instances: dict[str, _PlacedInstance] = {}
        self.grounded: list[str] = []
        self.mates: list[dict[str, Any]] = []
        self.couplings: list[dict[str, Any]] = []

    def place(
        self,
        part_def: PartDef | str,
        key: str | PartDef,
        label: str | None = None,
        *,
        group: str | list[str] | tuple[str, ...] | None = None,
        at: Any = None,
        mirror: str | None = None,
        color: str | None = None,
        material: str | None = None,
        role: str | None = None,
        allow_interference_with: list[str] | tuple[str, ...] | None = None,
    ) -> str:
        if isinstance(part_def, str) and isinstance(key, PartDef):
            part_def, key = key, part_def
        if not isinstance(part_def, PartDef):
            raise TypeError("place() 需要传入 define_part() 返回的 PartDef 和实例标识 key")
        if not isinstance(key, str) or not _VALID_KEY.fullmatch(key) or key in self.instances:
            raise ValueError(f"实例标识需唯一且为合法英文标识: {key}")
        if mirror is not None:
            local_shape = mirror_shape(part_def.shape, mirror)
            conns = {name: c.mirrored(mirror) for name, c in part_def.connectors.items()}
        else:
            local_shape = part_def.shape
            conns = dict(part_def.connectors)
        grp = [group] if isinstance(group, str) else (list(group) if group else None)
        self.instances[key] = _PlacedInstance(
            key=key,
            label=str(label or key),
            part_def=part_def,
            local_shape=local_shape,
            connectors=conns,
            group=grp,
            color=color if color is not None else part_def.color,
            material=material if material is not None else part_def.material,
            role=role if role is not None else part_def.role,
            mirror=str(mirror).upper() if mirror else None,
            explicit_matrix=_location_to_mat4(at) if at is not None else None,
            allow_interference_with=list(
                allow_interference_with if allow_interference_with is not None else part_def.allow_interference_with
            ),
        )
        return key

    def ground(self, *keys: str) -> None:
        for k in keys:
            if k not in self.instances:
                raise ValueError(f"固定基准零件不存在: {k}")
            if k not in self.grounded:
                self.grounded.append(k)

    def mate(
        self,
        parent_key: str,
        parent_port: str,
        child_key: str,
        child_port: str,
        *,
        kind: str = "fastened",
        label: str = "",
        offset: float | tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotate_deg: float = 0.0,
        flip: bool = False,
        limits: tuple[float, float] | list[float] | None = None,
    ) -> int:
        k_norm = _MATE_KIND_MAP.get(str(kind).lower())
        if k_norm is None:
            raise ValueError(f"不支持的配合类型: {kind}")
        if parent_key not in self.instances:
            raise ValueError(f"找不到父实例: {parent_key}")
        if child_key not in self.instances:
            raise ValueError(f"找不到子实例: {child_key}")
        if parent_key == child_key:
            raise ValueError("mate() 两端不能是同一实例")
        if parent_port not in self.instances[parent_key].connectors:
            raise ValueError(f"实例 {parent_key} 缺少命名连接器 '{parent_port}'")
        if child_port not in self.instances[child_key].connectors:
            raise ValueError(f"实例 {child_key} 缺少命名连接器 '{child_port}'")
        if isinstance(offset, (int, float)):
            offset_tuple = (0.0, 0.0, float(offset))
        else:
            offset_tuple = tuple(float(v) for v in offset)
            if len(offset_tuple) != 3:
                raise ValueError("offset 必须是标量 (沿Z轴 mm) 或长度为 3 的 (dx, dy, dz) 元组")
        idx = len(self.mates)
        self.mates.append(
            {
                "a": parent_key,
                "port_a": parent_port,
                "b": child_key,
                "port_b": child_port,
                "kind": k_norm,
                "raw_kind": str(kind).lower(),
                "label": label or f"{parent_key} ↔ {child_key}",
                "offset": offset_tuple,
                "rotate_deg": float(rotate_deg),
                "flip": bool(flip),
                "limits": [float(limits[0]), float(limits[1])] if limits is not None else None,
            }
        )
        return idx

    def couple(
        self,
        kind: str = "gear",
        joint_a: int | None = None,
        joint_b: int | None = None,
        *,
        ratio: float = 1.0,
        radius_mm: float | None = None,
        pitch_mm: float | None = None,
        phase_deg: float | None = None,
        offset: float = 0.0,
        terms: list[dict[str, Any]] | None = None,
        label: str = "",
        **extra: Any,
    ) -> None:
        item: dict[str, Any] = {
            "kind": kind,
            "ratio": float(ratio),
            "offset": float(offset),
            "label": label,
            **extra,
        }
        if joint_a is not None:
            item["joint_a"] = int(joint_a)
        if joint_b is not None:
            item["joint_b"] = int(joint_b)
        if radius_mm is not None:
            item["radius_mm"] = float(radius_mm)
        if pitch_mm is not None:
            item["pitch_mm"] = float(pitch_mm)
        if phase_deg is not None:
            item["phase_deg"] = float(phase_deg)
        if terms is not None:
            item["terms"] = [{"joint": int(t["joint"]), "coeff": float(t.get("coeff", 1.0))} for t in terms]
        self.couplings.append(item)

    def resolve(self) -> dict[str, Any]:
        """Solve world SE(3) placement transforms from grounded roots along the mate graph."""
        transforms: dict[str, np.ndarray] = {}
        roots = list(self.grounded)
        if not roots and self.instances:
            roots = [next(iter(self.instances))]

        queue: deque[str] = deque()
        for r in roots:
            transforms[r] = (
                self.instances[r].explicit_matrix.copy()
                if self.instances[r].explicit_matrix is not None
                else np.eye(4, dtype=np.float64)
            )
            queue.append(r)
        # Preserve any non-grounded instances placed with explicit `at=...` poses
        for k, inst in self.instances.items():
            if k not in transforms and inst.explicit_matrix is not None:
                transforms[k] = inst.explicit_matrix.copy()
                queue.append(k)

        # Also seed any instance with an explicit `at` location if disconnected
        adj_map: dict[str, list[dict[str, Any]]] = {k: [] for k in self.instances}
        for m in self.mates:
            adj_map[m["a"]].append(m)
            adj_map[m["b"]].append(m)

        def propagate() -> None:
            while queue:
                curr = queue.popleft()
                t_curr = transforms[curr]
                for m in adj_map.get(curr, []):
                    a, b = m["a"], m["b"]
                    c_a = self.instances[a].connectors[m["port_a"]].matrix()
                    c_b = self.instances[b].connectors[m["port_b"]].matrix()
                    t_adj = _mate_adjust_matrix(
                        offset=m["offset"], rotate_deg=m["rotate_deg"], flip=m["flip"]
                    )
                    if curr == a and b not in transforms:
                        transforms[b] = t_curr @ c_a @ t_adj @ _inv_se3(c_b)
                        queue.append(b)
                    elif curr == b and a not in transforms:
                        transforms[a] = t_curr @ c_b @ _inv_se3(t_adj) @ _inv_se3(c_a)
                        queue.append(a)

        propagate()
        for k, inst in self.instances.items():
            if k not in transforms:
                transforms[k] = (
                    inst.explicit_matrix.copy()
                    if inst.explicit_matrix is not None
                    else np.eye(4, dtype=np.float64)
                )
                queue.append(k)
                propagate()

        world_shapes: dict[str, Shape] = {}
        for k, inst in self.instances.items():
            world_shapes[k] = transform_shape_matrix(inst.local_shape, transforms[k])

        joints: list[dict[str, Any]] = []
        mate_specs: list[dict[str, Any]] = []
        for m in self.mates:
            a, b = m["a"], m["b"]
            t_a = transforms[a]
            t_b = transforms[b]
            c_a = self.instances[a].connectors[m["port_a"]]
            c_b = self.instances[b].connectors[m["port_b"]]
            t_adj = _mate_adjust_matrix(offset=m["offset"], rotate_deg=m["rotate_deg"], flip=m["flip"])

            # Expected child connector world frame vs actual child connector world frame
            wc_a = t_a @ c_a.matrix() @ t_adj
            wc_b = t_b @ c_b.matrix()
            origin_a = wc_a[0:3, 3]
            origin_b = wc_b[0:3, 3]
            z_a = wc_a[0:3, 2]
            z_b = wc_b[0:3, 2]

            # DOF-aware zero-pose alignment error (only along constrained DOFs)
            dp = origin_b - origin_a
            mkind = m["kind"]
            if mkind in ("slider", "cylindrical"):
                pos_err = float(np.linalg.norm(dp - float(np.dot(dp, z_a)) * z_a))
            elif mkind == "planar":
                pos_err = abs(float(np.dot(dp, z_a)))
            else:
                pos_err = float(np.linalg.norm(dp))
            if mkind == "ball":
                ang_err_deg = 0.0
            else:
                dot_z = float(np.clip(np.dot(z_a, z_b), -1.0, 1.0))
                ang_err_deg = math.degrees(
                    math.acos(abs(dot_z) if mkind in ("revolute", "cylindrical", "slider", "planar") else dot_z)
                )

            # Canonical joint definition in world zero frame (skip flexible parts from locking kinematics)
            joint_entry: dict[str, Any] = {
                "kind": m["kind"],
                "a": a,
                "b": b,
                "label": m["label"],
                "status": "declared",
            }
            if m["kind"] != "rigid":
                joint_entry["origin"] = [round(float(v), 6) for v in origin_a]
            if m["kind"] not in ("rigid", "ball"):
                joint_entry["axis"] = [round(float(v), 6) for v in z_a]
            if m["limits"] is not None and m["kind"] in ("revolute", "slider"):
                joint_entry["limits"] = list(m["limits"])
            joints.append(joint_entry)

            mate_specs.append(
                {
                    "a": a,
                    "port_a": m["port_a"],
                    "b": b,
                    "port_b": m["port_b"],
                    "kind": m["kind"],
                    "label": m["label"],
                    "origin_a": [round(float(v), 6) for v in origin_a],
                    "origin_b": [round(float(v), 6) for v in origin_b],
                    "axis_a": [round(float(v), 6) for v in z_a],
                    "axis_b": [round(float(v), 6) for v in z_b],
                    "pos_error_mm": round(pos_err, 6),
                    "angle_error_deg": round(ang_err_deg, 5),
                    "offset_mm": round(float(np.linalg.norm(m["offset"])), 5),
                }
            )

        assembly_def: dict[str, Any] = {
            "grounded": list(self.grounded),
            "joints": joints,
            "constraints": [],
        }
        if self.couplings:
            assembly_def["couplings"] = list(self.couplings)

        return {
            "shapes": world_shapes,
            "transforms": {k: m.flatten().tolist() for k, m in transforms.items()},
            "instances": self.instances,
            "assembly": assembly_def,
            "mate_specs": mate_specs,
        }

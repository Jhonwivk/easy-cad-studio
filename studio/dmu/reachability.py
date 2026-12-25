"""Assembly & Maintenance Reachability (P1 M7): step-by-step disassembly sequence + wrench/socket tool clearance envelopes."""

from __future__ import annotations

from typing import Any

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps

from studio.assembly.disassembly import check_disassembly


def _unit(v: Any) -> np.ndarray:
    arr = np.asarray(v, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(arr))
    return arr / n if n > 1e-12 else np.array([0.0, 0.0, 1.0], dtype=np.float64)


def _ortho_basis(ax_u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ref = np.array([0.0, 0.0, 1.0]) if abs(float(ax_u[2])) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(ax_u, ref)
    u /= max(1e-12, float(np.linalg.norm(u)))
    v = np.cross(ax_u, u)
    v /= max(1e-12, float(np.linalg.norm(v)))
    return u, v


def _overlap_vol(raw_a, raw_b) -> float:
    op = BRepAlgoAPI_Common(raw_a, raw_b)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if not op.IsDone():
        return 0.0
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), props)
    return max(0.0, abs(float(props.Mass())))


def check_tool_access(
    shapes: dict[str, Any],
    *,
    target_part: str,
    origin: tuple[float, float, float] | list[float],
    axis: tuple[float, float, float] | list[float],
    tool_kind: str = "wrench_sector",
    head_radius_mm: float = 14.0,
    tool_length_mm: float = 95.0,
    tool_thickness_mm: float = 10.0,
    sweep_deg: float = 60.0,
) -> dict[str, Any]:
    """Check whether a standard axial socket or open-end radial wrench sweep sector clears surrounding parts."""
    raw_shapes = {k: (s.wrapped if hasattr(s, "wrapped") else s) for k, s in shapes.items() if k != target_part}
    o_pt = np.asarray(origin, dtype=np.float64).reshape(3)
    ax_u = _unit(axis)
    u_base, v_base = _ortho_basis(ax_u)
    start_pt = o_pt + ax_u * 1.5  # stand off 1.5 mm above seating plane along outward fastener axis

    if tool_kind == "socket":
        ax2 = gp_Ax2(
            gp_Pnt(float(start_pt[0]), float(start_pt[1]), float(start_pt[2])),
            gp_Dir(float(ax_u[0]), float(ax_u[1]), float(ax_u[2])),
        )
        tool_raw = BRepPrimAPI_MakeCylinder(ax2, float(head_radius_mm), float(tool_length_mm)).Shape()
        blockers: list[dict[str, Any]] = []
        for nk, r_shp in sorted(raw_shapes.items()):
            vol = _overlap_vol(tool_raw, r_shp)
            if vol > 1e-2:
                blockers.append({"part": nk, "overlap_mm3": round(vol, 3)})
        best_cand = {
            "approach_axis": [round(float(x), 5) for x in ax_u],
            "best_start_angle_deg": 0.0,
            "accessible": len(blockers) == 0,
            "blockers": blockers,
        }
    else:
        # Search 12 azimuthal orientations around 360 deg for an unobstructed `sweep_deg` wrench swing window
        ang_rad = float(np.radians(max(15.0, min(360.0, sweep_deg))))
        best_cand = None
        for az_deg in range(0, 360, 30):
            az_r = float(np.radians(az_deg))
            x_dir = np.cos(az_r) * u_base + np.sin(az_r) * v_base
            ax2 = gp_Ax2(
                gp_Pnt(float(start_pt[0]), float(start_pt[1]), float(start_pt[2])),
                gp_Dir(float(ax_u[0]), float(ax_u[1]), float(ax_u[2])),
                gp_Dir(float(x_dir[0]), float(x_dir[1]), float(x_dir[2])),
            )
            tool_raw = BRepPrimAPI_MakeCylinder(ax2, float(tool_length_mm), float(tool_thickness_mm), ang_rad).Shape()
            blockers = []
            tot_vol = 0.0
            for nk, r_shp in sorted(raw_shapes.items()):
                vol = _overlap_vol(tool_raw, r_shp)
                if vol > 1e-2:
                    blockers.append({"part": nk, "overlap_mm3": round(vol, 3)})
                    tot_vol += vol
            cand = {
                "approach_axis": [round(float(x), 5) for x in ax_u],
                "best_start_angle_deg": float(az_deg),
                "accessible": len(blockers) == 0,
                "blockers": blockers,
                "_tot_vol": tot_vol,
            }
            if best_cand is None or (len(blockers), tot_vol) < (len(best_cand["blockers"]), best_cand["_tot_vol"]):
                best_cand = cand
            if cand["accessible"]:
                break
        assert best_cand is not None
        best_cand.pop("_tot_vol", None)

    return {
        "target_part": target_part,
        "tool_kind": tool_kind,
        "origin": [round(float(x), 4) for x in o_pt],
        "axis": [round(float(x), 5) for x in ax_u],
        "head_radius_mm": head_radius_mm,
        "tool_length_mm": tool_length_mm,
        "sweep_deg": sweep_deg if tool_kind != "socket" else 360.0,
        **best_cand,
    }


__all__ = ["check_disassembly", "check_tool_access"]

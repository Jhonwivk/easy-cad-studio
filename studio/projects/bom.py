"""Structured Bill of Materials (BOM) and global parameter extraction from project geometry & sources."""

from __future__ import annotations

import ast
import math
from pathlib import Path
from typing import Any

from studio.geometry.materials import MATERIAL_PRESET_LIST


def extract_global_parameters(source_dir: Path | None) -> dict[str, Any]:
    """Read top-level scalar numeric/string/bool constants from skeleton.py (or model.py) safely via AST."""
    if source_dir is None or not source_dir.is_dir():
        return {}
    params: dict[str, Any] = {}
    for cand_name in ("skeleton.py", "model.py"):
        cand_file = source_dir / cand_name
        if not cand_file.is_file() or cand_file.is_symlink():
            continue
        try:
            tree = ast.parse(cand_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name.startswith("_") or name in ("ASSEMBLY", "CHECKS", "RESULT"):
                    continue
                try:
                    val = ast.literal_eval(node.value)
                except Exception:
                    continue
                if isinstance(val, (int, float, str, bool)) and (not isinstance(val, float) or math.isfinite(val)):
                    params[name] = val
        if params:
            break
    return params


def build_bom_report(report: dict[str, Any], source_dir: Path | None = None) -> dict[str, Any]:
    """Aggregate part instances by shared definition with volume/mass totals and global parameters."""
    parts = list(report.get("parts") or [])
    density_by_mat = {
        str(m["id"]): float(m["density"]) for m in MATERIAL_PRESET_LIST if m.get("density") is not None
    }
    mat_name_by_id = {str(m["id"]): str(m["name"]) for m in MATERIAL_PRESET_LIST}

    grouped: dict[str, dict[str, Any]] = {}
    total_vol = 0.0
    total_mass = 0.0
    for p in parts:
        key = str(p.get("key") or "")
        pdef = str(p.get("part_def") or key)
        role = str(p.get("role") or "solid")
        mat_id = str(p.get("material") or "")
        vol_mm3 = float(p.get("volume") or 0.0)
        density = density_by_mat.get(mat_id)
        # MATERIAL_PRESET_LIST density is in g/cm^3 (= 1e-6 kg/mm^3)
        mass_kg = (vol_mm3 * 1e-6 * density) if (density and role != "reference") else None
        if role != "reference":
            total_vol += vol_mm3
            if mass_kg is not None:
                total_mass += mass_kg
        bucket = grouped.get(pdef)
        if bucket is None:
            grouped[pdef] = {
                "part_def": pdef,
                "label": str(p.get("label") or key),
                "role": role,
                "material": mat_id or None,
                "material_name": mat_name_by_id.get(mat_id) if mat_id else None,
                "count": 1,
                "keys": [key],
                "unit_volume_mm3": round(vol_mm3, 4),
                "total_volume_mm3": round(vol_mm3, 4),
                "unit_mass_kg": round(mass_kg, 6) if mass_kg is not None else None,
                "total_mass_kg": round(mass_kg, 6) if mass_kg is not None else None,
            }
        else:
            bucket["count"] += 1
            bucket["keys"].append(key)
            bucket["total_volume_mm3"] = round(bucket["total_volume_mm3"] + vol_mm3, 4)
            if mass_kg is not None and bucket["total_mass_kg"] is not None:
                bucket["total_mass_kg"] = round(bucket["total_mass_kg"] + mass_kg, 6)

    items = sorted(grouped.values(), key=lambda r: (-r["count"], r["part_def"]))
    return {
        "units": {"volume": "mm3", "mass": "kg"},
        "total_instances": len(parts),
        "unique_definitions": len(items),
        "total_volume_mm3": round(total_vol, 4),
        "estimated_mass_kg": round(total_mass, 6),
        "items": items,
        "parameters": extract_global_parameters(source_dir),
    }

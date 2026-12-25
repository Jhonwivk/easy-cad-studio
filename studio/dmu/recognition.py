"""Mechanism topology graph builder & multi-candidate bidirectional micro-motion validator.

Strictly adheres to physical rules:
- Never marks a single-direction collision as a fixed joint (handles joints parked at a mechanical stop!).
- Evaluates bidirectional (+delta, -delta) motion through the full kinematic chain solver, inspecting
  loop closure residuals, zero-pose baseline overlap, and bidirectional free travel.
- Distinguishes `native`, `confirmed`, `inferred`, and `pending_confirmation` relations transparently.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from studio.assembly.solver import KinematicChainModel, diagnose_assembly
from studio.checks.swept_dmu import (
    MESH_SAFETY_MARGIN,
    VOLUME_EPS,
    _exact_boolean_overlap,
    _pose_raw_shape,
    build_coal_bvhs,
    coal_pair_distance,
)


class _UF:
    def __init__(self) -> None:
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if ra > rb:
            ra, rb = rb, ra
        self.p[rb] = ra
        return True


def build_mechanism_graph(report: dict | None) -> dict[str, Any]:
    """Construct rigid-body cluster topology, active joints, closed loops, DOF diagnosis & confirmation queue."""
    if not isinstance(report, dict):
        return {
            "groups": [],
            "joints": [],
            "couplings": [],
            "cycles": [],
            "pending_queue": [],
            "diagnosis": None,
        }
    parts = [p for p in (report.get("parts") or []) if isinstance(p, dict) and p.get("key")]
    parts_by_key = {p["key"]: p for p in parts}
    asm = report.get("assembly") or {}
    grounded = [str(g) for g in (asm.get("grounded") or []) if g in parts_by_key]
    raw_joints = list(asm.get("joints") or [])
    couplings = list(asm.get("couplings") or [])
    overridden = bool(asm.get("overridden"))

    uf = _UF()
    for p in parts:
        uf.find(p["key"])
    for g in grounded[1:]:
        uf.union(grounded[0], g)
    for j in raw_joints:
        if j.get("kind") == "rigid" and j.get("a") in parts_by_key and j.get("b") in parts_by_key:
            uf.union(j["a"], j["b"])

    ground_root = uf.find(grounded[0]) if grounded else None
    clusters_raw: dict[str, list[str]] = {}
    for p in parts:
        if p.get("role") == "reference":
            continue
        clusters_raw.setdefault(uf.find(p["key"]), []).append(p["key"])

    groups: list[dict[str, Any]] = []
    cluster_id_of_root: dict[str, str] = {}
    ordered_roots = sorted(
        clusters_raw.keys(),
        key=lambda r: (0 if r == ground_root else 1, r),
    )
    move_seq = 0
    for r in ordered_roots:
        members = sorted(clusters_raw[r])
        is_ground = r == ground_root
        gid = "ground" if is_ground else f"group_{move_seq + 1}"
        if not is_ground:
            move_seq += 1
        cluster_id_of_root[r] = gid
        # Pick largest-volume member as primary representative label & thumbnail key
        rep_key = max(members, key=lambda k: float((parts_by_key.get(k) or {}).get("volume") or 0.0))
        rep_label = (parts_by_key.get(rep_key) or {}).get("label") or rep_key
        total_vol = sum(float((parts_by_key.get(k) or {}).get("volume") or 0.0) for k in members)
        groups.append(
            {
                "id": gid,
                "leader": r,
                "label": f"固定机架组 ({rep_label})" if is_ground else f"运动构件组 {move_seq} ({rep_label})",
                "grounded": is_ground,
                "representative_part": rep_key,
                "members": members,
                "member_count": len(members),
                "volume_mm3": round(total_vol, 3),
            }
        )

    part_to_group: dict[str, str] = {}
    for g in groups:
        for m in g["members"]:
            part_to_group[m] = g["id"]

    diag = asm.get("diagnosis") or (diagnose_assembly(asm) if raw_joints else None)
    blocking_indices = {int(b["index"]) for b in ((diag or {}).get("blocking_joints") or []) if "index" in b}

    kinematic_edges: list[dict[str, Any]] = []
    pending_queue: list[dict[str, Any]] = []
    # Fundamental cycle detection over non-rigid edges between rigid clusters
    cycle_uf = _UF()
    adj_graph: dict[str, list[tuple[str, int]]] = {}
    cycles: list[dict[str, Any]] = []

    for idx, j in enumerate(raw_joints):
        ka, kb = str(j.get("a") or ""), str(j.get("b") or "")
        ga, gb = part_to_group.get(ka, ka), part_to_group.get(kb, kb)
        status_raw = str(j.get("status") or ("confirmed" if overridden else "verified"))
        origin_kind = (
            "pending_confirmation"
            if (j.get("ambiguity") or status_raw in ("inferred", "pending_confirmation"))
            else ("confirmed" if overridden or status_raw == "confirmed" else "native")
        )
        edge_doc = {
            "index": idx,
            "kind": j.get("kind"),
            "label": j.get("label") or f"#{idx}",
            "a": ka,
            "b": kb,
            "group_a": ga,
            "group_b": gb,
            "origin": j.get("origin"),
            "axis": j.get("axis"),
            "limits": j.get("limits"),
            "dof": j.get("dof", 0 if j.get("kind") == "rigid" else 1),
            "source_kind": origin_kind,
            "confidence": j.get("confidence"),
            "ambiguity": j.get("ambiguity"),
            "candidates": j.get("candidates") or j.get("ambiguous_kinds") or [],
            "blocking": idx in blocking_indices,
        }
        kinematic_edges.append(edge_doc)
        if origin_kind == "pending_confirmation":
            pending_queue.append(edge_doc)

        if j.get("kind") != "rigid" and ga != gb:
            if not cycle_uf.union(ga, gb):
                # BFS shortest path in current spanning forest to extract exact closed loop
                visited = {ga}
                q: list[tuple[str, list[str], list[int]]] = [(ga, [ga], [])]
                loop_groups: list[str] = [ga, gb]
                loop_joints: list[int] = [idx]
                while q:
                    cur, g_path, j_path = q.pop(0)
                    if cur == gb:
                        loop_groups = g_path
                        loop_joints = [*j_path, idx]
                        break
                    for nb, e_i in adj_graph.get(cur, ()):
                        if nb not in visited:
                            visited.add(nb)
                            q.append((nb, [*g_path, nb], [*j_path, e_i]))
                cycles.append(
                    {
                        "id": f"loop_{len(cycles) + 1}",
                        "groups": loop_groups,
                        "joints": loop_joints,
                    }
                )
            else:
                adj_graph.setdefault(ga, []).append((gb, idx))
                adj_graph.setdefault(gb, []).append((ga, idx))

    return {
        "groups": groups,
        "part_to_group": part_to_group,
        "joints": kinematic_edges,
        "couplings": couplings,
        "cycles": cycles,
        "pending_queue": pending_queue,
        "overridden": overridden,
        "has_native_assembly": bool(asm.get("has_native_assembly")),
        "diagnosis": diag,
    }


def probe_candidates_bidirectional(
    shapes: dict[str, Any],
    inferred: dict[str, Any],
    *,
    parts_meta: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate candidate joints via bidirectional (+delta / -delta) kinematic chain solving & collision checks.

    Never collapses a joint to rigid solely because one direction hits a mechanical limit!
    """
    joints = [dict(j) for j in (inferred.get("joints") or [])]
    grounded = list(inferred.get("grounded") or [])
    if not joints or not shapes:
        return dict(inferred, joints=joints)

    keys = sorted(shapes.keys())
    raw_shapes = {k: (shapes[k].wrapped if hasattr(shapes[k], "wrapped") else shapes[k]) for k in keys}
    coal_metas = build_coal_bvhs(raw_shapes, parts_meta=parts_meta)
    eye4 = np.eye(4, dtype=np.float64)

    # Measure zero-pose baseline overlap on direct joint pairs so press-fits aren't misread as new collisions
    zero_overlaps: dict[tuple[str, str], float] = {}
    for j in joints:
        a, b = j.get("a"), j.get("b")
        if a in raw_shapes and b in raw_shapes:
            pk = tuple(sorted((a, b)))
            if pk not in zero_overlaps:
                cd0 = coal_pair_distance(coal_metas[a], eye4, coal_metas[b], eye4)
                if cd0 <= MESH_SAFETY_MARGIN:
                    v0, _ = _exact_boolean_overlap(raw_shapes[a], raw_shapes[b])
                    zero_overlaps[pk] = v0
                else:
                    zero_overlaps[pk] = 0.0

    def _pose_new_penetration_mm3(poses: dict[str, np.ndarray]) -> tuple[float, list[str] | None]:
        # Check pairs that actually moved relative to each other
        moved = [k for k in keys if float(np.max(np.abs(poses.get(k, eye4) - eye4))) > 1e-5]
        if not moved:
            return 0.0, None
        moved_set = set(moved)
        worst_delta = 0.0
        worst_pair: list[str] | None = None
        for idx_a, a in enumerate(keys):
            for b in keys[idx_a + 1 :]:
                if a not in moved_set and b not in moved_set:
                    continue
                pa, pb = poses.get(a, eye4), poses.get(b, eye4)
                if float(np.max(np.abs(np.linalg.inv(pa) @ pb - eye4))) <= 1e-5:
                    continue
                cd = coal_pair_distance(coal_metas[a], pa, coal_metas[b], pb)
                if cd > MESH_SAFETY_MARGIN:
                    continue
                pk = tuple(sorted((a, b)))
                base_v = zero_overlaps.get(pk)
                if base_v is None:
                    cd0 = coal_pair_distance(coal_metas[a], eye4, coal_metas[b], eye4)
                    base_v = _exact_boolean_overlap(raw_shapes[a], raw_shapes[b])[0] if cd0 <= MESH_SAFETY_MARGIN else 0.0
                    zero_overlaps[pk] = base_v
                vol, _ = _exact_boolean_overlap(_pose_raw_shape(raw_shapes[a], pa), _pose_raw_shape(raw_shapes[b], pb))
                delta_v = max(0.0, vol - base_v)
                if delta_v > VOLUME_EPS + 1e-3 and delta_v > worst_delta:
                    worst_delta = delta_v
                    worst_pair = [a, b]
        return worst_delta, worst_pair

    # Probe every non-rigid OR ambiguous joint by temporarily testing its movable candidate kind in the chain
    for idx, j in enumerate(joints):
        amb_kinds = list(j.get("ambiguous_kinds") or [])
        cur_kind = str(j.get("kind") or "rigid")
        test_kind = (
            cur_kind
            if cur_kind in ("revolute", "slider")
            else next((k for k in amb_kinds if k in ("revolute", "slider")), None)
        )
        if test_kind is None or not j.get("origin") or not j.get("axis"):
            continue

        trial_joints = [
            {
                "a": item["a"],
                "b": item["b"],
                "kind": (test_kind if k_i == idx else ("revolute" if item["kind"] == "cylindrical" else item["kind"])),
                "origin": item.get("origin"),
                "axis": item.get("axis"),
            }
            for k_i, item in enumerate(joints)
        ]
        trial_asm = {"grounded": grounded, "joints": trial_joints, "constraints": [], "couplings": []}
        deltas = (0.2, 1.5, 4.0) if test_kind == "revolute" else (0.1, 0.8, 2.0)
        unit = "deg" if test_kind == "revolute" else "mm"

        try:
            km = KinematicChainModel(trial_asm, driver_index=idx)
        except Exception as exc:
            j["probe"] = {"status": "chain_error", "detail": str(exc)[:120]}
            continue

        dir_results: dict[str, dict[str, Any]] = {}
        for sign, d_name in ((1.0, "positive"), (-1.0, "negative")):
            max_free = 0.0
            blocked_at: float | None = None
            blocker: list[str] | None = None
            kin_locked = False
            max_res = 0.0
            guess = None
            for mag in deltas:
                q_try = sign * mag
                try:
                    sol = km.solve(q_try, initial_guess=guess, ignore_limits=True)
                    guess = sol["q_free"]
                    max_res = max(max_res, float(sol["pos_residual_mm"]))
                except ValueError:
                    kin_locked = True
                    break
                dv, pair_hit = _pose_new_penetration_mm3(sol["poses"])
                if dv > 5e-3:
                    blocked_at = round(q_try, 4)
                    blocker = pair_hit
                    break
                max_free = mag
            dir_results[d_name] = {
                "free_travel": max_free,
                "blocked_at": blocked_at,
                "blocker": blocker,
                "kinematic_lockout": kin_locked,
                "max_residual_mm": round(max_res, 7),
            }

        pos_r, neg_r = dir_results["positive"], dir_results["negative"]
        pos_free = pos_r["free_travel"] > 0.0
        neg_free = neg_r["free_travel"] > 0.0

        base_conf = float(j.get("confidence") or 0.75)
        if pos_free and neg_free:
            probe_state = "bidirectional_free"
            candidates = [
                {"kind": test_kind, "confidence": round(min(0.96, max(base_conf, 0.86)), 3), "reason": f"正反双向微动 ±{min(pos_r['free_travel'], neg_r['free_travel'])}{unit} 均闭合且无干涉"},
                {"kind": "rigid", "confidence": 0.22, "reason": "若实际由未建模紧固件锁死可切换为固定"},
            ]
            # Keep original kind decision if it was a dead-end axisymmetric cap, otherwise promote confirmed motion
            if cur_kind == test_kind:
                j["confidence"] = candidates[0]["confidence"]
        elif pos_free != neg_free:
            free_side = "正向" if pos_free else "反向"
            stop_side = "反向" if pos_free else "正向"
            probe_state = "one_sided_mechanical_stop"
            # CRITICAL FIX: Never classify one-sided limit contact as rigid! Preserve/promote movable candidate!
            j["kind"] = test_kind
            j["confidence"] = round(min(0.92, max(base_conf, 0.82)), 3)
            j["ambiguity"] = f"零位恰处于{stop_side}机械限位边界，{free_side}可自由运动（保留为运动副）"
            candidates = [
                {"kind": test_kind, "confidence": j["confidence"], "reason": f"{free_side}微动无干涉，{stop_side}接触机械限位"},
                {"kind": "rigid", "confidence": 0.28, "reason": "备选固定连接"},
            ]
        elif pos_r["kinematic_lockout"] and neg_r["kinematic_lockout"]:
            probe_state = "kinematic_chain_locked"
            candidates = [
                {"kind": cur_kind, "confidence": round(base_conf, 3), "reason": "受当前闭环约束限制无法单独微动，需结合整链耦合确认"},
            ]
        else:
            probe_state = "bidirectional_interlocked"
            candidates = [
                {"kind": "rigid", "confidence": 0.86, "reason": f"正反双向微动 {deltas[0]}{unit} 即与邻件发生硬实体止口干涉"},
                {"kind": test_kind, "confidence": 0.34, "reason": "若为未建模齿轮啮合或柔性衬套可手动改为运动副"},
            ]
            if j.get("ambiguity"):
                j["kind"] = "rigid"
                j["confidence"] = 0.86
                j["ambiguity"] = f"双向微动均被邻件台阶限死（{pos_r['blocker'] or neg_r['blocker']}），推断为固定止口；若为齿轮/柔性件可改回 {test_kind}"

        j["probe"] = {
            "state": probe_state,
            "tested_kind": test_kind,
            "unit": unit,
            "positive": pos_r,
            "negative": neg_r,
        }
        j["candidates"] = candidates

    out = dict(inferred)
    out["joints"] = joints
    out["probed"] = True
    return out

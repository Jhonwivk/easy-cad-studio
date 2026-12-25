"""Hierarchical Engineering Rules engine for DMU verification.

Separates raw geometric calculation results from engineering rule verdicts (`pass | warning | fail | exempt | unverified`).
Scope precedence: `case_pair > pair > sensor > category > global > template`.
"""

from __future__ import annotations

from typing import Any

from studio.dmu.models import DmuIssue, DmuRule

_SCOPE_RANK = {
    "template": 10,
    "global": 20,
    "category": 30,
    "sensor": 40,
    "pair": 50,
    "case_pair": 60,
}


def _matches_category(part_meta: dict[str, Any] | None, cat: str | None) -> bool:
    if not cat:
        return True
    if not part_meta:
        return False
    c_low = cat.strip().lower()
    role = str(part_meta.get("role") or "").lower()
    pdef = str(part_meta.get("part_def") or "").lower()
    lbl = str(part_meta.get("label") or "").lower()
    key = str(part_meta.get("key") or "").lower()
    return c_low in (role, pdef) or c_low in lbl or c_low in key


def resolve_effective_pair_clearance_rule(
    rules: list[DmuRule],
    part_a: str,
    part_b: str,
    *,
    case_id: str | None = None,
    parts_by_key: dict[str, dict[str, Any]] | None = None,
) -> DmuRule | None:
    """Return the highest-precedence enabled `min_clearance` rule governing `(part_a, part_b)` in `case_id`."""
    pair_norm = {part_a, part_b}
    best: DmuRule | None = None
    best_rank = (-1, -1)
    pmap = parts_by_key or {}

    for r in rules:
        if not r.enabled or r.kind != "min_clearance":
            continue
        matched = False
        if r.scope == "case_pair":
            matched = r.case_id == case_id and {r.part_a, r.part_b} == pair_norm
        elif r.scope == "pair":
            matched = {r.part_a, r.part_b} == pair_norm
        elif r.scope == "category":
            ma, mb = pmap.get(part_a), pmap.get(part_b)
            matched = (
                (_matches_category(ma, r.category_a) and _matches_category(mb, r.category_b))
                or (_matches_category(ma, r.category_b) and _matches_category(mb, r.category_a))
            )
        elif r.scope in ("global", "template"):
            matched = True

        if matched:
            rk = (_SCOPE_RANK.get(r.scope, 0), int(r.priority))
            if rk > best_rank:
                best_rank = rk
                best = r
    return best


def evaluate_engineering_rules(
    rules: list[DmuRule],
    *,
    static_clash: dict[str, Any] | None,
    case_results: list[dict[str, Any]],
    sensor_results_by_case: dict[str, list[dict[str, Any]]],
    parts_meta: list[dict[str, Any]],
    hardpoint_drifts: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[DmuIssue], str]:
    """Evaluate all enabled engineering rules against static & dynamic evidence.

    Returns `(rule_verdicts, engineering_issues, overall_engineering_status)`.
    Never marks a rule as `pass` if all governing load cases failed to solve (`unverified`).
    """
    pmap = {p["key"]: p for p in (parts_meta or []) if isinstance(p, dict) and p.get("key")}
    verdicts: list[dict[str, Any]] = []
    issues: list[DmuIssue] = []

    any_unsolved_cases = any(int(c.get("unsolved_count") or 0) > 0 for c in case_results)
    total_solved_frames = sum(int(c.get("solved_count") or 0) for c in case_results)

    # Always flag unsolved kinematic load cases / poses explicitly so they can NEVER masquerade as safe
    for c_res in case_results:
        unsolved_n = int(c_res.get("unsolved_count") or 0)
        if unsolved_n > 0:
            issues.append(
                DmuIssue(
                    id=f"iss_unsolved_{c_res['case_id']}",
                    kind="unsolved_case",
                    severity="critical",
                    case_id=c_res["case_id"],
                    summary=f"工况「{c_res.get('name') or c_res['case_id']}」有 {unsolved_n} 个姿态无法装配闭合（未验证，不计为通过）",
                    recommendation="请核查驱动行程是否超出机构可达空间或存在死点/过约束",
                )
            )

    for r in rules:
        if not r.enabled:
            continue
        code = r.code or r.id.upper()
        if r.exempt:
            verdicts.append(
                {
                    "rule_id": r.id,
                    "code": code,
                    "name": r.name,
                    "kind": r.kind,
                    "scope": r.scope,
                    "status": "exempt",
                    "measured": None,
                    "required": r.min_val if r.min_val is not None else r.max_val,
                    "unit": r.unit,
                    "exempt_reason": r.exempt_reason or "工程师已记录豁免",
                }
            )
            continue

        if r.kind == "no_clash":
            static_hard = list((static_clash or {}).get("hard_clashes") or [])
            dyn_hits = [
                (c["case_id"], ev)
                for c in case_results
                for ev in (c.get("events") or [])
                if ev.get("kind") == "peak_overlap"
            ]
            if static_hard or dyn_hits:
                worst_vol = max(
                    [float(h.get("overlap_mm3") or 0.0) for h in static_hard]
                    + [float(ev.get("overlap_mm3") or 0.0) for _, ev in dyn_hits],
                    default=0.0,
                )
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "fail",
                        "measured": round(worst_vol, 5),
                        "required": 0.0,
                        "unit": "mm3",
                        "detail": f"静态硬干涉 {len(static_hard)} 处 · 动态碰撞峰值 {len(dyn_hits)} 处",
                    }
                )
                for h in static_hard:
                    issues.append(
                        DmuIssue(
                            id=f"iss_sclash_{h['a']}_{h['b']}",
                            kind="hard_clash",
                            severity="critical",
                            rule_id=r.id,
                            rule_code=code,
                            parts=[h["a"], h["b"]],
                            measured=h.get("overlap_mm3"),
                            required=0.0,
                            unit="mm3",
                            summary=f"静态硬干涉 {h['a']} ↔ {h['b']}（重叠 {h.get('overlap_mm3')} mm³）",
                            recommendation=(
                                f"建议沿最小分离方向 {h.get('min_separation_vector_mm')} mm 退让"
                                if h.get("min_separation_vector_mm")
                                else "调整配合面间隙或局部避让槽"
                            ),
                        )
                    )
                for cid, ev in dyn_hits:
                    pts = ev.get("parts") or []
                    issues.append(
                        DmuIssue(
                            id=f"iss_dclash_{cid}_{'_'.join(pts)}",
                            kind="dynamic_clash",
                            severity="critical",
                            case_id=cid,
                            rule_id=r.id,
                            rule_code=code,
                            parts=pts,
                            at_pose=ev.get("driver_values") or {},
                            measured=ev.get("overlap_mm3"),
                            required=0.0,
                            unit="mm3",
                            summary=f"动态碰撞 {' ↔ '.join(pts)}（最大重叠 {ev.get('overlap_mm3')} mm³ @ {ev.get('driver_values')}）",
                            recommendation="可在保持安装硬点与驱动行程不变前提下优化局部包络轮廓",
                        )
                    )
            elif case_results and total_solved_frames == 0:
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "unverified",
                        "measured": None,
                        "required": 0.0,
                        "unit": "mm3",
                        "detail": "无成功求解的运动姿态，无法核实动态干涉",
                    }
                )
            else:
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "warning" if any_unsolved_cases else "pass",
                        "measured": 0.0,
                        "required": 0.0,
                        "unit": "mm3",
                        "detail": "存在部分未闭合工况需复核" if any_unsolved_cases else "全部已验证工况零硬干涉",
                    }
                )

        elif r.kind == "min_clearance":
            req_gap = float(r.min_val or 0.0)
            observed: list[tuple[float, list[str], str | None, dict[str, float]]] = []
            # Check matching sensor curves first (exact pair dynamic gap)
            for cid, s_list in sensor_results_by_case.items():
                if r.case_id and r.case_id != cid:
                    continue
                for sr in s_list:
                    if sr.get("kind") in ("min_dynamic_gap", "plane_distance") and sr.get("min") is not None:
                        sa, sb = str(sr.get("part_a") or ""), str(sr.get("part_b") or "")
                        eff = resolve_effective_pair_clearance_rule(rules, sa, sb, case_id=cid, parts_by_key=pmap)
                        if eff and eff.id == r.id:
                            observed.append((float(sr["min"]), [sa, sb], cid, sr.get("min_at") or {}))

            # Check tight_clearances & global min clearance across cases
            for c in case_results:
                cid = c["case_id"]
                if r.case_id and r.case_id != cid:
                    continue
                for tc in c.get("tight_clearances") or []:
                    ta, tb = str(tc["a"]), str(tc["b"])
                    eff = resolve_effective_pair_clearance_rule(rules, ta, tb, case_id=cid, parts_by_key=pmap)
                    if eff and eff.id == r.id:
                        observed.append((float(tc["distance_mm"]), [ta, tb], cid, tc.get("at_pose") or {}))
                if r.scope in ("global", "template") and c.get("min_clearance_mm") is not None:
                    mp = c.get("min_clearance_pair") or []
                    if len(mp) == 2:
                        eff = resolve_effective_pair_clearance_rule(rules, mp[0], mp[1], case_id=cid, parts_by_key=pmap)
                        if eff and eff.id == r.id:
                            observed.append((float(c["min_clearance_mm"]), list(mp), cid, c.get("min_clearance_at") or {}))
                elif r.scope in ("pair", "case_pair") and r.part_a and r.part_b:
                    # Also check static tight clearances
                    for stc in (static_clash or {}).get("tight_clearances") or []:
                        if {stc["a"], stc["b"]} == {r.part_a, r.part_b}:
                            observed.append((float(stc["distance_mm"]), [r.part_a, r.part_b], None, {}))

            if not observed:
                st = "unverified" if (r.scope in ("pair", "case_pair") and not case_results) else "pass"
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": st,
                        "measured": None,
                        "required": req_gap,
                        "unit": "mm",
                        "detail": "未检出低于阈值的邻近间隙" if st == "pass" else "缺少对应零件对的测距样本",
                    }
                )
            else:
                worst_d, w_pair, w_cid, w_pose = min(observed, key=lambda it: it[0])
                passed = worst_d >= req_gap - 1e-5
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "pass" if passed else "fail",
                        "measured": round(worst_d, 5),
                        "required": req_gap,
                        "unit": "mm",
                        "parts": w_pair,
                        "case_id": w_cid,
                        "at_pose": w_pose,
                        "detail": f"最小间隙 {worst_d:.3f} mm（要求 ≥ {req_gap:.3f} mm）",
                    }
                )
                if not passed:
                    issues.append(
                        DmuIssue(
                            id=f"iss_rule_{r.id}",
                            kind="tight_clearance",
                            severity="warning" if worst_d > 0.0 else "critical",
                            case_id=w_cid,
                            rule_id=r.id,
                            rule_code=code,
                            parts=w_pair,
                            at_pose=w_pose,
                            measured=round(worst_d, 5),
                            required=req_gap,
                            unit="mm",
                            summary=f"[{code}] {' ↔ '.join(w_pair)} 间隙不足：实测 {worst_d:.3f} mm < 要求 {req_gap:.3f} mm（差 {req_gap - worst_d:.3f} mm）",
                            recommendation=f"将该局部间隙扩大至少 {req_gap - worst_d:.2f} mm",
                        )
                    )

        elif r.kind in ("sensor_bound", "max_swing_angle", "stroke_range"):
            matched_vals: list[tuple[float, float, str, dict[str, Any]]] = []
            for cid, s_list in sensor_results_by_case.items():
                for sr in s_list:
                    if r.sensor_id and sr.get("id") != r.sensor_id:
                        continue
                    if not r.sensor_id and r.kind == "max_swing_angle" and sr.get("kind") not in ("axis_angle", "relative_rotation"):
                        continue
                    if not r.sensor_id and r.kind == "stroke_range" and sr.get("kind") not in ("relative_translation", "directional_displacement", "point_distance"):
                        continue
                    if sr.get("min") is not None and sr.get("max") is not None:
                        matched_vals.append((float(sr["min"]), float(sr["max"]), cid, sr))

            if not matched_vals and r.kind == "stroke_range" and r.joint_index is not None:
                for c in case_results:
                    for jt in c.get("joint_trajectories") or []:
                        if jt.get("joint") == r.joint_index:
                            matched_vals.append((0.0, float(jt.get("span") or 0.0), c["case_id"], jt))

            if not matched_vals:
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "unverified",
                        "measured": None,
                        "required": r.max_val if r.max_val is not None else r.min_val,
                        "unit": r.unit,
                        "detail": "未关联有效传感器或关节行程读数",
                    }
                )
            else:
                obs_min = min(m[0] for m in matched_vals)
                obs_max = max(m[1] for m in matched_vals)
                ok_min = r.min_val is None or obs_min >= float(r.min_val) - 1e-5
                ok_max = r.max_val is None or obs_max <= float(r.max_val) + 1e-5
                passed = ok_min and ok_max
                meas = obs_max if r.max_val is not None else obs_min
                req_v = r.max_val if r.max_val is not None else r.min_val
                verdicts.append(
                    {
                        "rule_id": r.id,
                        "code": code,
                        "name": r.name,
                        "kind": r.kind,
                        "scope": r.scope,
                        "status": "pass" if passed else "fail",
                        "measured": round(meas, 5),
                        "required": req_v,
                        "unit": r.unit,
                        "detail": f"范围 [{obs_min:.3f}, {obs_max:.3f}] {r.unit}",
                    }
                )
                if not passed:
                    issues.append(
                        DmuIssue(
                            id=f"iss_rule_{r.id}",
                            kind="rule_violation",
                            severity="warning",
                            rule_id=r.id,
                            rule_code=code,
                            measured=round(meas, 5),
                            required=req_v,
                            unit=r.unit,
                            summary=f"[{code}] {r.name} 超出工程限值：实测 {meas:.3f} {r.unit}",
                            recommendation="调整连杆几何比例或行程限位以满足规则区间",
                        )
                    )

        elif r.kind == "hardpoints_frozen":
            tol = float(r.max_val if r.max_val is not None else 0.05)
            drifts = list(hardpoint_drifts or [])
            worst_shift = max((float(d.get("shift_mm") or 0.0) for d in drifts), default=0.0)
            missing = any(d.get("kind") == "connector_missing" for d in drifts)
            passed = (not missing) and worst_shift <= tol + 1e-6
            verdicts.append(
                {
                    "rule_id": r.id,
                    "code": code,
                    "name": r.name,
                    "kind": r.kind,
                    "scope": r.scope,
                    "status": "pass" if passed else "fail",
                    "measured": round(worst_shift, 5),
                    "required": tol,
                    "unit": "mm",
                    "detail": "存在丢失的安装接口" if missing else f"最大硬点偏移 {worst_shift:.4f} mm (允许 ≤ {tol} mm)",
                }
            )
            if not passed:
                issues.append(
                    DmuIssue(
                        id=f"iss_hp_{r.id}",
                        kind="rule_violation",
                        severity="critical",
                        rule_id=r.id,
                        rule_code=code,
                        measured=round(worst_shift, 5),
                        required=tol,
                        unit="mm",
                        summary=f"[{code}] 安装硬点发生越界漂移 ({worst_shift:.3f} mm > {tol:.3f} mm)",
                        recommendation="恢复原安装连接器基准坐标，仅修改允许改动的包络截面",
                    )
                )

    has_fail = any(v["status"] == "fail" for v in verdicts) or any(i.severity == "critical" for i in issues)
    has_warn = any(v["status"] in ("warning", "unverified") for v in verdicts) or any_unsolved_cases or bool(issues)
    overall = "fail" if has_fail else ("warning" if has_warn else ("unverified" if not verdicts else "pass"))
    return verdicts, issues, overall

"""Cross-Run DMU comparison & Anti-Cheating Design Lock audit engine."""

from __future__ import annotations

from typing import Any

from studio.checks.review import compute_interface_drifts
from studio.geometry.mesh import classify_change


def _issue_signature(iss: dict[str, Any]) -> str:
    kind = str(iss.get("kind") or "")
    parts = "|".join(sorted(str(p) for p in (iss.get("parts") or [])))
    rule = str(iss.get("rule_code") or iss.get("rule_id") or "")
    case = str(iss.get("case_id") or "")
    return f"{kind}:{parts}:{rule}:{case}"


def compare_runs(
    base_run: dict[str, Any],
    target_run: dict[str, Any],
    *,
    base_report: dict[str, Any] | None = None,
    target_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare two immutable DMU Runs and audit Design Lock guardrails (hardpoints, locked parts, travel limits, rules)."""
    b_snap = base_run.get("snapshot") or {}
    t_snap = target_run.get("snapshot") or {}
    b_study = b_snap.get("study_snapshot") or {}
    t_study = t_snap.get("study_snapshot") or {}
    locks = b_study.get("design_locks") or {}

    guardrail_violations: list[dict[str, Any]] = []

    # 1. Audit locked parts fingerprint invariance
    locked_fps: dict[str, Any] = b_snap.get("locked_fingerprints") or {}
    if target_report and locked_fps:
        t_parts = {p["key"]: p for p in (target_report.get("parts") or []) if isinstance(p, dict) and p.get("key")}
        for lk, base_fp in locked_fps.items():
            tp = t_parts.get(lk)
            if tp is None:
                guardrail_violations.append(
                    {"kind": "locked_part_deleted", "part": lk, "detail": f"已锁定保护的零件 {lk} 在新版本中被删除"}
                )
            elif tp.get("fingerprint") and classify_change(base_fp, tp["fingerprint"]) != "unchanged":
                guardrail_violations.append(
                    {
                        "kind": "locked_part_modified",
                        "part": lk,
                        "detail": f"已锁定保护的零件 {lk} 发生了未授权的几何或位置改动",
                    }
                )

    # 2. Audit frozen hardpoints / assembly connectors
    frozen_hp_keys = set(locks.get("hardpoints_frozen") or [])
    hp_tol = float(locks.get("hardpoint_tol_mm", 0.05))
    if base_report and target_report and frozen_hp_keys:
        drifts = compute_interface_drifts(base_report, target_report, pos_tol_mm=hp_tol)
        for d in drifts:
            if d.get("part") in frozen_hp_keys:
                guardrail_violations.append(
                    {
                        "kind": "hardpoint_drifted",
                        "part": d.get("part"),
                        "interface": d.get("interface"),
                        "detail": d.get("detail") or f"锁定的安装硬点 {d.get('part')}.{d.get('interface')} 发生偏移",
                    }
                )

    # 3. Audit against shrinking driver travel ranges or deleting movable joints to fake a pass
    if locks.get("lock_driver_limits", True):
        b_drvs = {int(d["joint"]): d.get("range") for d in (b_study.get("drivers") or []) if "joint" in d}
        t_drvs = {int(d["joint"]): d.get("range") for d in (t_study.get("drivers") or []) if "joint" in d}
        shrunk_joints: set[int] = set()
        for j_id, b_rng in b_drvs.items():
            if j_id not in t_drvs:
                guardrail_violations.append(
                    {"kind": "driver_removed", "joint": j_id, "detail": f"复验算例删除了原驱动运动副 #{j_id}"}
                )
            elif b_rng and t_drvs[j_id]:
                b_span = abs(float(b_rng[1]) - float(b_rng[0]))
                t_span = abs(float(t_drvs[j_id][1]) - float(t_drvs[j_id][0]))
                if t_span < b_span - 1e-4:
                    shrunk_joints.add(j_id)
                    guardrail_violations.append(
                        {
                            "kind": "travel_range_shrunk",
                            "joint": j_id,
                            "detail": f"驱动副 #{j_id} 行程范围从 {b_rng} 被缩小为 {t_drvs[j_id]}（禁止靠缩减行程掩盖干涉）",
                        }
                    )
        # Also audit per-case range overrides so shrinking a case's ranges directly cannot bypass the guardrail
        b_cases = {str(c.get("id")): c for c in (b_study.get("cases") or []) if c.get("enabled", True)}
        t_cases = {str(c.get("id")): c for c in (t_study.get("cases") or []) if c.get("enabled", True)}
        for cid, bc in b_cases.items():
            tc = t_cases.get(cid)
            if tc is None:
                guardrail_violations.append(
                    {
                        "kind": "case_removed_or_disabled",
                        "case_id": cid,
                        "detail": f"复验算例移除了原启用工况「{bc.get('name') or cid}」（禁止靠停用工况掩盖干涉）",
                    }
                )
                continue
            b_ranges = bc.get("ranges") or {}
            t_ranges = tc.get("ranges") or {}
            for j_key, b_rng in b_ranges.items():
                try:
                    j_num = int(j_key)
                except ValueError:
                    j_num = -1
                if j_num in shrunk_joints:
                    continue
                t_rng = t_ranges.get(j_key) or t_drvs.get(j_num)
                if b_rng and t_rng:
                    b_span = abs(float(b_rng[1]) - float(b_rng[0]))
                    t_span = abs(float(t_rng[1]) - float(t_rng[0]))
                    if t_span < b_span - 1e-4:
                        guardrail_violations.append(
                            {
                                "kind": "case_range_shrunk",
                                "case_id": cid,
                                "joint": j_num,
                                "detail": f"工况「{bc.get('name') or cid}」驱动 #{j_key} 行程从 {b_rng} 被缩小为 {t_rng}",
                            }
                        )

    # 4. Audit against loosening engineering rules
    if locks.get("lock_rules", True):
        b_rules = {r["id"]: r for r in (b_study.get("rules") or []) if r.get("enabled", True)}
        t_rules = {r["id"]: r for r in (t_study.get("rules") or []) if r.get("enabled", True)}
        for rid, br in b_rules.items():
            tr = t_rules.get(rid)
            if tr is None or tr.get("exempt"):
                guardrail_violations.append(
                    {"kind": "rule_disabled_or_exempted", "rule_id": rid, "detail": f"原工程规则 {br.get('name')} 被禁用或违规豁免"}
                )
            elif br.get("min_val") is not None and tr.get("min_val") is not None and float(tr["min_val"]) < float(br["min_val"]) - 1e-6:
                guardrail_violations.append(
                    {
                        "kind": "rule_threshold_loosened",
                        "rule_id": rid,
                        "detail": f"规则 {br.get('name')} 最小门槛从 {br['min_val']} 被放宽至 {tr['min_val']}",
                    }
                )

    # 5. Diff engineering issues (resolved / remaining / introduced / unverified)
    b_issues = {_issue_signature(i): i for i in (base_run.get("issues") or [])}
    t_issues = {_issue_signature(i): i for i in (target_run.get("issues") or [])}

    resolved = [b_issues[k] for k in b_issues if k not in t_issues]
    remaining = [t_issues[k] for k in t_issues if k in b_issues]
    introduced = [t_issues[k] for k in t_issues if k not in b_issues]
    unverified = [
        r for r in (target_run.get("rule_verdicts") or []) if r.get("status") == "unverified"
    ]

    # 6. Diff sensor curves extrema
    b_sensors = {
        f"{cid}:{s['id']}": s
        for cid, s_list in (base_run.get("sensors_by_case") or {}).items()
        for s in s_list
    }
    t_sensors = {
        f"{cid}:{s['id']}": s
        for cid, s_list in (target_run.get("sensors_by_case") or {}).items()
        for s in s_list
    }
    sensor_diffs: list[dict[str, Any]] = []
    for skey, ts in t_sensors.items():
        bs = b_sensors.get(skey)
        if bs and bs.get("min") is not None and ts.get("min") is not None:
            sensor_diffs.append(
                {
                    "sensor_key": skey,
                    "name": ts.get("name"),
                    "unit": ts.get("unit"),
                    "base_min": bs.get("min"),
                    "target_min": ts.get("min"),
                    "delta_min": round(float(ts["min"]) - float(bs["min"]), 5),
                    "base_max": bs.get("max"),
                    "target_max": ts.get("max"),
                    "delta_max": round(float(ts["max"]) - float(bs["max"]), 5)
                    if (bs.get("max") is not None and ts.get("max") is not None)
                    else None,
                }
            )

    passed_all = (
        not guardrail_violations
        and target_run.get("engineering_status") == "pass"
        and not introduced
        and not remaining
        and not unverified
    )

    return {
        "base_run_id": base_run.get("id"),
        "target_run_id": target_run.get("id"),
        "base_version": b_snap.get("model_version_id"),
        "target_version": t_snap.get("model_version_id"),
        "guardrail_clean": len(guardrail_violations) == 0,
        "guardrail_violations": guardrail_violations,
        "verdict": "guardrail_violated" if guardrail_violations else ("pass" if passed_all else target_run.get("engineering_status", "fail")),
        "resolved": resolved,
        "remaining": remaining,
        "introduced": introduced,
        "unverified_rules": unverified,
        "sensor_diffs": sensor_diffs,
        "summary": {
            "resolved_count": len(resolved),
            "remaining_count": len(remaining),
            "introduced_count": len(introduced),
            "unverified_count": len(unverified),
            "guardrail_violation_count": len(guardrail_violations),
        },
    }

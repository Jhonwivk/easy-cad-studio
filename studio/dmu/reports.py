"""Unified structured DMU report exporter: machine-readable JSON, engineering CSV tables, and print-ready interactive HTML."""

from __future__ import annotations

import csv
import html
import io
import json
import re
from pathlib import Path
from typing import Any

from studio.dmu.sensors import export_sensors_csv

_TOKEN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]{1,40})\b")


def _replace_part_keys(text: str, part_labels: dict[str, str] | None) -> str:
    if not text or not part_labels:
        return text
    return _TOKEN_RE.sub(lambda m: part_labels.get(m.group(1), m.group(1)), text)


def _fmt_part_list(parts: list[str] | None, part_labels: dict[str, str] | None) -> str:
    labels = part_labels or {}
    return " ↔ ".join(labels.get(str(p), str(p)) for p in (parts or []))


def _fmt_pose_dict(
    pose: dict[str, Any] | None,
    joint_labels: dict[str, tuple[str, str]] | None = None,
) -> str:
    if not pose:
        return "—"
    jmap = joint_labels or {}
    items: list[str] = []
    for k, v in pose.items():
        lbl, unit = jmap.get(str(k), (f"J{k}", ""))
        u_sym = "°" if unit == "deg" else (" mm" if unit == "mm" else "")
        try:
            items.append(f"{lbl}={float(v):.2f}{u_sym}")
        except (TypeError, ValueError):
            items.append(f"{lbl}={v}")
    return ", ".join(items)


def export_cases_summary_csv(
    run_doc: dict[str, Any],
    *,
    part_labels: dict[str, str] | None = None,
) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "case_id",
            "case_name",
            "kind",
            "total_samples",
            "solved_samples",
            "unsolved_samples",
            "has_collision",
            "min_clearance_mm",
            "min_clearance_pair",
            "peak_overlap_mm3",
            "status",
        ]
    )
    labels = part_labels or {}
    for c in run_doc.get("cases") or []:
        pair_str = " <-> ".join(labels.get(str(p), str(p)) for p in (c.get("min_clearance_pair") or []))
        writer.writerow(
            [
                c.get("case_id"),
                c.get("name"),
                c.get("kind"),
                c.get("samples_count", 0),
                c.get("solved_count", 0),
                c.get("unsolved_count", 0),
                1 if c.get("has_collision") else 0,
                c.get("min_clearance_mm", ""),
                pair_str,
                c.get("peak_overlap_mm3", 0.0),
                c.get("status", ""),
            ]
        )
    return buf.getvalue()


def _svg_polyline(xs: list[float], ys: list[float], *, color: str = "#38bdf8", threshold: float | None = None) -> str:
    if len(xs) < 2 or len(xs) != len(ys):
        return ""
    W, H, pad = 540.0, 128.0, 18.0
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    if threshold is not None:
        ymin = min(ymin, threshold)
        ymax = max(ymax, threshold)
    xspan = max(1e-6, xmax - xmin)
    yspan = max(1e-6, ymax - ymin)
    pts = " ".join(
        f"{pad + ((x - xmin) / xspan) * (W - 2 * pad):.1f},{H - pad - ((y - ymin) / yspan) * (H - 2 * pad):.1f}"
        for x, y in zip(xs, ys, strict=True)
    )
    th_line = ""
    if threshold is not None:
        ty = H - pad - ((threshold - ymin) / yspan) * (H - 2 * pad)
        th_line = f'<line x1="{pad}" y1="{ty:.1f}" x2="{W - pad}" y2="{ty:.1f}" stroke="#f59e0b" stroke-dasharray="4 3" stroke-width="1.2"/>'
    return (
        f'<svg viewBox="0 0 {int(W)} {int(H)}" style="width:100%;max-width:560px;height:132px;background:#14171d;border:1px solid #2a303c;border-radius:6px">'
        f"{th_line}"
        f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{pts}"/>'
        f'<text x="{pad}" y="13" fill="#94a3b8" font-size="10" font-family="monospace">max={ymax:.3f} · min={ymin:.3f}</text>'
        f"</svg>"
    )


def render_html_report(
    run_doc: dict[str, Any],
    *,
    project_name: str = "EasyCAD 工程",
    part_labels: dict[str, str] | None = None,
    joint_labels: dict[str, tuple[str, str]] | None = None,
) -> str:
    """Render standalone interactive & print-ready (@media print -> PDF) engineering DMU report."""
    esc = html.escape
    snap = run_doc.get("snapshot") or {}
    counts = run_doc.get("counts") or {}
    eng_status = str(run_doc.get("engineering_status") or "unverified")
    badge_map = {
        "pass": ("通过 PASS", "#10b981"),
        "warning": ("告警 WARNING", "#f59e0b"),
        "fail": ("未通过 FAIL", "#ef4444"),
        "unverified": ("部分未验证 UNVERIFIED", "#64748b"),
    }
    badge_txt, badge_col = badge_map.get(eng_status, ("未知", "#64748b"))

    rules_rows = "".join(
        f"<tr><td><code>{esc(str(v.get('code') or ''))}</code></td>"
        f"<td>{esc(_replace_part_keys(str(v.get('name') or ''), part_labels))}</td>"
        f"<td>{esc(str(v.get('scope') or ''))}</td>"
        f"<td><code>{v.get('measured') if v.get('measured') is not None else '未核实'}</code> {esc(str(v.get('unit') or ''))}</td>"
        f"<td><code>{v.get('required') if v.get('required') is not None else '—'}</code> {esc(str(v.get('unit') or ''))}</td>"
        f"<td><strong>{esc(str(v.get('status') or '').upper())}</strong></td>"
        f"<td>{esc(_replace_part_keys(str(v.get('detail') or v.get('exempt_reason') or ''), part_labels))}</td></tr>"
        for v in (run_doc.get("rule_verdicts") or [])
    )

    events_rows = "".join(
        f"<tr><td>{esc(str(c.get('name') or ev.get('case_id') or ''))}</td>"
        f"<td>{esc(str(ev.get('kind') or ''))}</td>"
        f"<td>{esc(_fmt_part_list(ev.get('parts'), part_labels))}</td>"
        f"<td><code>{esc(_fmt_pose_dict(ev.get('driver_values'), joint_labels))}</code></td>"
        f"<td>{esc(_replace_part_keys(str(ev.get('detail') or ev.get('title') or ''), part_labels))}</td></tr>"
        for c in (run_doc.get("cases") or [])
        for ev in (c.get("events") or [])[:40]
    )

    charts_html_parts: list[str] = []
    for cid, s_list in (run_doc.get("sensors_by_case") or {}).items():
        for sr in s_list:
            xs_raw = sr.get("x_values") or []
            ys_raw = sr.get("values") or []
            pairs = [(float(x), float(y)) for x, y in zip(xs_raw, ys_raw, strict=False) if x is not None and y is not None]
            if len(pairs) >= 2:
                svg = _svg_polyline([p[0] for p in pairs], [p[1] for p in pairs])
                charts_html_parts.append(
                    f'<div class="card"><h4>[{esc(cid)}] {esc(str(sr.get("name")))} ({esc(str(sr.get("unit") or ""))})</h4>'
                    f'<p class="mono">min = {sr.get("min")} · max = {sr.get("max")} · span = {sr.get("span")}</p>{svg}</div>'
                )

    pen_defs = run_doc.get("metric_definitions") or {}
    disclosures = run_doc.get("disclosures") or []

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>DMU 工程分析报告 · {esc(project_name)} · {esc(str(run_doc.get("seq_label") or run_doc.get("id") or ""))}</title>
<style>
  :root {{ --bg:#0f1218; --panel:#171b24; --rule:#2a3140; --ink:#e2e8f0; --muted:#94a3b8; }}
  body {{ font:13px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; background:var(--bg); color:var(--ink); margin:0; padding:28px 36px; }}
  h1,h2,h3,h4 {{ margin:0 0 10px; font-weight:650; }}
  .head {{ display:flex; justify-content:space-between; align-items:flex-start; border-bottom:1px solid var(--rule); padding-bottom:16px; margin-bottom:20px; }}
  .badge {{ padding:5px 12px; border-radius:6px; font-weight:700; color:#fff; background:{badge_col}; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:10px; margin-bottom:20px; }}
  .card {{ background:var(--panel); border:1px solid var(--rule); border-radius:8px; padding:12px 14px; margin-bottom:12px; }}
  .mono, code {{ font-family:"JetBrains Mono","SF Mono",monospace; font-variant-numeric:tabular-nums; font-size:12px; }}
  table {{ width:100%; border-collapse:collapse; margin-bottom:18px; background:var(--panel); border:1px solid var(--rule); }}
  th,td {{ text-align:left; padding:7px 10px; border-bottom:1px solid var(--rule); font-size:12px; }}
  th {{ color:var(--muted); font-weight:600; background:rgba(255,255,255,0.03); }}
  @media print {{
    :root {{ --bg:#ffffff; --panel:#f8fafc; --rule:#cbd5e1; --ink:#0f172a; --muted:#475569; }}
    body {{ padding:12px; }}
  }}
</style>
</head>
<body>
  <header class="head">
    <div>
      <h1>数字样机 (DMU) 工程验证报告</h1>
      <div class="mono">工程：{esc(project_name)} · 算例：{esc(str(run_doc.get("study_name") or ""))} · 记录：{esc(str(run_doc.get("seq_label") or run_doc.get("id") or ""))}</div>
      <div class="mono" style="color:var(--muted)">CAD版本={esc(str(snap.get("model_version_id") or "")[:12])} · 精度={esc(str(snap.get("precision")))} · 模式={esc(str(snap.get("analysis_mode")))} · 时间={esc(str(snap.get("created_at")))}</div>
    </div>
    <div class="badge">{esc(badge_txt)}</div>
  </header>

  <section class="grid">
    <div class="card"><div style="color:var(--muted)">计算执行状态</div><strong class="mono">{esc(str(run_doc.get("execution_status")))}</strong></div>
    <div class="card"><div style="color:var(--muted)">数据有效性</div><strong class="mono">{esc(str(run_doc.get("validity_status")))}</strong></div>
    <div class="card"><div style="color:var(--muted)">工况 / 已求解帧 / 未闭合帧</div><strong class="mono">{counts.get("cases", 0)} / {counts.get("solved_frames", 0)} / {counts.get("unsolved_frames", 0)}</strong></div>
    <div class="card"><div style="color:var(--muted)">静态硬干涉 / 动态碰撞 / 工程问题</div><strong class="mono">{counts.get("static_clashes", 0)} / {counts.get("dynamic_clashes", 0)} / {counts.get("issues", 0)}</strong></div>
  </section>

  <h2>一、快照溯源与计算假设声明</h2>
  <div class="card mono">
    <div>geometry_hash: {esc(str(snap.get("geometry_hash") or ""))}</div>
    <div>mechanism_hash: {esc(str(snap.get("mechanism_hash") or ""))}</div>
    <div>input_hash: {esc(str(snap.get("input_hash") or ""))}</div>
    <ul>{"".join(f"<li>{esc(str(d))}</li>" for d in disclosures)}</ul>
    <div>穿透与退让指标定义：{esc(json.dumps(pen_defs, ensure_ascii=False))}</div>
  </div>

  <h2>二、工程规则核对清单</h2>
  <table>
    <thead><tr><th>编号</th><th>规则名称</th><th>作用域</th><th>实测值</th><th>工程要求</th><th>判定</th><th>说明</th></tr></thead>
    <tbody>{rules_rows or '<tr><td colspan="7">未配置规则</td></tr>'}</tbody>
  </table>

  <h2>三、关键运动事件与干涉定位</h2>
  <table>
    <thead><tr><th>工况</th><th>事件类型</th><th>关联零件</th><th>驱动参数</th><th>工程读数</th></tr></thead>
    <tbody>{events_rows or '<tr><td colspan="5">全过程未触发异常事件</td></tr>'}</tbody>
  </table>

  <h2>四、动态测量传感器与工程特性曲线</h2>
  {"".join(charts_html_parts) or '<p>本算例未启用动态传感器曲线。</p>'}
</body>
</html>"""


def export_all_report_artifacts(
    run_doc: dict[str, Any],
    out_dir: Path,
    *,
    project_name: str = "EasyCAD 工程",
    part_labels: dict[str, str] | None = None,
    joint_labels: dict[str, tuple[str, str]] | None = None,
) -> dict[str, str]:
    """Write flat `dmu_full_report.json`, `dmu_cases.csv`, `dmu_curves_<case>.csv`, and `dmu_report.html` into `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}

    json_file = "dmu_full_report.json"
    (out_dir / json_file).write_bytes(json.dumps(run_doc, ensure_ascii=False, indent=2).encode("utf-8"))
    files["json"] = json_file

    cases_csv = "dmu_cases.csv"
    (out_dir / cases_csv).write_text(
        export_cases_summary_csv(run_doc, part_labels=part_labels), encoding="utf-8"
    )
    files["cases_csv"] = cases_csv

    sensors_by_case = run_doc.get("sensors_by_case") or {}
    for c in run_doc.get("cases") or []:
        cid = c["case_id"]
        c_frames = c.get("spectrum") or []
        csv_name = f"dmu_curves_{cid}.csv"
        (out_dir / csv_name).write_text(
            export_sensors_csv(c.get("name") or cid, c_frames, sensors_by_case.get(cid) or []),
            encoding="utf-8",
        )
        files[f"curves_{cid}_csv"] = csv_name

    html_file = "dmu_report.html"
    (out_dir / html_file).write_text(
        render_html_report(
            run_doc,
            project_name=project_name,
            part_labels=part_labels,
            joint_labels=joint_labels,
        ),
        encoding="utf-8",
    )
    files["html"] = html_file
    return files

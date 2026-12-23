"""Headless multi-view mesh renderer for AI visual self-inspection.
Inputs: indexed part meshes (p-*.json), report metadata and optional overlap meshes.
Outputs: crisp orthographic/isometric PNG contact sheets using only numpy and Pillow.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

VIEWS: dict[str, tuple[str, tuple[float, float, float], tuple[float, float, float]]] = {
    "iso": ("ISO", (1.0, -1.0, 0.85), (0.0, 0.0, 1.0)),
    "iso_back": ("ISO BACK", (-1.0, 1.0, 0.85), (0.0, 0.0, 1.0)),
    "front": ("FRONT (-Y)", (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ("BACK (+Y)", (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ("RIGHT (+X)", (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ("LEFT (-X)", (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ("TOP (+Z)", (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ("BOTTOM (-Z)", (0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
}

DEFAULT_VIEWS = ("iso", "front", "right", "top")
MAX_TRIANGLES_PER_PANEL = 55_000


def _hex_rgb(color: str | None) -> tuple[int, int, int]:
    if isinstance(color, str) and len(color) == 7 and color.startswith("#"):
        try:
            return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))
        except ValueError:
            pass
    return (145, 163, 178)


def _camera_basis(
    direction: tuple[float, float, float], up_hint: tuple[float, float, float]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    fwd = np.asarray(direction, dtype=np.float64)
    fwd = fwd / np.linalg.norm(fwd)
    up = np.asarray(up_hint, dtype=np.float64)
    right = np.cross(up, fwd)
    if np.linalg.norm(right) < 1e-6:
        right = np.cross(np.array([0.0, 1.0, 0.0]), fwd)
    right = right / np.linalg.norm(right)
    up = np.cross(fwd, right)
    up = up / np.linalg.norm(up)
    return right, up, fwd


def _nice_scale(mm_length: float) -> float:
    if mm_length <= 0 or not math.isfinite(mm_length):
        return 10.0
    exp = math.floor(math.log10(mm_length))
    base = 10.0**exp
    for mult in (1.0, 2.0, 5.0, 10.0):
        if mult * base >= mm_length * 0.65:
            return mult * base
    return 10.0 * base


def _load_mesh(path: Path) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    doc = json.loads(path.read_bytes())
    raw_v = doc.get("vertices") or []
    raw_t = doc.get("triangles") or []
    verts = np.asarray(raw_v, dtype=np.float64).reshape(-1, 3) if raw_v else np.empty((0, 3))
    tris = np.asarray(raw_t, dtype=np.int32).reshape(-1, 3) if raw_t else np.empty((0, 3), dtype=np.int32)
    edges = []
    for edge in doc.get("edges") or []:
        pts = edge.get("path")
        if pts and len(pts) >= 2:
            edges.append(np.asarray(pts, dtype=np.float64))
    return verts, tris, edges


def _draw_triad(
    draw: ImageDraw.ImageDraw,
    basis: tuple[np.ndarray, np.ndarray, np.ndarray],
    cx: int,
    cy: int,
    length: int = 24,
) -> None:
    right, up, _ = basis
    axes = [
        ("X", np.array([1.0, 0.0, 0.0]), (214, 58, 58)),
        ("Y", np.array([0.0, 1.0, 0.0]), (46, 158, 79)),
        ("Z", np.array([0.0, 0.0, 1.0]), (45, 118, 214)),
    ]
    for label, vec, color in axes:
        dx = float(np.dot(vec, right)) * length
        dy = -float(np.dot(vec, up)) * length
        ex, ey = cx + dx, cy + dy
        draw.line([(cx, cy), (ex, ey)], fill=color, width=2)
        draw.text((ex + (2 if dx >= 0 else -8), ey + (-6 if dy <= 0 else 1)), label, fill=color)


def _render_panel(
    meshes: list[tuple[np.ndarray, np.ndarray, tuple[int, int, int]]],
    overlap_meshes: list[tuple[np.ndarray, np.ndarray, list[np.ndarray]]],
    view_key: str,
    width: int,
    height: int,
    bounds_min: np.ndarray,
    bounds_max: np.ndarray,
    *,
    ghost_meshes: list[tuple[np.ndarray, np.ndarray, tuple[int, int, int]]] | None = None,
) -> Image.Image:
    title, direction, up_hint = VIEWS[view_key]
    right, up, fwd = _camera_basis(direction, up_hint)
    img = Image.new("RGB", (width, height), (246, 248, 250))
    draw = ImageDraw.Draw(img)

    center = 0.5 * (bounds_min + bounds_max)
    corners = np.array(
        [
            [bounds_min[0], bounds_min[1], bounds_min[2]],
            [bounds_max[0], bounds_min[1], bounds_min[2]],
            [bounds_min[0], bounds_max[1], bounds_min[2]],
            [bounds_max[0], bounds_max[1], bounds_min[2]],
            [bounds_min[0], bounds_min[1], bounds_max[2]],
            [bounds_max[0], bounds_min[1], bounds_max[2]],
            [bounds_min[0], bounds_max[1], bounds_max[2]],
            [bounds_max[0], bounds_max[1], bounds_max[2]],
        ],
        dtype=np.float64,
    )
    rel_corners = corners - center
    proj_x = rel_corners @ right
    proj_y = rel_corners @ up
    span_x = max(float(proj_x.max() - proj_x.min()), 1e-3)
    span_y = max(float(proj_y.max() - proj_y.min()), 1e-3)
    margin = 44.0
    scale = min((width - 2 * margin) / span_x, (height - 2 * margin) / span_y)
    mid_x = 0.5 * (float(proj_x.max()) + float(proj_x.min()))
    mid_y = 0.5 * (float(proj_y.max()) + float(proj_y.min()))
    ox = width * 0.5 - mid_x * scale
    oy = height * 0.5 + mid_y * scale

    # Light directions in view space: key (upper-left-front) and fill (lower-right-front)
    light_key = np.array([-0.42, 0.58, 0.70], dtype=np.float64)
    light_key /= np.linalg.norm(light_key)
    light_fill = np.array([0.55, -0.30, 0.78], dtype=np.float64)
    light_fill /= np.linalg.norm(light_fill)

    mat = np.stack([right, up, fwd], axis=1)  # (3, 3)

    def _draw_mesh_pass(pass_meshes: list[tuple[np.ndarray, np.ndarray, tuple[int, int, int]]]) -> None:
        all_polys = []
        all_depths = []
        all_colors = []
        all_areas = []
        for verts, tris, rgb in pass_meshes:
            if len(verts) == 0 or len(tris) == 0:
                continue
            cam = (verts - center) @ mat  # (V, 3): x, y, depth(along fwd)
            tri_cam = cam[tris]  # (T, 3, 3)
            e1 = tri_cam[:, 1, :] - tri_cam[:, 0, :]
            e2 = tri_cam[:, 2, :] - tri_cam[:, 0, :]
            normals = np.cross(e1, e2)
            norms = np.linalg.norm(normals, axis=1)
            valid = norms > 1e-10
            if not np.any(valid):
                continue
            tri_cam = tri_cam[valid]
            normals = normals[valid] / norms[valid, None]

            # Back-face culling (keep triangles facing camera, fwd > 0)
            facing = normals[:, 2] >= -0.05
            if not np.any(facing):
                continue
            tri_cam = tri_cam[facing]
            normals = normals[facing]

            sx = tri_cam[:, :, 0] * scale + ox
            sy = -tri_cam[:, :, 1] * scale + oy
            dx = sx.max(axis=1) - sx.min(axis=1)
            dy = sy.max(axis=1) - sy.min(axis=1)
            visible = (dx >= 0.45) | (dy >= 0.45)
            if not np.any(visible):
                continue
            sx = sx[visible]
            sy = sy[visible]
            tri_cam = tri_cam[visible]
            normals = normals[visible]
            area = dx[visible] * dy[visible]

            ndot1 = np.clip(normals @ light_key, 0.0, 1.0)
            ndot2 = np.clip(normals @ light_fill, 0.0, 1.0)
            shade = np.clip(0.32 + 0.56 * ndot1 + 0.16 * ndot2, 0.18, 1.05)

            base = np.asarray(rgb, dtype=np.float64)
            shaded = np.clip(base[None, :] * shade[:, None], 0, 255).astype(np.uint8)
            depths = tri_cam[:, :, 2].mean(axis=1)

            polys = np.stack([sx, sy], axis=2)  # (K, 3, 2)
            all_polys.append(polys)
            all_depths.append(depths)
            all_colors.append(shaded)
            all_areas.append(area)

        if all_polys:
            polys = np.concatenate(all_polys, axis=0)
            depths = np.concatenate(all_depths, axis=0)
            colors = np.concatenate(all_colors, axis=0)
            areas = np.concatenate(all_areas, axis=0)

            if len(polys) > MAX_TRIANGLES_PER_PANEL:
                keep = np.argpartition(areas, -MAX_TRIANGLES_PER_PANEL)[-MAX_TRIANGLES_PER_PANEL:]
                polys = polys[keep]
                depths = depths[keep]
                colors = colors[keep]

            order = np.argsort(depths, kind="mergesort")
            polys = polys[order]
            colors = colors[order]
            pts_list = polys.reshape(-1, 6).tolist()
            col_list = colors.tolist()
            for p, c in zip(pts_list, col_list, strict=True):
                draw.polygon([(p[0], p[1]), (p[2], p[3]), (p[4], p[5])], fill=(c[0], c[1], c[2]))

    # Render ghosted context pass first so focused parts always render visibly on top (x-ray clarity)
    if ghost_meshes:
        _draw_mesh_pass(ghost_meshes)
    _draw_mesh_pass(meshes)

    # Overlay overlap meshes on top with bold red fill + dark red outline so interference is unmistakable.
    for verts, tris, edges in overlap_meshes:
        if len(verts) and len(tris):
            cam = (verts - center) @ mat
            tri_cam = cam[tris]
            sx = tri_cam[:, :, 0] * scale + ox
            sy = -tri_cam[:, :, 1] * scale + oy
            depths = tri_cam[:, :, 2].mean(axis=1)
            order = np.argsort(depths)
            for idx in order:
                draw.polygon(
                    [(sx[idx, 0], sy[idx, 0]), (sx[idx, 1], sy[idx, 1]), (sx[idx, 2], sy[idx, 2])],
                    fill=(229, 57, 53),
                )
        for path in edges:
            cam = (path - center) @ mat
            pts = [(float(p[0] * scale + ox), float(-p[1] * scale + oy)) for p in cam]
            if len(pts) >= 2:
                draw.line(pts, fill=(140, 20, 20), width=2)

    # Border, title badge, triad, and scale bar
    draw.rectangle([0, 0, width - 1, height - 1], outline=(210, 217, 224), width=1)
    draw.rectangle([8, 8, 8 + len(title) * 7 + 16, 28], fill=(255, 255, 255), outline=(210, 217, 224))
    draw.text((16, 13), title, fill=(32, 44, 58))
    _draw_triad(draw, (right, up, fwd), 34, height - 34)

    bar_mm = _nice_scale(90.0 / max(scale, 1e-6))
    bar_px = max(12.0, min(140.0, bar_mm * scale))
    bx2 = width - 18
    bx1 = bx2 - bar_px
    by = height - 18
    draw.line([(bx1, by), (bx2, by)], fill=(55, 68, 82), width=2)
    draw.line([(bx1, by - 4), (bx1, by + 2)], fill=(55, 68, 82), width=2)
    draw.line([(bx2, by - 4), (bx2, by + 2)], fill=(55, 68, 82), width=2)
    label = f"{bar_mm:g} mm"
    draw.text((bx1, by - 16), label, fill=(55, 68, 82))
    return img


def _ghost_rgb(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Blend non-focus parts strongly toward neutral light background for visual clarity."""
    bg = (232, 236, 241)
    alpha = 0.24
    return (
        int(round(rgb[0] * alpha + bg[0] * (1.0 - alpha))),
        int(round(rgb[1] * alpha + bg[1] * (1.0 - alpha))),
        int(round(rgb[2] * alpha + bg[2] * (1.0 - alpha))),
    )


def _resolve_focus_keys(focus: str | list[str] | None, report: dict) -> list[str]:
    if not focus:
        return []
    raw_tokens = [t.strip() for t in focus.split(",") if t.strip()] if isinstance(focus, str) else [str(t).strip() for t in focus if str(t).strip()]
    resolved: list[str] = []
    valid = {p["key"] for p in report.get("parts") or []}
    joints = (report.get("assembly") or {}).get("joints") or []
    mate_specs = report.get("mate_specs") or []
    for tok in raw_tokens:
        if tok.lower().startswith("mate:") or tok.lower().startswith("joint:"):
            idx = int(tok.split(":", 1)[1])
            src = mate_specs if (tok.lower().startswith("mate:") and mate_specs) else joints
            if not 0 <= idx < len(src):
                raise ValueError(f"找不到聚焦索引: {tok}")
            link = src[idx]
            for end in (link.get("a"), link.get("b")):
                if end in valid and end not in resolved:
                    resolved.append(end)
        else:
            if tok not in valid:
                raise ValueError(f"找不到聚焦零件 {tok}；可用零件: {', '.join(sorted(valid))}")
            if tok not in resolved:
                resolved.append(tok)
    return resolved


def render_views(
    geometry_dir: Path,
    report: dict,
    out_path: Path,
    *,
    views: list[str] | tuple[str, ...] = DEFAULT_VIEWS,
    part_keys: list[str] | None = None,
    overlap_files: list[Path] | None = None,
    focus: str | list[str] | None = None,
    ghost_others: bool = False,
) -> dict:
    """Render 1 to 4 views of the indexed geometry to a PNG file (optionally zoomed & ghosted)."""
    selected_views = list(views or DEFAULT_VIEWS)
    if not selected_views or len(selected_views) > 4:
        raise ValueError("views 需包含 1 到 4 个视角")
    invalid_views = [v for v in selected_views if v not in VIEWS]
    if invalid_views:
        raise ValueError(f"不支持的视角: {', '.join(invalid_views)}；可选: {', '.join(VIEWS)}")

    all_parts = report.get("parts") or []
    focus_keys = _resolve_focus_keys(focus, report)
    focus_set = set(focus_keys)
    if part_keys is not None:
        wanted = set(part_keys) | focus_set
        parts = [p for p in all_parts if p["key"] in wanted]
    elif focus_set and not ghost_others:
        parts = [p for p in all_parts if p["key"] in focus_set]
    else:
        parts = list(all_parts)
    if not parts:
        raise ValueError("没有可渲染的零件")

    meshes = []
    ghost_meshes = []
    lo_all, hi_all = [], []
    lo_focus, hi_focus = [], []
    rendered_parts = []
    for part in parts:
        mesh_file = geometry_dir / f"p-{part['key']}.json"
        if not mesh_file.is_file():
            continue
        verts, tris, _ = _load_mesh(mesh_file)
        if len(verts) == 0:
            continue
        rgb = _hex_rgb(part.get("color"))
        if focus_set and ghost_others and part["key"] not in focus_set:
            ghost_meshes.append((verts, tris, _ghost_rgb(rgb)))
        else:
            meshes.append((verts, tris, rgb))
        vmin = verts.min(axis=0)
        vmax = verts.max(axis=0)
        lo_all.append(vmin)
        hi_all.append(vmax)
        if part["key"] in focus_set:
            lo_focus.append(vmin)
            hi_focus.append(vmax)
        rendered_parts.append(part["key"])

    if not meshes and not ghost_meshes:
        raise ValueError("未找到可用的零件网格文件")

    overlaps = []
    for path in overlap_files or []:
        if path.is_file():
            verts, tris, edges = _load_mesh(path)
            if len(verts):
                overlaps.append((verts, tris, edges))

    if lo_focus:
        bounds_min = np.min(np.stack(lo_focus, axis=0), axis=0)
        bounds_max = np.max(np.stack(hi_focus, axis=0), axis=0)
        pad = np.maximum((bounds_max - bounds_min) * 0.18, 2.0)
        bounds_min = bounds_min - pad
        bounds_max = bounds_max + pad
    else:
        bounds_min = np.min(np.stack(lo_all, axis=0), axis=0)
        bounds_max = np.max(np.stack(hi_all, axis=0), axis=0)

    count = len(selected_views)
    if count == 1:
        cols, rows, pw, ph = 1, 1, 900, 680
    elif count == 2:
        cols, rows, pw, ph = 2, 1, 600, 520
    else:
        cols, rows, pw, ph = 2, 2, 600, 440

    legend_h = 34 if len(rendered_parts) <= 10 else 0
    canvas = Image.new("RGB", (cols * pw, rows * ph + legend_h), (255, 255, 255))
    for i, view_key in enumerate(selected_views):
        panel = _render_panel(
            meshes,
            overlaps,
            view_key,
            pw,
            ph,
            bounds_min,
            bounds_max,
            ghost_meshes=ghost_meshes,
        )
        canvas.paste(panel, ((i % cols) * pw, (i // cols) * ph))

    if legend_h:
        draw = ImageDraw.Draw(canvas)
        y = rows * ph + 10
        x = 14
        part_by_key = {p["key"]: p for p in parts}
        for key in rendered_parts:
            part = part_by_key[key]
            rgb = _hex_rgb(part.get("color"))
            draw.rectangle([x, y, x + 12, y + 12], fill=rgb, outline=(120, 130, 140))
            text = key
            draw.text((x + 17, y), text, fill=(40, 50, 62))
            x += 28 + len(text) * 6 + 10
            if x > cols * pw - 90:
                break
        if overlaps:
            draw.rectangle([x, y, x + 12, y + 12], fill=(229, 57, 53), outline=(140, 20, 20))
            draw.text((x + 17, y), "OVERLAP", fill=(180, 30, 30))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    canvas.save(tmp, format="PNG", optimize=True)
    tmp.replace(out_path)
    return {
        "path": out_path.name,
        "views": selected_views,
        "parts": rendered_parts,
        "focus": focus_keys if focus_keys else None,
        "ghost_others": bool(ghost_others and focus_keys),
        "overlaps_highlighted": len(overlaps),
        "width": canvas.width,
        "height": canvas.height,
        "bounds_mm": [bounds_min.round(4).tolist(), bounds_max.round(4).tolist()],
    }

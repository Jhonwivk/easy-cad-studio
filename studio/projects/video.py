"""Evolution video export: render CAD geometry steps or WebGL frames into MP4/WebM via Pillow + ffmpeg."""

from __future__ import annotations

import base64
import binascii
import io
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from studio.geometry.render import render_views

_FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
)

_FFMPEG_CANDIDATES = (
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/usr/bin/ffmpeg",
)


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in _FFMPEG_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("未找到 ffmpeg，无法导出演化视频")


def _load_font(size: int = 18) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _studio_background(width: int, height: int) -> Image.Image:
    top = np.array([15, 23, 42], dtype=np.float32)
    bottom = np.array([30, 41, 59], dtype=np.float32)
    t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    row = (top * (1.0 - t) + bottom * t).astype(np.uint8)
    arr = np.broadcast_to(row, (height, width, 3)).copy()
    return Image.fromarray(arr, mode="RGB")


def _decode_frame(raw: str) -> Image.Image:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("视频帧数据为空")
    payload = raw.strip()
    if payload.startswith("data:"):
        _, sep, rest = payload.partition(",")
        if not sep:
            raise ValueError("无效的 Data URL 图像帧")
        payload = rest
    try:
        raw_bytes = base64.b64decode(payload, validate=False)
        img = Image.open(io.BytesIO(raw_bytes))
        img.load()
    except (binascii.Error, OSError, ValueError) as exc:
        raise ValueError("无法解码视频帧图像") from exc

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (15, 23, 42, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return img.convert("RGB")


def _letterbox(img: Image.Image, target_w: int, target_h: int, bg: Image.Image) -> Image.Image:
    if img.width == target_w and img.height == target_h and img.mode == "RGB":
        return img.copy()
    canvas = bg.copy()
    if img.width <= 0 or img.height <= 0:
        return canvas
    scale = min(target_w / img.width, target_h / img.height)
    nw = max(1, round(img.width * scale))
    nh = max(1, round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (target_w - nw) // 2
    oy = (target_h - nh) // 2
    canvas.paste(resized, (ox, oy))
    return canvas


def _draw_caption_badge(
    img: Image.Image,
    index: int,
    total: int,
    title: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Image.Image:
    clean_title = (title or "").strip()
    label = f"Step {index + 1}/{total}: {clean_title}" if clean_title else f"Step {index + 1}/{total}"

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    bbox = draw.textbbox((0, 0), label, font=font)
    text_w = max(1, bbox[2] - bbox[0])
    text_h = max(1, bbox[3] - bbox[1])

    pad_x = 14
    pad_y = 8
    dot_gap = 16
    x0, y0 = 18, 16
    max_w = max(120, img.width - x0 * 2)
    box_w = min(max_w, text_w + pad_x * 2 + dot_gap)
    box_h = text_h + pad_y * 2 + 2

    draw.rounded_rectangle(
        [x0, y0, x0 + box_w, y0 + box_h],
        radius=9,
        fill=(15, 23, 42, 212),
        outline=(148, 163, 184, 96),
        width=1,
    )
    dot_cx = x0 + pad_x + 4
    dot_cy = y0 + box_h // 2
    draw.ellipse([dot_cx - 4, dot_cy - 4, dot_cx + 4, dot_cy + 4], fill=(56, 189, 248, 255))

    text_x = x0 + pad_x + dot_gap - bbox[0]
    text_y = y0 + (box_h - text_h) // 2 - bbox[1]
    draw.text((text_x, text_y), label, font=font, fill=(241, 245, 249, 255))

    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _apply_appearance_overlay(rev_dir: Path, report: dict) -> dict:
    app_path = rev_dir / "appearance.json"
    if not app_path.is_file():
        return report
    try:
        overrides = json.loads(app_path.read_bytes())
    except (OSError, ValueError):
        return report
    if not isinstance(overrides, dict) or not overrides:
        return report
    parts = report.get("parts")
    if not isinstance(parts, list):
        return report
    patched_parts = []
    for part in parts:
        if isinstance(part, dict) and part.get("key") in overrides:
            ov = overrides[part["key"]]
            if isinstance(ov, dict):
                updated = dict(part)
                if ov.get("material"):
                    updated["material"] = ov["material"]
                if ov.get("color"):
                    updated["color"] = ov["color"]
                patched_parts.append(updated)
                continue
        patched_parts.append(part)
    out = dict(report)
    out["parts"] = patched_parts
    return out


def _render_step_geometry(
    root: Path,
    step: dict,
    tmp_dir: Path,
    idx: int,
) -> Image.Image | None:
    rev = str(step.get("revision") or "").strip()
    if not rev:
        return None
    rev_dir = root / rev
    geom_dir = rev_dir / "geometry"
    if not geom_dir.is_dir():
        return None

    report: dict | None = None
    report_path = geom_dir / "report.json"
    if report_path.is_file():
        try:
            loaded = json.loads(report_path.read_bytes())
            if isinstance(loaded, dict):
                report = _apply_appearance_overlay(rev_dir, loaded)
        except (OSError, ValueError):
            report = None

    if not report or not isinstance(report.get("parts"), list) or not report["parts"]:
        mesh_files = sorted(geom_dir.glob("p-*.json"))
        if not mesh_files:
            return None
        report = {
            "parts": [{"key": path.stem[2:], "color": "#91a3b2"} for path in mesh_files],
            "complete": True,
        }

    out_png = tmp_dir / f"step_{idx:03d}.png"
    try:
        render_views(geom_dir, report, out_png, views=("iso",))
        with Image.open(out_png) as rendered:
            return rendered.convert("RGB")
    except (ValueError, OSError):
        return None


def export_evolution_video(
    root: Path,
    steps: list[dict],
    out_path: Path,
    *,
    fmt: str = "mp4",
    fps: int = 24,
    hold_sec: float = 1.0,
    width: int = 1280,
    height: int = 720,
    frames: list[str] | None = None,
    step_titles: list[str] | None = None,
) -> Path:
    """Render evolution keyframes (client WebGL frames or server geometry) into an MP4/WebM video."""
    if fmt not in ("mp4", "webm"):
        raise ValueError(f"不支持的视频格式: {fmt}")
    if fps < 1:
        raise ValueError("fps 必须大于等于 1")
    if hold_sec <= 0:
        raise ValueError("hold_sec 必须大于 0")

    w = max(2, int(width) - (int(width) % 2))
    h = max(2, int(height) - (int(height) % 2))
    ffmpeg = _find_ffmpeg()
    bg = _studio_background(w, h)
    font = _load_font(size=max(14, min(22, round(h / 40))))

    raw_keyframes: list[tuple[Image.Image, str]] = []
    with TemporaryDirectory(prefix="easycad-frames-") as tmp_str:
        tmp_dir = Path(tmp_str)
        if frames is not None:
            if not frames:
                raise ValueError("没有可导出的演化帧")
            for idx, raw_frame in enumerate(frames):
                decoded = _decode_frame(raw_frame)
                boxed = _letterbox(decoded, w, h, bg)
                title = ""
                if step_titles and idx < len(step_titles) and step_titles[idx]:
                    title = str(step_titles[idx])
                elif idx < len(steps) and isinstance(steps[idx], dict):
                    title = str(steps[idx].get("title") or "")
                raw_keyframes.append((boxed, title))
        else:
            for idx, step in enumerate(steps):
                if not isinstance(step, dict):
                    continue
                rendered = _render_step_geometry(root, step, tmp_dir, idx)
                if rendered is None:
                    continue
                boxed = _letterbox(rendered, w, h, bg)
                title = ""
                if step_titles and idx < len(step_titles) and step_titles[idx]:
                    title = str(step_titles[idx])
                else:
                    title = str(step.get("title") or "")
                raw_keyframes.append((boxed, title))

        if not raw_keyframes:
            raise ValueError("当前工程没有可渲染的演化几何帧")

        total = len(raw_keyframes)
        keyframes = [
            _draw_caption_badge(img, idx, total, title, font)
            for idx, (img, title) in enumerate(raw_keyframes)
        ]

        hold_frames = max(1, round(fps * hold_sec))
        if total == 1 and hold_frames < 2:
            hold_frames = 2
        transition_frames = 6

        frame_dir = tmp_dir / "seq"
        frame_dir.mkdir(parents=True, exist_ok=True)
        frame_no = 0
        for idx, kf in enumerate(keyframes):
            buf = io.BytesIO()
            kf.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            for _ in range(hold_frames):
                frame_no += 1
                (frame_dir / f"frame_{frame_no:05d}.png").write_bytes(png_bytes)

            if idx + 1 < total:
                nxt = keyframes[idx + 1]
                for step_i in range(1, transition_frames + 1):
                    alpha = step_i / (transition_frames + 1)
                    blended = Image.blend(kf, nxt, alpha)
                    frame_no += 1
                    blended.save(frame_dir / f"frame_{frame_no:05d}.png", format="PNG")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        pattern = str(frame_dir / "frame_%05d.png")
        if fmt == "mp4":
            codec_args = [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
            ]
        else:
            codec_args = [
                "-c:v",
                "libvpx-vp9",
                "-pix_fmt",
                "yuv420p",
                "-b:v",
                "0",
                "-crf",
                "30",
            ]
        cmd = [
            ffmpeg,
            "-y",
            "-framerate",
            str(fps),
            "-i",
            pattern,
            *codec_args,
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-600:]
            raise RuntimeError(f"ffmpeg 编码失败: {detail or proc.returncode}")

    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise RuntimeError("视频输出文件生成失败")
    return out_path

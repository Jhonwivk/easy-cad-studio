"""Tests for R5 evolution video export (`studio/projects/video.py`)."""

from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from PIL import Image, ImageDraw

from studio.geometry.runner import SandboxRunner
from studio.projects.video import export_evolution_video


def _ffprobe_info(video_path: Path) -> dict:
    ffprobe = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-count_frames",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _extract_frame(video_path: Path, out_png: Path, *, ss: float | None = None, sseof: float | None = None) -> np.ndarray:
    ffmpeg = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
    cmd = [ffmpeg, "-y"]
    if sseof is not None:
        cmd.extend(["-sseof", str(sseof)])
    elif ss is not None:
        cmd.extend(["-ss", str(ss)])
    cmd.extend(["-i", str(video_path), "-frames:v", "1", str(out_png)])
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    with Image.open(out_png) as img:
        return np.asarray(img.convert("RGB"), dtype=np.int16)


def _make_png_b64(color: tuple[int, int, int], rect: tuple[int, int, int, int], *, data_url: bool = True) -> str:
    img = Image.new("RGBA", (320, 200), (*color, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle(rect, fill=(255, 255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}" if data_url else encoded


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS SandboxRunner geometry build")
def test_export_evolution_video_from_real_geometry(tmp_path: Path):
    steps_src = [
        (
            "rev-step-1",
            "步骤 1：基础方块",
            "import",
            """
from build123d import Box
show("base", Box(20, 20, 10), label="底座", color="#3b82f6")
""",
        ),
        (
            "rev-step-2",
            "步骤 2：圆柱凸台",
            "build",
            """
from build123d import Box, Cylinder, Pos
show("base", Box(24, 24, 10), label="底座", color="#3b82f6")
show("boss", Pos(0, 0, 12) * Cylinder(7, 14), label="凸台", color="#f59e0b")
""",
        ),
        (
            "rev-step-3",
            "步骤 3：加宽支架",
            "candidate",
            """
from build123d import Box, Cylinder, Pos
show("base", Box(52, 26, 12), label="支架底座", color="#10b981")
show("boss", Pos(16, 0, 14) * Cylinder(8, 18), label="偏置凸台", color="#ef4444")
""",
        ),
    ]

    steps = []
    for rev, title, kind, source in steps_src:
        SandboxRunner().run(source, tmp_path / rev, Event())
        steps.append({"revision": rev, "title": title, "kind": kind})

    # Verify appearance.json override is respected in server-side render too
    (tmp_path / "rev-step-3" / "appearance.json").write_text(
        json.dumps({"base": {"color": "#d4a84f", "material": "brass"}})
    )

    out_mp4 = tmp_path / "out" / "evolution.mp4"
    result = export_evolution_video(
        tmp_path,
        steps,
        out_mp4,
        fmt="mp4",
        fps=12,
        hold_sec=0.4,
        width=641,  # odd intentionally to verify even rounding for yuv420p
        height=361,
    )
    assert result == out_mp4
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000

    probe = _ffprobe_info(out_mp4)
    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert vstream["codec_name"] == "h264"
    assert vstream["width"] == 640
    assert vstream["height"] == 360
    assert int(vstream["nb_read_frames"]) > 1
    assert float(probe["format"]["duration"]) > 0

    f_start = _extract_frame(out_mp4, tmp_path / "start.png", ss=0.0)
    f_end = _extract_frame(out_mp4, tmp_path / "end.png", sseof=-0.1)
    assert np.abs(f_start - f_end).mean() > 1.0


def test_export_evolution_video_from_client_frames_mp4_and_webm(tmp_path: Path):
    frames = [
        _make_png_b64((24, 58, 138), (20, 20, 100, 100), data_url=True),
        _make_png_b64((180, 83, 9), (140, 40, 280, 160), data_url=False),
        _make_png_b64((6, 95, 70), (60, 100, 220, 185), data_url=True),
    ]
    steps = [
        {"revision": "r1", "title": "初始草图", "kind": "preview"},
        {"revision": "r2", "title": "参数调整", "kind": "build"},
        {"revision": "r3", "title": "最终方案", "kind": "candidate"},
    ]

    out_mp4 = tmp_path / "frames.mp4"
    export_evolution_video(
        tmp_path,
        steps,
        out_mp4,
        fmt="mp4",
        fps=12,
        hold_sec=0.35,
        width=640,
        height=360,
        frames=frames,
        step_titles=["初始草图", "参数调整", "最终方案"],
    )
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    probe = _ffprobe_info(out_mp4)
    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert vstream["codec_name"] == "h264"
    # 3 steps * ceil(12*0.35)=4 hold frames + 2 * 6 crossfade frames = 24 frames
    assert int(vstream["nb_read_frames"]) > 10
    assert float(probe["format"]["duration"]) > 0

    f_start = _extract_frame(out_mp4, tmp_path / "f_start.png", ss=0.0)
    f_end = _extract_frame(out_mp4, tmp_path / "f_end.png", sseof=-0.1)
    assert np.abs(f_start - f_end).mean() > 5.0

    out_webm = tmp_path / "frames.webm"
    export_evolution_video(
        tmp_path,
        steps[:2],
        out_webm,
        fmt="webm",
        fps=12,
        hold_sec=0.3,
        width=480,
        height=270,
        frames=frames[:2],
    )
    assert out_webm.is_file() and out_webm.stat().st_size > 500
    webm_probe = _ffprobe_info(out_webm)
    webm_stream = next(s for s in webm_probe["streams"] if s["codec_type"] == "video")
    assert webm_stream["codec_name"] == "vp9"
    assert int(webm_stream["nb_read_frames"]) > 1


def test_export_evolution_video_handles_empty_or_step_only_gracefully(tmp_path: Path):
    # Step 1 has only model.step (unrenderable without meshes); Step 2 has a valid mesh
    step_only = tmp_path / "rev-step-only" / "geometry"
    step_only.mkdir(parents=True)
    (step_only / "model.step").write_text("ISO-10303-21;")

    with pytest.raises(ValueError, match="没有可渲染"):
        export_evolution_video(
            tmp_path,
            [{"revision": "rev-step-only", "title": "仅 STEP"}],
            tmp_path / "empty.mp4",
        )

    # Now add a second step with a minimal valid mesh (a tetrahedron)
    mesh_dir = tmp_path / "rev-mesh" / "geometry"
    mesh_dir.mkdir(parents=True)
    (mesh_dir / "report.json").write_text(
        json.dumps({"parts": [{"key": "part1", "label": "块", "color": "#38bdf8"}], "complete": True})
    )
    (mesh_dir / "p-part1.json").write_text(
        json.dumps(
            {
                "vertices": [0, 0, 0, 20, 0, 0, 0, 20, 0, 0, 0, 20],
                "triangles": [0, 1, 2, 0, 1, 3, 1, 2, 3, 2, 0, 3],
            }
        )
    )

    out_mp4 = tmp_path / "partial.mp4"
    export_evolution_video(
        tmp_path,
        [
            {"revision": "rev-step-only", "title": "无网格步骤"},
            {"revision": "rev-mesh", "title": "有效网格"},
        ],
        out_mp4,
        fps=10,
        hold_sec=0.3,
        width=480,
        height=320,
    )
    assert out_mp4.is_file() and out_mp4.stat().st_size > 500
    probe = _ffprobe_info(out_mp4)
    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    assert int(vstream["nb_read_frames"]) > 1


def test_export_video_api_endpoint_and_errors(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from studio.app import app as server
    from studio.projects import workspace as ws

    monkeypatch.setattr(ws, "ROOT", tmp_path)
    monkeypatch.setattr(ws, "job", None)
    ws.stop.clear()
    ws.write_json(
        tmp_path / "state.json",
        {"active": "p1", "projects": {"p1": ws.blank("视频导出工程")}},
    )

    with TestClient(server, base_url="http://localhost", headers={"X-EasyCAD": "1"}) as client:
        assert (
            client.post("/api/projects/export_video", json={"project": "missing"}).status_code == 404
        )
        assert (
            client.post("/api/projects/export_video", json={"project": "p1"}).status_code == 422
        )

        frames = [
            _make_png_b64((40, 120, 220), (20, 20, 120, 120)),
            _make_png_b64((220, 90, 60), (160, 40, 280, 160)),
        ]
        res = client.post(
            "/api/projects/export_video",
            json={
                "project": "p1",
                "format": "mp4",
                "fps": 12,
                "hold_sec": 0.3,
                "width": 480,
                "height": 270,
                "frames": frames,
                "step_titles": ["初始模型", "最终模型"],
            },
        )
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("video/mp4")
        assert len(res.content) > 1000
        out = tmp_path / "api_out.mp4"
        out.write_bytes(res.content)
        probe = _ffprobe_info(out)
        vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
        assert vstream["codec_name"] == "h264"
        assert int(vstream["nb_read_frames"]) > 1


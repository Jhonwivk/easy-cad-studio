"""Compact binary rigid-cluster pose cache (Quaternion + Translation Float32, 28 bytes/cluster/frame).

Avoids 100+ MB JSON payloads on multi-DOF / 150+ part mechanisms while supporting chunked HTTP streaming
and zero-interpolation real solved frame playback.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np

_CASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def matrix_to_quat_trans(mat4: np.ndarray) -> np.ndarray:
    """Pack a 4x4 rigid SE(3) matrix into [qx, qy, qz, qw, tx, ty, tz] float64."""
    R = mat4[:3, :3]
    t = mat4[:3, 3]
    tr = float(R[0, 0] + R[1, 1] + R[2, 2])
    if tr > 0.0:
        s = 0.5 / float(np.sqrt(tr + 1.0))
        qw = 0.25 / s
        qx = (R[2, 1] - R[1, 2]) * s
        qy = (R[0, 2] - R[2, 0]) * s
        qz = (R[1, 0] - R[0, 1]) * s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = 2.0 * float(np.sqrt(max(1e-16, 1.0 + R[0, 0] - R[1, 1] - R[2, 2])))
        qw = (R[2, 1] - R[1, 2]) / s
        qx = 0.25 * s
        qy = (R[0, 1] + R[1, 0]) / s
        qz = (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = 2.0 * float(np.sqrt(max(1e-16, 1.0 + R[1, 1] - R[0, 0] - R[2, 2])))
        qw = (R[0, 2] - R[2, 0]) / s
        qx = (R[0, 1] + R[1, 0]) / s
        qy = 0.25 * s
        qz = (R[1, 2] + R[2, 1]) / s
    else:
        s = 2.0 * float(np.sqrt(max(1e-16, 1.0 + R[2, 2] - R[0, 0] - R[1, 1])))
        qw = (R[1, 0] - R[0, 1]) / s
        qx = (R[0, 2] + R[2, 0]) / s
        qy = (R[1, 2] + R[2, 1]) / s
        qz = 0.25 * s
    q = np.array([qx, qy, qz, qw], dtype=np.float64)
    qn = float(np.linalg.norm(q))
    if qn > 1e-12:
        q /= qn
    else:
        q = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    return np.array([q[0], q[1], q[2], q[3], float(t[0]), float(t[1]), float(t[2])], dtype=np.float64)


def quat_trans_to_matrix(qt: np.ndarray) -> np.ndarray:
    """Unpack [qx, qy, qz, qw, tx, ty, tz] into a 4x4 SE(3) matrix."""
    qx, qy, qz, qw, tx, ty, tz = (float(v) for v in qt)
    qn = float(np.sqrt(qx * qx + qy * qy + qz * qz + qw * qw))
    if qn > 1e-12:
        qx, qy, qz, qw = qx / qn, qy / qn, qz / qn, qw / qn
    else:
        qx, qy, qz, qw = 0.0, 0.0, 0.0, 1.0
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    mat = np.eye(4, dtype=np.float64)
    mat[0, 0] = 1.0 - 2.0 * (yy + zz)
    mat[0, 1] = 2.0 * (xy - wz)
    mat[0, 2] = 2.0 * (xz + wy)
    mat[1, 0] = 2.0 * (xy + wz)
    mat[1, 1] = 1.0 - 2.0 * (xx + zz)
    mat[1, 2] = 2.0 * (yz - wx)
    mat[2, 0] = 2.0 * (xz - wy)
    mat[2, 1] = 2.0 * (yz + wx)
    mat[2, 2] = 1.0 - 2.0 * (xx + yy)
    mat[0, 3] = tx
    mat[1, 3] = ty
    mat[2, 3] = tz
    return mat


def write_case_frame_cache(
    run_dir: Path,
    case_id: str,
    cluster_leaders: list[str],
    cluster_members: dict[str, list[str]],
    ground_members: list[str],
    frames: list[dict[str, Any]],
) -> dict[str, Any]:
    """Write binary `frames_<case_id>.f32` + `frames_<case_id>.meta.json` for a LoadCase."""
    if not _CASE_RE.fullmatch(case_id):
        raise ValueError(f"非法工况标识: {case_id}")
    run_dir.mkdir(parents=True, exist_ok=True)
    n_frames = len(frames)
    n_clusters = len(cluster_leaders)
    arr = np.zeros((n_frames, max(1, n_clusters), 7), dtype=np.float32)
    arr[:, :, 3] = 1.0  # identity qw = 1.0 for unsolved frames

    frame_headers: list[dict[str, Any]] = []
    eye4 = np.eye(4, dtype=np.float64)
    for f_idx, fr in enumerate(frames):
        solved = bool(fr.get("solved", True))
        poses = fr.get("poses") or {}
        if solved and n_clusters > 0:
            for c_idx, leader in enumerate(cluster_leaders):
                mat = poses.get(leader, eye4)
                arr[f_idx, c_idx] = matrix_to_quat_trans(np.asarray(mat, dtype=np.float64)).astype(np.float32)
        frame_headers.append(
            {
                "index": f_idx,
                "solved": solved,
                "drivers": fr.get("drivers") or {},
                "primary": fr.get("primary"),
                "min_distance_mm": fr.get("min_distance_mm"),
                "min_pair": fr.get("min_pair"),
                "nearest_points_mm": fr.get("nearest_points_mm"),
                "has_collision": bool(fr.get("has_collision", False)),
                "overlap_mm3": fr.get("overlap_mm3", 0.0),
                "overlaps": fr.get("overlaps") or [],
            }
        )

    bin_name = f"frames_{case_id}.f32"
    meta_name = f"frames_{case_id}.meta.json"
    if n_clusters > 0 and n_frames > 0:
        (run_dir / bin_name).write_bytes(arr[:, :n_clusters, :].tobytes())
    else:
        (run_dir / bin_name).write_bytes(b"")

    meta = {
        "case_id": case_id,
        "format": "quat_trans_f32_v1",
        "frame_count": n_frames,
        "cluster_count": n_clusters,
        "bytes_per_frame": n_clusters * 28,
        "total_bytes": n_frames * n_clusters * 28,
        "cluster_leaders": cluster_leaders,
        "cluster_members": {k: list(cluster_members.get(k, [k])) for k in cluster_leaders},
        "ground_members": list(ground_members),
        "frames": frame_headers,
    }
    (run_dir / meta_name).write_bytes(json.dumps(meta, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return {
        "case_id": case_id,
        "frame_count": n_frames,
        "cluster_count": n_clusters,
        "total_bytes": meta["total_bytes"],
        "bin_file": bin_name,
        "meta_file": meta_name,
    }


def read_case_frame_slice(
    run_dir: Path,
    case_id: str,
    *,
    offset: int = 0,
    limit: int = 200,
    expand_parts: bool = False,
) -> dict[str, Any]:
    """Read a paginated slice of real solved poses from `frames_<case_id>.f32`."""
    if not _CASE_RE.fullmatch(case_id):
        raise ValueError(f"非法工况标识: {case_id}")
    meta_path = run_dir / f"frames_{case_id}.meta.json"
    bin_path = run_dir / f"frames_{case_id}.f32"
    if not meta_path.is_file():
        raise FileNotFoundError(f"找不到工况帧缓存: {case_id}")
    meta = json.loads(meta_path.read_bytes())
    n_frames = int(meta["frame_count"])
    n_clusters = int(meta["cluster_count"])
    leaders: list[str] = meta["cluster_leaders"]
    members_map: dict[str, list[str]] = meta["cluster_members"]
    all_headers: list[dict[str, Any]] = meta["frames"]

    start = max(0, min(int(offset), n_frames))
    end = max(start, min(start + max(1, int(limit)), n_frames))
    count = end - start

    qt_slice: np.ndarray | None = None
    if count > 0 and n_clusters > 0 and bin_path.is_file():
        byte_offset = start * n_clusters * 28
        raw = np.fromfile(bin_path, dtype=np.float32, count=count * n_clusters * 7, offset=byte_offset)
        qt_slice = raw.reshape((count, n_clusters, 7))

    frames_out: list[dict[str, Any]] = []
    for local_i, f_idx in enumerate(range(start, end)):
        hdr = dict(all_headers[f_idx])
        if hdr.get("solved") and qt_slice is not None:
            cluster_poses: dict[str, list[float]] = {}
            for c_idx, leader in enumerate(leaders):
                mat = quat_trans_to_matrix(qt_slice[local_i, c_idx])
                flat = [round(float(x), 7) for x in mat.reshape(-1)]
                if expand_parts:
                    for pk in members_map.get(leader, [leader]):
                        cluster_poses[pk] = flat
                else:
                    cluster_poses[leader] = flat
            hdr["cluster_poses"] = cluster_poses
        frames_out.append(hdr)

    return {
        "case_id": case_id,
        "frame_count": n_frames,
        "offset": start,
        "limit": limit,
        "cluster_leaders": leaders,
        "cluster_members": members_map,
        "ground_members": meta.get("ground_members") or [],
        "frames": frames_out,
    }


def reconstruct_full_poses_from_cache(run_dir: Path, case_id: str) -> list[tuple[dict[str, Any], dict[str, np.ndarray]]]:
    """Reconstruct `(frame_header, {part_key: 4x4 np.ndarray})` across all frames for incremental sensor/envelope evaluation."""
    meta_path = run_dir / f"frames_{case_id}.meta.json"
    bin_path = run_dir / f"frames_{case_id}.f32"
    if not meta_path.is_file():
        return []
    meta = json.loads(meta_path.read_bytes())
    n_frames = int(meta["frame_count"])
    n_clusters = int(meta["cluster_count"])
    leaders: list[str] = meta["cluster_leaders"]
    members_map: dict[str, list[str]] = meta["cluster_members"]
    grounds: list[str] = meta.get("ground_members") or []
    headers: list[dict[str, Any]] = meta["frames"]

    qt_all = None
    if n_frames > 0 and n_clusters > 0 and bin_path.is_file():
        qt_all = np.fromfile(bin_path, dtype=np.float32).reshape((n_frames, n_clusters, 7))

    eye4 = np.eye(4, dtype=np.float64)
    out: list[tuple[dict[str, Any], dict[str, np.ndarray]]] = []
    for f_idx, hdr in enumerate(headers):
        poses: dict[str, np.ndarray] = {gk: eye4 for gk in grounds}
        if hdr.get("solved") and qt_all is not None:
            for c_idx, leader in enumerate(leaders):
                mat = quat_trans_to_matrix(qt_all[f_idx, c_idx])
                for pk in members_map.get(leader, [leader]):
                    poses[pk] = mat
        out.append((hdr, poses))
    return out

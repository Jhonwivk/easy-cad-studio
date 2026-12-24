"""Responsibility: isolate each generated CAD source from the server.
Inputs: source bytes, new output directory, cancellation signal.
Outputs: progressive geometry and a completed report or an exception.
Non-Goals: planning, deciding engineering acceptance or serving multiple users.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from threading import Event

from studio.geometry.project_graph import (
    compute_part_cache_keys,
    harvest_part_cache,
    save_modular_sources,
    stage_part_cache,
)


class SandboxRunner:
    """Mac local development only. Refuse to execute if OS isolation is unavailable."""

    def run(
        self,
        source: str,
        folder: Path,
        cancel: Event,
        publish=lambda result: None,
        *,
        snapshot: Path | None = None,
        viewer: bool = False,
        original: Path | None = None,
        structure: list | None = None,
        design: bool = False,
        inspection: tuple[dict[str, Path], dict] | None = None,
        project_files: dict[str, str] | None = None,
        cache_dir: Path | None = None,
        package_dir: Path | None = None,
        skip_step: bool = False,
        aux_files: dict[str, str] | None = None,
        timeout_s: float = 240.0,
    ):
        if sys.platform != "darwin":
            raise RuntimeError("当前版本的建模执行器需要 macOS")
        folder = folder.resolve()
        folder.mkdir(parents=True, exist_ok=False)
        worker = Path(__file__).resolve().parents[1] / "worker.py"
        if viewer and (snapshot is None or source):
            raise ValueError("视图只接收 STEP 文件")
        cache_keys: dict[str, str] = {}
        if inspection:
            files, spec = inspection
            if source or viewer or snapshot or design or original:
                raise ValueError("检查只读取当前版本的几何")
            if aux_files:
                save_modular_sources(folder, aux_files, write_manifest=False)
            for i, path in enumerate(files.values()):
                if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
                    raise ValueError("零件原始几何不可用")
                shutil.copyfile(path, folder / f"{i}.brep")
            (folder / "inspect.json").write_text(json.dumps(dict(spec, keys=list(files))))
        elif project_files:
            save_modular_sources(folder, project_files)
            cache_keys = compute_part_cache_keys(project_files)
            stage_part_cache(cache_dir, cache_keys, folder)
        elif not viewer:
            (folder / "model.py").write_text(source)
        if snapshot is not None:
            if viewer and package_dir is not None and package_dir.is_dir():
                pkg_root = package_dir.resolve()
                for child in pkg_root.rglob("*"):
                    if not child.is_file() or child.is_symlink():
                        continue
                    if child.suffix.lower() not in (".step", ".stp"):
                        continue
                    rel = child.relative_to(pkg_root)
                    if ".." in rel.parts or rel.name in ("view.step", "snapshot.step"):
                        continue
                    dest = (folder / rel).resolve()
                    if dest.is_relative_to(folder):
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(child, dest)
            shutil.copyfile(snapshot, folder / ("view.step" if viewer else "snapshot.step"))
        work = folder / "geometry"
        work.mkdir()
        if design:
            (folder / "design.json").write_text(
                json.dumps({"roots": structure or [], "skip_step": bool(skip_step)})
            )
        if original:
            shutil.copyfile(original, work / "input.step")
        roots = [
            sys.prefix,
            sys.base_prefix,
            str(worker),
            str(folder),
            "/System",
            "/usr",
            "/Library/Frameworks",
            "/private/var/db/timezone",
            "/private/etc",
            "/dev",
        ]
        read = " ".join(
            "(subpath " + json.dumps(str(Path(x).resolve()), ensure_ascii=False) + ")" for x in roots
        )
        profile = f"""(version 1)
        (deny default)
        (allow file-read-metadata sysctl-read mach-lookup)
        (allow file-read* file-map-executable {read})
        (allow file-write* (subpath {json.dumps(str(work), ensure_ascii=False)}) (literal "/dev/null"))

        (allow signal (target self))"""
        env = dict(
            HOME=str(work),
            TMPDIR=str(work),
            PATH="/usr/bin:/bin",
            OPENBLAS_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
            MPLCONFIGDIR=str(work),
            LANG="en_US.UTF-8",
        )
        with (folder / "worker.log").open("wb") as log:
            proc = subprocess.Popen(
                [sys.executable, "-IB", str(worker), profile],
                cwd=work,
                stdout=log,
                stderr=log,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
            start = time.monotonic()
            current = None
            try:
                while proc.poll() is None:
                    if cancel.wait(0.08):
                        raise RuntimeError("已停止建模")
                    if time.monotonic() - start > float(timeout_s):
                        raise RuntimeError(f"单次几何计算超过 {int(timeout_s)} 秒，上一版本已保留")
                    state = work / "state.json"
                    if state.is_file() and not state.is_symlink() and current != state.stat().st_mtime_ns:
                        current = state.stat().st_mtime_ns
                        publish(json.loads(state.read_bytes()))
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                cache_subdir = work / ".cache"
                if cache_keys and cache_dir is not None and not cancel.is_set():
                    harvest_part_cache(work, cache_keys, cache_dir)
                if cache_subdir.is_symlink():
                    cache_subdir.unlink(missing_ok=True)
                elif cache_subdir.is_dir():
                    shutil.rmtree(cache_subdir, ignore_errors=True)
                # Final state.json flush in case worker emitted partial preview right before exiting
                state = work / "state.json"
                if state.is_file() and not state.is_symlink() and current != state.stat().st_mtime_ns:
                    try:
                        publish(json.loads(state.read_bytes()))
                    except Exception:
                        pass
        if proc.returncode or not (work / "report.json").is_file():
            raise RuntimeError(
                (folder / "worker.log").read_bytes()[-1800:].decode(errors="replace")
                or f"建模进程退出 {proc.returncode}"
            )
        if original:
            (work / "input.step").unlink(missing_ok=True)
        if any(
            p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1
            for p in work.iterdir()
        ):
            raise ValueError("生成目录中存在非普通文件")
        result = json.loads((work / "report.json").read_bytes())
        if design and "definition" in result:
            from studio.assembly.relations import evaluate

            result["assembly"] = evaluate(result.pop("definition"), result["parts"], work)
            (work / "report.json").write_text(json.dumps(result, ensure_ascii=False, allow_nan=False))
        publish(result)
        return result

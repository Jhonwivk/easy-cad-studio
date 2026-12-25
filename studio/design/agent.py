"""Run a single background design conversation for the local workbench.
Inputs: the user's words, viewport context, current source and optional view.
Outputs: messages and independently evaluated snapshots.
Non-goals: prescribing modelling steps or choosing which version to adopt.
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from threading import Event

from studio.design.memory import list_memories
from studio.design.tools import ToolSession, install_cli
from studio.geometry.project_graph import restore_modular_sources
from studio.projects.storage import BASE, write_json

ENGINES = ("agy", "codex", "gemini")


def resolve_engine_bin(name: str) -> str | None:
    if found := shutil.which(name):
        return found
    if name == "agy":
        local = Path.home() / ".local" / "bin" / "agy"
        if local.is_file() and os.access(local, os.X_OK):
            return str(local)
    return None


def available_engines() -> list[str]:
    return [name for name in ENGINES if resolve_engine_bin(name)]


def default_engine() -> str:
    env_pref = os.environ.get("EASYCAD_ENGINE", "").strip().lower()
    avail = available_engines()
    if env_pref in avail:
        return env_pref
    return avail[0] if avail else "agy"

GUIDE = """你在 EasyCAD 内与工程师协作，使用中文简短交流。纯问答和澄清可直接答复；目标不明或工程条件冲突时先指出冲突并给出可行方案。
context.json 与附图（如有）记录当前版本、装配树、选中对象、静态检查及视角；单位 mm / deg，Z 向上，保留无关件与既有零件标识。
你可以自由编写单文件 model.py 或任意多文件 Python 工程（支持标准 import 导入自定义模块，也可选用 assembly.py + parts/*.py 模块化缓存与 Connector/place/mate/couple 辅助装配，按需运行 easycad guidance 或 easycad help 查看）。
通过 show("key", shape, "名称", "#91a3b2", material="aluminum") 或 place()/mate() 发布实体，柔性/过盈件可标 role="flexible"，装配关系与检验目标声明于 ASSEMBLY / CHECKS。
使用内置 easycad 命令同步构建（中间快速迭代可用 easycad build --fast）、静态核验、几何探针、运动试动、自动 DMU 或自定义仿真（easycad sim），自主安排设计与验证闭环；若想在界面提供一键仿真卡片，也可在回复末尾附 ```dmu-prompt\n{"kind":"verify"|"infer","summary":"说明","joints":N}\n```。
只在任务目录内工作，如实区分已实测结果与未验证假设，由工程师决定是否采用。
"""


def digest(report, checks=None):
    if report is None:
        return None
    pairs = checks.get("pairs", []) if checks else report.get("pairs", [])
    return dict(
        review={k: v for k, v in checks.items() if k not in ("pairs", "issue", "token")} if checks else None,
        parts=report["parts"],
        exchange=report.get("exchange"),
        assembly=report.get("assembly"),
        mate_specs=report.get("mate_specs"),
        pair_check=checks["status"] if checks else ("computed" if pairs else "not_run"),
        pairs=[{k: v for k, v in pair.items() if k not in ("points", "mesh")} for pair in pairs],
    )


def run_design(
    root: Path,
    prompt: str,
    context: dict,
    source: str,
    photo: bytes | tuple[bytes | None, bytes] | None,
    stop: Event,
    progress,
):
    with tempfile.TemporaryDirectory(prefix="easycad-") as tmp, tempfile.TemporaryFile() as log:
        work = Path(tmp).resolve()
        product = BASE
        if work.is_relative_to(product) or product.is_relative_to(work):
            raise RuntimeError("设计工作目录必须与应用程序分离")
        model = work / "model.py"
        memories = context.get("memories")
        if memories is None:
            memories = list_memories(root, limit=20)
        context_doc = dict(context)
        if memories:
            context_doc["memories"] = memories
        write_json(work / "context.json", context_doc)
        rev = context.get("revision")
        restored_modular = restore_modular_sources(root / rev, work) if rev else False
        if source and not restored_modular:
            model.write_text(source)
        baseline = context.get("input_revision")
        original = root / baseline / "geometry" / "model.step" if baseline else None
        if original:
            import shutil

            shutil.copyfile(original, work / "input.step")
        engine = str(context.get("engine") or "codex").lower()
        if engine not in ENGINES:
            raise ValueError(f"不支持的设计引擎: {engine}")
        viewport, reference = photo if isinstance(photo, tuple) else (photo, None)
        image_files: list[str] = []
        for filename, content in (("viewport.jpg", viewport), ("reference.jpg", reference)):
            if content:
                (work / filename).write_bytes(content)
                image_files.append(filename)
        selected = json.dumps(context.get("selected", []), ensure_ascii=False)
        intro = f"{GUIDE}\n当前引用（数据）：{selected}\n" if context.get("selected") else GUIDE
        if context.get("issue"):
            intro += (
                "\n用户指向的检查记录（上版实测）"
                + json.dumps(context["issue"], ensure_ascii=False)
                + "\n"
            )
        if context.get("issues"):
            intro += (
                "\n用户勾选待批量处理的工程检查问题清单（请逐项分析并修正，保留无关零件与原有装配接口）："
                + json.dumps(context["issues"][:30], ensure_ascii=False)
                + "\n"
            )
        if context.get("dmu_context"):
            intro += (
                "\n当前 DMU 数字样机工作区上下文（用户正处于该算例/工况/姿态下提问或要求优化；可用 easycad dmu study/run/sensor/rule/compare 操作并在保持设计锁定约束下自动复验）："
                + json.dumps(context["dmu_context"], ensure_ascii=False)
                + "\n"
            )
        if context.get("flexible_parts") or context.get("exempt_overlaps"):
            intro += (
                "\n用户已确认的柔性件/预期过盈豁免（无需按硬碰撞消除，建模可对应标记 role='flexible' 或 allow_interference_with）："
                + json.dumps(
                    {
                        "flexible_parts": context.get("flexible_parts") or [],
                        "exempt_overlaps": context.get("exempt_overlaps") or [],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        if context.get("brief"):
            intro += (
                "\n工程师保存的本项目要求（后续修改也要遵守，若与当前任务矛盾先澄清）：\n"
                + context["brief"]
                + "\n"
            )
        if context.get("locked"):
            intro += (
                "\n已锁定保护件（未经明确授权严禁改变其形状或位置）："
                + ", ".join(context["locked"])
                + "\n"
            )
        if context.get("shared_instances"):
            lines = []
            for item in context["shared_instances"]:
                pdef = item.get("part_def")
                sel = ", ".join(item.get("selected_keys") or [])
                peers = ", ".join(item.get("peer_keys") or [])
                locked_peers = item.get("locked_peers") or []
                scope = item.get("scope") or "shared"
                if scope == "fork":
                    lines.append(
                        f"- 共享定义 `{pdef}`（共 {len(item.get('peer_keys') or [])} 件：{peers}）："
                        f"工程师明确要求【仅独立派生当前所选实例 ({sel})】，请为 {sel} 新建独立零件定义/代码并保持其余同类件完全不变！"
                    )
                else:
                    warn = (
                        f"（警告：包含锁定件 {', '.join(locked_peers)}，严禁改动锁定件，请独立派生非锁定件或向用户确认）"
                        if locked_peers
                        else ""
                    )
                    lines.append(
                        f"- 共享定义 `{pdef}`（共 {len(item.get('peer_keys') or [])} 件：{peers}）："
                        f"工程师要求【同步修改全部同类共享实例】，请更新共享定义并同步应用到所有同类件{warn}。"
                    )
            intro += "\n共享实例修改范围约束：\n" + "\n".join(lines) + "\n"
        if context.get("ledger"):
            intro += (
                "\n历史决策账本（已采用/放弃记录）："
                + json.dumps(context["ledger"][-10:], ensure_ascii=False)
                + "\n"
            )
        if memories:
            mem_summary = [
                {
                    "id": m.get("id"),
                    "title": m.get("title"),
                    "problem": m.get("problem"),
                    "solution": m.get("solution"),
                    "tags": m.get("tags", []),
                }
                for m in memories[:15]
                if isinstance(m, dict)
            ]
            if mem_summary:
                intro += (
                    "\n已确认的建模经验记忆（遇到相关问题时优先参考，也可用 easycad memory search 检索）："
                    + json.dumps(mem_summary, ensure_ascii=False)
                    + "\n"
                )
        if reference:
            intro += "reference.jpg 是用户提供的外形参考。未给比例时不可从图中认定精确尺寸。"
            if viewport:
                intro += "第一张是工作台当前视图，第二张是参考图。"
        if engine in ("agy", "gemini") and image_files:
            intro += "\n工作目录中的附图文件：" + "、".join(image_files) + "（可按需读取查看）。\n"
        if continuing := context.get("continuing"):
            intro += (
                "\n以下工作还在进行，请结合最新补充继续完成。选中引用以各自版本为准。当前文件可能是未完成的预览。\n"
                + json.dumps(continuing, ensure_ascii=False)
            )
        full_prompt = intro + "\n用户原话：\n" + prompt

        if engine == "agy":
            agy_bin = resolve_engine_bin("agy") or "agy"
            cmd = [
                agy_bin,
                "--output-format",
                "stream-json",
                "--mode",
                "auto",
                "--dangerously-skip-permissions",
                "--disable-slash-commands",
            ]
            if agy_model := os.environ.get("EASYCAD_AGY_MODEL", "").strip():
                cmd.extend(["--model", agy_model])
            if len(full_prompt.encode()) <= 60_000:
                cmd.append(f"--print={full_prompt}")
            else:
                (work / "task.md").write_text(full_prompt, encoding="utf-8")
                cmd.append("--print=请先读取当前目录的 task.md 与 context.json，按其中要求完成设计任务。")
        elif engine == "gemini":
            cmd = [
                "gemini",
                "--output-format",
                "stream-json",
                "--approval-mode",
                "yolo",
                "--skip-trust",
                "-e",
                "none",
                "-p",
                "请按上述上下文、文件与用户要求执行设计任务。",
            ]
            if gemini_model := os.environ.get("EASYCAD_GEMINI_MODEL", "").strip():
                cmd.extend(["-m", gemini_model])
        else:
            cmd = [
                "codex",
                "exec",
                "--ephemeral",
                "--ignore-user-config",
                "-c",
                "sandbox_workspace_write.exclude_slash_tmp=true",
                "-c",
                "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                "--skip-git-repo-check",
                "--sandbox",
                "workspace-write",
                "--json",
                "--color",
                "never",
                "-C",
                str(work),
            ]
            for filename in image_files:
                cmd.extend(["-i", str(work / filename)])
            cmd.extend(["--", "-"])
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in (
                "PATH",
                "HOME",
                "USER",
                "LANG",
                "TMPDIR",
                "CODEX_HOME",
                "GEMINI_API_KEY",
                "GOOGLE_API_KEY",
                "GOOGLE_CLOUD_PROJECT",
                "GOOGLE_CLOUD_LOCATION",
                "GOOGLE_GENAI_USE_VERTEXAI",
                "GEMINI_MODEL",
                "XDG_CONFIG_HOME",
                "XDG_CACHE_HOME",
                "NODE_EXTRA_CA_CERTS",
                "HTTPS_PROXY",
                "HTTP_PROXY",
                "ALL_PROXY",
                "NO_PROXY",
                "https_proxy",
                "http_proxy",
                "all_proxy",
                "no_proxy",
                "SSL_CERT_FILE",
                "LC_ALL",
                "SHELL",
            )
        }
        # Keep command scratch files in this task and never inherit a project cwd.
        bin_dir = install_cli(work)
        local_bin = str(Path.home() / ".local" / "bin")
        env["PATH"] = f"{bin_dir}:{local_bin}:{env.get('PATH', '/usr/bin:/bin')}"
        scratch = work / ".tmp"
        scratch.mkdir()
        env["TMPDIR"] = str(scratch)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL if engine == "agy" else subprocess.PIPE,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=work,
            env=env,
            start_new_session=True,
        )
        offset = 0
        started = time.monotonic()
        # A correction may arrive between two show() calls. Rebuild incomplete source before offering it.
        interrupted_preview = continuing and context.get("revision") != continuing[0].get("version")
        exchange = (context.get("geometry") or {}).get("exchange") or {}
        reusable = (
            interrupted_preview
            and context.get("preview_complete")
            and exchange.get("valid")
            and exchange.get("expected") == exchange.get("read")
        )
        finish_pending = bool(interrupted_preview and not reusable)
        session = ToolSession(
            root=root,
            work=work,
            context=context,
            initial_source=source,
            original=original,
            stop=stop,
            progress=progress,
            initial_revision=context["revision"] if reusable else None,
            finish_pending=finish_pending,
        )
        answer = failure = ""
        try:
            if proc.stdin is not None:
                proc.stdin.write(full_prompt.encode())
                proc.stdin.close()
            attempt = int(context.get("_attempt") or 0)
            stream_chunks: list[str] = []
            think_entries: dict[str, str] = {}
            think_seqs: dict[str, int] = {}
            think_order: list[str] = []
            think_seq_counter = attempt * 1000
            think_started: float | None = None
            thinking_ms = 0
            agy_think_seq = 0
            agy_active_think_id: str | None = None
            agy_active_entry_id: str | None = None
            gemini_think_seq = 0
            gemini_need_new_think = True
            codex_think_seq = 0
            codex_active_iid: str | None = None
            raw_errors: list[str] = []

            def _emit_thinking(
                entry_id: str,
                text: str,
                *,
                active: bool,
                title: str | None = None,
                duration_ms: int | None = None,
                status: str | None = None,
                step: dict | None = None,
            ) -> None:
                nonlocal think_seq_counter
                if entry_id not in think_seqs:
                    think_seq_counter += 1
                    think_seqs[entry_id] = think_seq_counter
                    think_order.append(entry_id)
                clean_text = text[-24000:]
                think_entries[entry_id] = clean_text
                joined = "\n\n".join(
                    v for k in think_order if (v := think_entries.get(k, "").strip())
                )[-24000:]
                entry_payload: dict = {
                    "id": entry_id,
                    "text": clean_text,
                    "active": active,
                }
                if title:
                    entry_payload["title"] = title
                if duration_ms is not None:
                    entry_payload["duration_ms"] = duration_ms
                kwargs: dict = {
                    "thinking": joined,
                    "thinking_active": active,
                    "thinking_ms": thinking_ms,
                    "thinking_entry": entry_payload,
                }
                if status is not None:
                    kwargs["status"] = status
                if step is not None:
                    kwargs["step"] = step
                progress(**kwargs)

            def _close_thinking(entry_id: str | None) -> None:
                if entry_id and entry_id in think_entries and think_entries[entry_id].strip():
                    _emit_thinking(entry_id, think_entries[entry_id], active=False)
            engine_label = {"agy": "Antigravity", "gemini": "Gemini", "codex": "Codex"}.get(engine, engine)
            progress(
                status=f"正在连接 {engine_label} 引擎",
                step={
                    "id": "init",
                    "kind": "intent",
                    "title": "解析设计意图与三维上下文",
                    "detail": (
                        f"引用 {len(context.get('selected') or [])} 项"
                        + (f" · 锁定 {len(context.get('locked') or [])} 件" if context.get("locked") else "")
                        if (context.get("selected") or context.get("locked"))
                        else ("空白新建" if not source.strip() else "基于当前版本迭代")
                    ),
                    "state": "done",
                    "duration_ms": 12,
                },
            )
            if engine == "agy":
                progress(
                    step={
                        "id": "agy-boot",
                        "kind": "tool",
                        "title": "连接 Antigravity 设计引擎",
                        "detail": "初始化会话与三维上下文",
                        "state": "running",
                    }
                )
            agent_timeout_s = max(120.0, float(os.environ.get("EASYCAD_AGENT_TIMEOUT_S") or 1800.0))
            timed_out = False
            while True:
                if stop.is_set():
                    raise InterruptedError("已停止")
                if time.monotonic() - started > agent_timeout_s:
                    timed_out = True
                    break
                done = proc.poll() is not None
                # pread doesn't disturb the child's file position.
                block = os.pread(log.fileno(), 4 * 1024 * 1024, offset)
                for line in block.splitlines(keepends=True):
                    if not line.endswith(b"\n") and not done:
                        break
                    offset += len(line)
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        text = line.decode(errors="replace").strip()
                        if text:
                            raw_errors.append(text)
                            if len(raw_errors) > 12:
                                raw_errors.pop(0)
                        continue
                    etype = event.get("event") or event.get("type")
                    if engine == "agy":
                        if etype == "init":
                            progress(
                                status="正在提交三维上下文",
                                step={
                                    "id": "agy-boot",
                                    "kind": "tool",
                                    "title": "连接 Antigravity 设计引擎",
                                    "detail": "引擎已就绪",
                                    "state": "done",
                                },
                            )
                        elif etype == "step_update":
                            upd = event.get("step_update") if isinstance(event.get("step_update"), dict) else event
                            step_type = str(upd.get("step_type") or "")
                            step_idx = upd.get("step_index", 0)
                            step_state = str(upd.get("state") or "").upper()
                            is_step_done = step_state == "DONE"
                            dur_s = upd.get("duration_seconds")
                            usage = upd.get("usage") if isinstance(upd.get("usage"), dict) else {}
                            think_toks = int(usage.get("thinking_tokens") or 0)
                            delta = upd.get("text_delta")
                            if step_type == "user_input":
                                agy_think_seq += 1
                                agy_active_think_id = f"agy-think-{agy_think_seq}"
                                agy_active_entry_id = f"t{attempt}-{agy_active_think_id}"
                                progress(
                                    status="模型正在深度推演设计方案",
                                    thinking_active=True,
                                    thinking_entry={
                                        "id": agy_active_entry_id,
                                        "title": "推演设计方案",
                                        "text": "分析需求、装配结构与几何约束…",
                                        "active": True,
                                        "group_key": "think",
                                    },
                                    step={
                                        "id": agy_active_think_id,
                                        "kind": "think",
                                        "title": "深度推演设计方案",
                                        "detail": "分析几何尺寸、装配结构与约束",
                                        "state": "running",
                                    },
                                )
                            elif "think" in step_type:
                                if think_started is None:
                                    think_started = time.monotonic()
                                target_tid = agy_active_think_id or f"think-{step_idx}"
                                entry_id = f"t{attempt}-{target_tid}"
                                agy_active_entry_id = entry_id
                                prev_text = think_entries.get(entry_id, "")
                                if isinstance(delta, str) and delta:
                                    entry_text = (prev_text + delta)[-24000:]
                                elif isinstance(upd.get("text"), str) and upd.get("text"):
                                    entry_text = upd["text"][-24000:]
                                else:
                                    entry_text = prev_text
                                if isinstance(dur_s, (int, float)) and dur_s > 0:
                                    thinking_ms = max(thinking_ms, int(dur_s * 1000))
                                elif think_started is not None:
                                    thinking_ms = max(thinking_ms, int((time.monotonic() - think_started) * 1000))
                                snippet = next(
                                    (
                                        ln.strip(" -#*>\t`")
                                        for ln in reversed(entry_text.splitlines())
                                        if ln.strip()
                                    ),
                                    "",
                                )[:46]
                                if is_step_done:
                                    agy_active_think_id = None
                                    agy_active_entry_id = None
                                _emit_thinking(
                                    entry_id,
                                    entry_text,
                                    active=not is_step_done,
                                    title="推演设计方案",
                                    duration_ms=int(dur_s * 1000)
                                    if is_step_done and isinstance(dur_s, (int, float))
                                    else None,
                                    status="正在推演设计方案" if not is_step_done else "正在规划建模动作",
                                    step={
                                        "id": target_tid,
                                        "kind": "think",
                                        "title": "推演设计方案",
                                        "detail": snippet or "分析几何尺寸与装配约束",
                                        "state": "done" if is_step_done else "running",
                                        "duration_ms": int(dur_s * 1000)
                                        if is_step_done and isinstance(dur_s, (int, float))
                                        else None,
                                    },
                                )
                            elif step_type and "tool" in step_type:
                                stream_chunks.clear()
                                if agy_active_entry_id and agy_active_entry_id not in think_entries:
                                    progress(
                                        thinking_entry={
                                            "id": agy_active_entry_id,
                                            "active": False,
                                        }
                                    )
                                _close_thinking(agy_active_entry_id)
                                agy_active_entry_id = None
                                if agy_active_think_id is not None:
                                    progress(
                                        step={
                                            "id": agy_active_think_id,
                                            "kind": "think",
                                            "title": "深度推演设计方案",
                                            "state": "done",
                                        }
                                    )
                                    agy_active_think_id = None
                                tool_info = upd.get("tool_info") if isinstance(upd.get("tool_info"), dict) else {}
                                tname = str(upd.get("tool_name") or tool_info.get("name") or "")
                                params = (
                                    tool_info.get("parameters")
                                    if isinstance(tool_info.get("parameters"), dict)
                                    else {}
                                )
                                path_val = str(
                                    params.get("Path")
                                    or params.get("path")
                                    or params.get("TargetFile")
                                    or ""
                                )
                                cmd_val = str(params.get("CommandLine") or params.get("command") or "")
                                rel_name = ""
                                if path_val:
                                    try:
                                        p_obj = Path(path_val)
                                        rel_name = (
                                            str(p_obj.relative_to(work))
                                            if p_obj.is_absolute() and p_obj.is_relative_to(work)
                                            else p_obj.name
                                        )
                                    except Exception:
                                        rel_name = Path(path_val).name
                                if tname in ("write_file", "edit_file", "replace_in_file", "multi_edit") or path_val.endswith(
                                    ".py"
                                ):
                                    fname_label = rel_name or "model.py"
                                    progress(
                                        thinking_active=False,
                                        status=f"正在编写 {fname_label}",
                                        thinking_entry={
                                            "id": f"t{attempt}-code-{step_idx}",
                                            "title": "编写建模脚本",
                                            "text": fname_label,
                                            "active": not is_step_done,
                                            "group_key": "code",
                                        },
                                        step={
                                            "id": f"tool-{step_idx}",
                                            "kind": "code",
                                            "title": f"更新 {fname_label}",
                                            "detail": "调整特征尺寸与装配参数"
                                            if "edit" in tname
                                            else "编写参数化 B-Rep 代码",
                                            "state": "done" if is_step_done else "running",
                                        },
                                    )
                                elif tname in ("read_file", "view_file"):
                                    fname = rel_name or "工程文件"
                                    progress(
                                        thinking_active=False,
                                        status=f"正在读取 {fname}",
                                        thinking_entry={
                                            "id": f"t{attempt}-read-{step_idx}",
                                            "title": "读取参考视图"
                                            if fname.endswith((".jpg", ".png"))
                                            else "读取工程文件",
                                            "text": fname,
                                            "active": not is_step_done,
                                            "group_key": "read",
                                        },
                                        step={
                                            "id": f"tool-{step_idx}",
                                            "kind": "inspect",
                                            "title": f"读取 {fname}",
                                            "detail": "核对几何上下文与图纸视图"
                                            if fname.endswith((".jpg", ".png"))
                                            else "读取当前版本源码与约束",
                                            "state": "done" if is_step_done else "running",
                                        },
                                    )
                                elif tname and "easycad" not in cmd_val:
                                    progress(
                                        thinking_active=False,
                                        status=f"正在执行 {tname}",
                                        step={
                                            "id": f"tool-{step_idx}",
                                            "kind": "tool",
                                            "title": f"执行辅助操作 ({tname})",
                                            "detail": cmd_val[:44],
                                            "state": "done" if is_step_done else "running",
                                        },
                                    )
                                else:
                                    progress(thinking_active=False)
                                if is_step_done:
                                    agy_think_seq += 1
                                    agy_active_think_id = f"agy-think-{agy_think_seq}"
                                    agy_active_entry_id = f"t{attempt}-{agy_active_think_id}"
                                    progress(
                                        status="模型正在分析结果并规划下一步",
                                        thinking_active=True,
                                        thinking_entry={
                                            "id": agy_active_entry_id,
                                            "title": "推演设计方案",
                                            "text": "分析当前状态并规划下一步…",
                                            "active": True,
                                            "group_key": "think",
                                        },
                                        step={
                                            "id": agy_active_think_id,
                                            "kind": "think",
                                            "title": "分析反馈并规划下一步",
                                            "detail": "评估几何结果与工程约束",
                                            "state": "running",
                                        },
                                    )
                            elif isinstance(delta, str) and delta:
                                _close_thinking(agy_active_entry_id)
                                agy_active_entry_id = None
                                if agy_active_think_id is not None:
                                    progress(
                                        step={
                                            "id": agy_active_think_id,
                                            "kind": "think",
                                            "title": "深度推演设计方案",
                                            "detail": f"推理 {think_toks} tokens" if think_toks else "准备输出设计说明",
                                            "state": "done",
                                            "duration_ms": int(dur_s * 1000)
                                            if is_step_done and isinstance(dur_s, (int, float))
                                            else None,
                                        }
                                    )
                                    agy_active_think_id = None
                                stream_chunks.append(delta)
                                answer = "".join(stream_chunks)
                                progress(
                                    status="正在输出设计说明",
                                    note=answer[-32000:],
                                    thinking_active=False,
                                )
                            elif isinstance(upd.get("text"), str) and upd.get("text") and "response" in step_type:
                                stream_chunks = [upd["text"]]
                                answer = upd["text"]
                                progress(
                                    status="正在输出设计说明",
                                    note=answer[-32000:],
                                    thinking_active=False,
                                )
                            elif is_step_done and "response" in step_type and think_toks > 0:
                                target_tid = agy_active_think_id or f"agy-think-done-{step_idx}"
                                target_eid = agy_active_entry_id or f"t{attempt}-{target_tid}"
                                agy_active_think_id = None
                                agy_active_entry_id = None
                                dur_ms_val = int(dur_s * 1000) if isinstance(dur_s, (int, float)) and dur_s > 0 else None
                                if dur_ms_val:
                                    thinking_ms += dur_ms_val
                                progress(
                                    status="完成方案推演，准备执行动作",
                                    thinking_ms=thinking_ms,
                                    thinking_entry={
                                        "id": target_eid,
                                        "title": "推演设计方案",
                                        "text": f"完成方案推演（{think_toks} tokens）",
                                        "active": False,
                                        "duration_ms": dur_ms_val,
                                        "group_key": "think",
                                    },
                                    step={
                                        "id": target_tid,
                                        "kind": "think",
                                        "title": "完成方案推演",
                                        "detail": f"推理 {think_toks} thinking tokens",
                                        "state": "done",
                                        "duration_ms": dur_ms_val,
                                    },
                                )
                        elif etype == "result":
                            res_obj = event.get("result") if isinstance(event.get("result"), dict) else event
                            resp_text = res_obj.get("response") or res_obj.get("text") or event.get("response")
                            if isinstance(resp_text, str) and resp_text.strip():
                                answer = resp_text
                                progress(note=answer[-32000:], thinking_active=False)
                            status_str = str(res_obj.get("status") or event.get("status") or "").upper()
                            err_val = res_obj.get("error") or event.get("error")
                            if status_str in ("ERROR", "FAILED") or err_val:
                                failure = str(err_val or f"Antigravity 执行状态: {status_str}")
                        elif etype == "error":
                            err_msg = str(event.get("message") or event.get("error") or "")
                            if err_msg:
                                failure = err_msg
                    elif engine == "gemini":
                        if etype == "thought" or (etype == "message" and event.get("thought")):
                            if think_started is None:
                                think_started = time.monotonic()
                            tchunk = str(event.get("content") or event.get("text") or "")
                            if tchunk:
                                if gemini_need_new_think:
                                    gemini_think_seq += 1
                                    gemini_need_new_think = False
                                entry_id = f"t{attempt}-gemini-think-{gemini_think_seq}"
                                entry_text = (think_entries.get(entry_id, "") + tchunk)[-24000:]
                                thinking_ms = int((time.monotonic() - think_started) * 1000)
                                _emit_thinking(
                                    entry_id,
                                    entry_text,
                                    active=True,
                                    title="推演设计方案",
                                    status="正在推演设计方案",
                                    step={
                                        "id": entry_id,
                                        "kind": "think",
                                        "title": "推演设计方案",
                                        "detail": tchunk.strip()[:46],
                                        "state": "running",
                                    },
                                )
                        elif etype == "message" and event.get("role") == "assistant":
                            if not gemini_need_new_think and gemini_think_seq > 0:
                                _close_thinking(f"t{attempt}-gemini-think-{gemini_think_seq}")
                                gemini_need_new_think = True
                            chunk = str(event.get("content", ""))
                            if event.get("delta"):
                                stream_chunks.append(chunk)
                                answer = "".join(stream_chunks)
                            else:
                                stream_chunks = [chunk]
                                answer = chunk
                            if answer:
                                progress(
                                    status="正在输出设计说明",
                                    note=answer[-32000:],
                                    thinking_active=False,
                                )
                        elif etype == "tool_use":
                            if not gemini_need_new_think and gemini_think_seq > 0:
                                _close_thinking(f"t{attempt}-gemini-think-{gemini_think_seq}")
                                gemini_need_new_think = True
                            stream_chunks.clear()
                            progress(thinking_active=False)
                        elif etype == "result" and event.get("status") == "error":
                            failure = str(event.get("error") or event.get("message") or "Gemini 执行失败")
                        elif etype == "error":
                            err_msg = str(event.get("message") or "")
                            if err_msg:
                                failure = err_msg
                    else:
                        item = event.get("item", {})
                        itype = item.get("type")
                        raw_iid = item.get("id")
                        if itype == "reasoning":
                            if think_started is None:
                                think_started = time.monotonic()
                            if raw_iid:
                                iid = str(raw_iid)
                            else:
                                if codex_active_iid is None:
                                    codex_think_seq += 1
                                    codex_active_iid = f"seq-{codex_think_seq}"
                                iid = codex_active_iid
                            rtext = str(item.get("text") or "")
                            is_done = etype == "item.completed"
                            if rtext:
                                entry_id = f"t{attempt}-think-{iid}"
                                thinking_ms = int((time.monotonic() - think_started) * 1000)
                                _emit_thinking(
                                    entry_id,
                                    rtext,
                                    active=not is_done,
                                    title="推演设计方案",
                                    status="正在推演设计方案",
                                    step={
                                        "id": entry_id,
                                        "kind": "think",
                                        "title": "推演设计方案",
                                        "detail": rtext.strip().splitlines()[-1][:46] if rtext.strip() else "",
                                        "state": "done" if is_done else "running",
                                    },
                                )
                            if is_done:
                                codex_active_iid = None
                        else:
                            codex_active_iid = None
                            iid = str(raw_iid or "0")
                            if itype == "file_change":
                                progress(
                                    thinking_active=False,
                                    status="正在编写建模代码",
                                    step={
                                        "id": f"file-{iid}",
                                        "kind": "code",
                                        "title": "更新建模脚本 model.py",
                                        "state": "done" if etype == "item.completed" else "running",
                                    },
                                )
                            elif etype == "item.completed" and itype == "agent_message":
                                answer = item.get("text", "")
                                progress(note=answer[-32000:], thinking_active=False)
                        if etype == "turn.failed":
                            failure = event.get("error", {}).get("message", "")
                handled = session.poll()
                session.tick_live_preview()
                if done and not block and not handled:
                    break
                if not handled:
                    stop.wait(0.05)
            if stop.is_set():
                raise InterruptedError("已停止")
            if timed_out:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                # Promote any completed live preview so built work is never discarded on timeout
                if not session.revision and getattr(session, "_live_ready_rev", None):
                    session.revision = session._live_ready_rev
                if session.revision:
                    if session.needs_final_step_export():
                        try:
                            session.build(force=True, fast=False)
                        except Exception:
                            pass
                    notice = (
                        f"本轮设计已达到时长上限（{int(agent_timeout_s)} 秒），"
                        "已保留最新构建完成的有效草稿，可在工作台直接查看、驱动或继续让 AI 补跑剩余步骤。"
                    )
                    final_text = f"{answer.rstrip()}\n\n{notice}" if answer.strip() else notice
                    progress(status="已达到时长上限，保留最新草稿", note=final_text[-32000:], thinking_active=False)
                    return final_text, session.revision
                raise TimeoutError("设计超时，尚未产出有效几何，已保留原版本")
            if proc.returncode or (engine != "gemini" and failure):
                label = {"agy": "Antigravity", "gemini": "Gemini", "codex": "Codex"}.get(engine, engine)
                fallback = (
                    " | ".join(raw_errors[-3:]) if raw_errors else f"请检查本机 {label} 的登录状态、额度与网络连接"
                )
                detail = (failure or fallback)[:420]
                raise RuntimeError("设计服务未完成请求。" + detail)
            if session.has_unbuilt_changes() or session.needs_final_step_export():
                try:
                    session.build(force=session.needs_final_step_export(), fast=False)
                except Exception:
                    pass
            if session.build_error:
                raise RuntimeError("几何未通过检查，原版本已保留。\n" + session.build_error[-420:])
            if not answer and not session.revision:
                raise RuntimeError("未收到设计结果，请重试")
            return answer or "新模型已可预览。", session.revision
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
            session.close()

"""Design intent, follow-up references, project brief and SSE live telemetry stream."""

import asyncio
import json
import time
from threading import Thread
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from studio.checks import review
from studio.design.agent import available_engines, default_engine, digest, resolve_engine_bin
from studio.design.conversation import design
from studio.design.memory import delete_memory, list_memories, save_memory, search_memories
from studio.design.selection import screenshot, selected_relation, selection
from studio.projects import workspace as ws

from .contracts import Brief, Design, EngineSelect, LockParts, MemoryConfirm, MemoryDelete, MemoryDismiss
from .projects import job_snapshot, state_snapshot

router = APIRouter()


@router.get("/api/design/stream")
async def stream_design(request: Request):
    """Server-Sent Events stream for real-time thinking tokens, action timeline and 3D previews."""
    loop = asyncio.get_running_loop()
    queue = ws.subscribe(loop)

    async def event_generator():
        try:
            initial = json.dumps(state_snapshot(), ensure_ascii=False)
            yield f"event: state\ndata: {initial}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    _, kind = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                # Micro-batch rapid token bursts (~25ms) for smooth 40fps UI updates without disk thrash.
                await asyncio.sleep(0.025)
                while not queue.empty():
                    try:
                        _, extra_kind = queue.get_nowait()
                        if extra_kind == "state":
                            kind = "state"
                    except asyncio.QueueEmpty:
                        break
                if kind == "job":
                    with ws.lock:
                        j_snap = job_snapshot()
                    if j_snap is not None:
                        payload = json.dumps(j_snap, ensure_ascii=False)
                        yield f"event: job\ndata: {payload}\n\n"
                        continue
                payload = json.dumps(state_snapshot(), ensure_ascii=False)
                yield f"event: state\ndata: {payload}\n\n"
        finally:
            ws.unsubscribe(loop, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/design/brief")
def save_brief(req: Brief):
    with ws.lock:
        if req.project != ws.data["active"]:
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        ws.current()["brief"] = req.text.strip()
        ws.persist()
        return {"ok": True}


@router.post("/api/design/lock")
def save_locked(req: LockParts):
    with ws.lock:
        if req.project != ws.data["active"]:
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        clean = sorted({k for k in req.keys if isinstance(k, str) and k})
        project = ws.current()
        project["locked"] = clean
        # Snapshot the geometry the engineer saw when locking, so later drafts compare against it
        old_fps = dict(project.get("locked_fingerprints") or {})
        try:
            head = ws.head(project)
            head_report = ws.read_report(head) if head else None
        except Exception:
            head_report = None
        current_fps = {
            p["key"]: p["fingerprint"]
            for p in ((head_report or {}).get("parts") or [])
            if isinstance(p, dict) and p.get("key") and p.get("fingerprint")
        }
        project["locked_fingerprints"] = {
            k: old_fps[k] if k in old_fps else current_fps[k] for k in clean if k in old_fps or k in current_fps
        }
        ws.persist()
        return {"ok": True, "locked": clean}


@router.post("/api/design/engine")
def select_engine(req: EngineSelect):
    with ws.lock:
        if ws.job:
            raise HTTPException(409, "请等待当前设计完成后再切换引擎")
        if not resolve_engine_bin(req.engine):
            raise HTTPException(503, f"本机未找到 {req.engine} CLI")
        ws.data["engine"] = req.engine
        ws.persist()
        return {"ok": True, "engine": req.engine}


@router.get("/api/design/memories")
def get_memories(query: str = "", limit: int = Query(default=20, ge=1, le=200)):
    items = search_memories(ws.ROOT, query, limit=limit) if query.strip() else list_memories(ws.ROOT, limit=limit)
    return {"items": items}


@router.post("/api/design/memory/confirm")
def confirm_memory(req: MemoryConfirm):
    with ws.lock:
        if req.project != ws.data.get("active"):
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        project = ws.current()
        messages = project.get("messages") or []
        if req.message_index >= len(messages):
            raise HTTPException(404, "未找到对应消息")
        msg = messages[req.message_index]
        proposals = msg.get("memory_proposals") or []
        proposal = next(
            (p for p in proposals if isinstance(p, dict) and p.get("id") == req.proposal_id),
            None,
        )
        if proposal is None:
            raise HTTPException(404, "未找到待确认的记忆建议")
        if proposal.get("status") != "pending":
            raise HTTPException(409, "该记忆建议已处理")
        title = (req.title if req.title is not None else str(proposal.get("title") or "")).strip()
        problem = (req.problem if req.problem is not None else str(proposal.get("problem") or "")).strip()
        solution = (req.solution if req.solution is not None else str(proposal.get("solution") or "")).strip()
        tags = req.tags if req.tags is not None else proposal.get("tags")
        try:
            item = save_memory(
                ws.ROOT,
                title=title,
                problem=problem,
                solution=solution,
                tags=tags,
                project_id=req.project,
                project_name=project.get("name"),
                source_version=msg.get("version"),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        proposal["status"] = "confirmed"
        proposal["memory_id"] = item["id"]
        proposal["title"] = item["title"]
        proposal["problem"] = item["problem"]
        proposal["solution"] = item["solution"]
        proposal["tags"] = item["tags"]
        ws.persist()
        return {"ok": True, "memory": item}


@router.post("/api/design/memory/dismiss")
def dismiss_memory(req: MemoryDismiss):
    with ws.lock:
        if req.project != ws.data.get("active"):
            raise HTTPException(409, "当前工程已切换，请刷新再试")
        project = ws.current()
        messages = project.get("messages") or []
        if req.message_index >= len(messages):
            raise HTTPException(404, "未找到对应消息")
        msg = messages[req.message_index]
        proposals = msg.get("memory_proposals") or []
        proposal = next(
            (p for p in proposals if isinstance(p, dict) and p.get("id") == req.proposal_id),
            None,
        )
        if proposal is None:
            raise HTTPException(404, "未找到待确认的记忆建议")
        if proposal.get("status") != "pending":
            raise HTTPException(409, "该记忆建议已处理")
        proposal["status"] = "dismissed"
        ws.persist()
        return {"ok": True}


@router.post("/api/design/memory/delete")
def remove_memory(req: MemoryDelete):
    with ws.lock:
        delete_memory(ws.ROOT, req.id)
        ws.notify("state")
        return {"ok": True}


@router.post("/api/design/send")
def send(req: Design):
    with ws.lock:
        project = ws.current()
        if req.task:
            if (
                not ws.job
                or ws.job["id"] != req.task
                or ws.job["changing"]
                or req.project != ws.data["active"]
            ):
                raise HTTPException(409, "设计进度已变化，已保留输入。请确认当前模型后重新发送")
            preview = ws.job["preview"]
            active_ver = preview["id"] if preview else ws.head(project)
            if req.version != active_ver:
                has_sub_pick = any(
                    (p.face is not None or p.edge is not None or p.vertex is not None or p.solid is not None)
                    for p in req.picks
                )
                active_report = preview["report"] if preview else ws.read_report(active_ver)
                active_keys = {p["key"] for p in (active_report or {}).get("parts", [])}
                if has_sub_pick or req.issue or any(p.key not in active_keys for p in req.picks):
                    raise HTTPException(409, "预览已更新，已保留输入。请检查引用后再补充")
                req.version = active_ver
        else:
            ws.check(req)
            preview = None
        avail = available_engines()
        engine = ws.data.get("engine")
        if engine not in avail:
            engine = default_engine()
        if engine not in avail:
            raise HTTPException(503, "本机未找到 Antigravity、Codex 或 Gemini CLI，请安装后重新启动 EasyCAD")
        if not req.text.strip():
            raise HTTPException(422, "请输入设计意图")
        report = preview["report"] if preview else ws.read_report(req.version)
        raw_checks = review.read(ws.ROOT / req.version) if req.version and not preview else None
        checks = review.apply_exemptions(
            raw_checks,
            flexible_parts=project.get("flexible_parts") or [],
            exempt_overlaps=project.get("exempt_overlaps") or [],
        )
        issue = None
        if req.issue:
            ref = req.issue
            selected = {p.key for p in req.picks}
            if checks and checks.get("token") == ref.token and {ref.a, ref.b} <= selected:
                issue = next((p for p in checks["pairs"] if p["a"] == ref.a and p["b"] == ref.b), None)
            if not issue:
                raise HTTPException(409, "干涉引用已改变，请在本版重新选择")
            issue = {k: v for k, v in issue.items() if k != "mesh"}
        batch_issues = [
            {k: v for k, v in item.items() if k != "mesh"}
            for item in (req.issues or [])
            if isinstance(item, dict)
        ]
        picks = selection(req, report)
        relation = selected_relation(req, report)
        shared_instances: list[dict] = []
        if report and req.picks:
            parts_by_key = {p["key"]: p for p in (report.get("parts") or []) if isinstance(p, dict) and p.get("key")}
            locked_set = set(project.get("locked") or [])
            seen_defs: set[str] = set()
            for p_pick in req.picks:
                p_info = parts_by_key.get(p_pick.key)
                pdef = p_info.get("part_def") if p_info else None
                if not pdef or pdef in seen_defs:
                    continue
                peers = [p["key"] for p in (report.get("parts") or []) if p.get("part_def") == pdef]
                if len(peers) > 1:
                    seen_defs.add(pdef)
                    sel_in_def = sorted({pk.key for pk in req.picks if parts_by_key.get(pk.key, {}).get("part_def") == pdef})
                    locked_peers = [k for k in peers if k in locked_set]
                    scope = req.instance_scope or ("fork" if locked_peers else "shared")
                    shared_instances.append(
                        {
                            "part_def": pdef,
                            "selected_keys": sel_in_def,
                            "peer_keys": peers,
                            "locked_peers": locked_peers,
                            "scope": scope,
                        }
                    )
        photo = screenshot(req.image)
        reference = screenshot(req.reference) if req.reference else (ws.job["reference"] if ws.job else None)
        source = ""
        if req.version:
            asm_file = ws.ROOT / req.version / "assembly.py"
            model_file = ws.ROOT / req.version / "model.py"
            if asm_file.is_file():
                source = asm_file.read_text(encoding="utf-8")
            elif model_file.is_file():
                source = model_file.read_text(encoding="utf-8")
        text = req.text.strip()
        line = dict(
            role="user",
            text=text,
            picks=picks,
            issue=issue,
            version=req.version,
            relation=relation,
            supplement=bool(req.task),
            attached=bool(req.reference),
        )
        context = dict(
            project_id=req.project,
            name=project["name"],
            engine=engine,
            brief=project.get("brief", ""),
            locked=project.get("locked", []),
            locked_fingerprints=project.get("locked_fingerprints", {}),
            flexible_parts=project.get("flexible_parts", []),
            exempt_overlaps=project.get("exempt_overlaps", []),
            input_revision=ws.input_revision(ws.head(project)),
            tree=ws.model_tree(report, project["name"]) if report else [],
            revision=req.version,
            selected=picks,
            shared_instances=shared_instances,
            instance_scope=req.instance_scope,
            relation=relation,
            view=req.view.model_dump() if req.view else None,
            hidden=req.hidden,
            geometry=digest(report, checks),
            issue=issue,
            issues=batch_issues,
            dmu_context=req.dmu_context,
            recent=project["messages"][-16:],
            ledger=project.get("ledger", [])[-16:],
            memories=list_memories(ws.ROOT, limit=20),
            continuing=list(ws.job["instructions"]) if ws.job else [],
            preview_complete=bool(preview and report["complete"]),
            has_reference=bool(reference),
        )
        # Image bytes remain task-local and never become part of the project history.
        request = (text, context, source, (photo, reference) if reference else photo)
        project["messages"].append(line)
        ws.persist()
        if req.task:
            ws.job["instructions"].append(line)
            ws.job.update(
                follow=request,
                reference=reference,
                changing=True,
                status="已收到补充，正在切换",
                note="",
                thinking_active=False,
            )
            ws.stop.set()
            ws.notify("job")
        else:
            ws.stop.clear()
            ws.last_timeline = None
            ws.job = dict(
                id=uuid4().hex,
                started_at=time.time(),
                status="正在理解设计意图",
                note="",
                thinking="",
                thinking_active=False,
                thinking_ms=0,
                steps=[],
                preview=None,
                follow=None,
                changing=False,
                origin=text,
                instructions=[line],
                reference=reference,
            )
            ws.notify("state")
            Thread(target=design, args=(project, request), daemon=True).start()
        return {"ok": True}

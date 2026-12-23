"""Run a turn, keep supplement requests and publish a separate candidate for the engineer."""

import time
from uuid import uuid4

from studio.checks import review
from studio.projects import workspace as ws

from .agent import run_design


def _clean_steps(raw_steps: list[dict] | None) -> list[dict]:
    out = []
    now = time.time()
    for s in raw_steps or []:
        item = {k: v for k, v in s.items() if not k.startswith("_")}
        if item.get("state") == "running":
            started = s.get("_started_ts", s.get("ts", now))
            item["state"] = "done"
            item["duration_ms"] = max(1, int((now - started) * 1000))
        out.append(item)
    return out


def design(project, request):
    """One worker owns the job until the last correction or explicit stop."""

    def progress(**updates):
        step = updates.pop("step", None)
        thinking_entry = updates.pop("thinking_entry", None)
        memory_proposal = updates.pop("memory_proposal", None)
        has_preview = "preview" in updates
        with ws.lock:
            if not ws.stop.is_set() and ws.job is not None:
                if step is not None:
                    ws.upsert_job_step(step)
                if thinking_entry is not None:
                    ws.upsert_job_thinking(thinking_entry)
                if memory_proposal is not None and isinstance(memory_proposal, dict):
                    proposals = ws.job.setdefault("memory_proposals", [])
                    pid = memory_proposal.get("id")
                    if not pid or all(p.get("id") != pid for p in proposals):
                        proposals.append(dict(memory_proposal))
                if has_preview:
                    preview = updates.get("preview")
                    if isinstance(preview, dict) and preview.get("id"):
                        rep = preview.get("report") if isinstance(preview.get("report"), dict) else None
                        if rep and rep.get("complete") is True:
                            turn_revs = ws.job.setdefault("turn_revisions", [])
                            if all(r.get("revision") != preview["id"] for r in turn_revs):
                                turn_revs.append(
                                    {
                                        "revision": preview["id"],
                                        "title": str(updates.get("status") or "阶段建模"),
                                        "report": rep,
                                    }
                                )
                if updates:
                    ws.job.update(updates)
        ws.notify("state" if has_preview else "job")

    attempt = 0
    while True:
        prompt, context, source, photo = request
        run_context = {**context, "_attempt": attempt}
        try:
            reply, ident = run_design(ws.ROOT, prompt, run_context, source, photo, ws.stop, progress)
            role = "ai"
        except Exception as exc:
            role, reply, ident = "error", str(exc), None
        with ws.lock:
            if ws.job["follow"] is not None:
                attempt += 1
                request = ws.job["follow"]
                ws.stop.clear()
                ws.finalize_job_thinking()
                ws.upsert_job_step(
                    {
                        "id": f"steer-{uuid4().hex[:8]}",
                        "kind": "intent",
                        "title": "按补充指令即时转向",
                        "detail": request[0][:56],
                        "state": "done",
                    }
                )
                ws.job.update(
                    id=uuid4().hex,
                    changing=False,
                    status="正在按补充要求修改 · 仍显示上次预览"
                    if ws.job["preview"]
                    else "正按补充要求继续设计",
                    note="",
                    thinking_active=False,
                    follow=None,
                )
                ws.notify("state")
                continue
            ws.finalize_job_thinking()
            baseline = project["current"]
            final_thinking = (ws.job.get("thinking") or "").strip()
            final_thinking_ms = ws.job.get("thinking_ms") or 0
            final_thinking_entries = [
                dict(e)
                for e in (ws.job.get("thinking_entries") or [])
                if isinstance(e, dict) and (str(e.get("text") or "").strip() or e.get("images"))
            ]
            final_proposals = [
                dict(p) for p in (ws.job.get("memory_proposals") or []) if isinstance(p, dict)
            ]
            turn_revs = list(ws.job.get("turn_revisions") or [])
            final_steps = _clean_steps(ws.job.get("steps"))
            started_at = ws.job.get("started_at") or time.time()
            elapsed_ms = max(1, int((time.time() - started_at) * 1000))
            if ws.stop.is_set():
                role, reply, ident = "info", "已停止，之前的模型已保留", None
            if ident:
                candidates = project.setdefault("candidates", [])
                if project["draft"] and not any(c["id"] == project["draft"]["id"] for c in candidates):
                    candidates.append(project["draft"])
                draft = dict(id=ident, name=prompt.strip()[:80], parent=baseline)
                candidates.append(draft)
                while len(candidates) > 8:
                    project.setdefault("previous_drafts", []).append(candidates.pop(0))
                project["draft"] = draft
                if not baseline and not project["versions"] and not project.get("custom_name"):
                    project["name"] = ws.job["origin"][:30]
                prev_evo_rev = baseline
                for item in turn_revs:
                    rev = item.get("revision")
                    if rev and rev != ident:
                        ws.append_evolution_step(
                            project,
                            revision=rev,
                            title=str(item.get("title") or "阶段建模"),
                            kind="build",
                            report=item.get("report"),
                            parent_revision=prev_evo_rev,
                        )
                        prev_evo_rev = rev
                ws.append_evolution_step(
                    project,
                    revision=ident,
                    title=prompt.strip()[:80] or "候选方案",
                    kind="candidate",
                    parent_revision=prev_evo_rev,
                )
            msg = dict(role=role, text=reply, version=ident or baseline)
            if role == "ai":
                if final_thinking:
                    msg["thinking"] = final_thinking
                    msg["thinking_ms"] = final_thinking_ms
                if final_thinking_entries:
                    msg["thinking_entries"] = final_thinking_entries
                if final_proposals:
                    msg["memory_proposals"] = final_proposals
                if final_steps:
                    msg["steps"] = final_steps
                    msg["elapsed_ms"] = elapsed_ms
            project["messages"].append(msg)
            if final_steps:
                ws.last_timeline = {
                    "project": ws.data.get("active"),
                    "version": ident or baseline,
                    "steps": final_steps,
                    "elapsed_ms": elapsed_ms,
                    "status": "stopped" if role == "info" else ("error" if role == "error" else "done"),
                }
            ws.job = None
            ws.persist()
            if ident:
                current_report = ws.read_report(ident)
                # Unadopted first drafts have no adopted baseline; compare against the revision the user edited
                prev_rev = baseline or context.get("revision") or ""
                if prev_rev == ident:
                    prev_rev = ""
                try:
                    prev_report = ws.read_report(prev_rev) if prev_rev else None
                except Exception:
                    prev_report = None
                _, _, baseline_fps = review.prepare_targets(
                    current_report,
                    locked=project.get("locked", []),
                    baseline_report=prev_report,
                    baseline_dir=(ws.ROOT / prev_rev) if prev_rev else None,
                    locked_fingerprints=project.get("locked_fingerprints"),
                )
                review.schedule(
                    ws.ROOT,
                    ident,
                    current_report,
                    context.get("issue"),
                    locked=project.get("locked", []),
                    baseline_fingerprints=baseline_fps,
                    flexible_parts=project.get("flexible_parts", []),
                    exempt_overlaps=project.get("exempt_overlaps", []),
                    baseline_report=prev_report,
                )
            return

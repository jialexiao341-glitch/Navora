"""Work Orchestrator: coordinates parallel Maker + Checker execution."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.log import logger
from agent.todo.service import get_todo_store, resolve_assistant_db_path
from agent.work.store import WorkStore
from agent.work.workers import (
    parse_model_spec,
    resolve_engine,
    run_builtin_checker,
    run_builtin_maker,
    run_deepseek_checker,
    run_deepseek_maker,
    run_external_cli,
)

_lock = threading.Lock()
_store_instance: Optional[WorkStore] = None
_orch_instance: Optional["WorkOrchestrator"] = None
_store_path: Optional[Path] = None


class WorkOrchestrator:
    """Runs isolated Maker + Checker work pipelines and tracks live progress."""

    def __init__(self, store: WorkStore, workspace_dir: Optional[Path] = None):
        self.store = store
        self.workspace_dir = Path(workspace_dir) if workspace_dir else store.db_path.parent

    def start_run(
        self,
        title: str,
        prompt: str,
        *,
        todo_id: str = "",
        mode: str = "maker_checker",
        maker_engine: str = "auto",
        checker_engine: str = "auto",
        maker_model: str = "",
        checker_model: str = "",
        attachments: Optional[List[str]] = None,
        background: bool = True,
    ) -> Dict[str, Any]:
        run_mode = "single" if mode == "single" else "maker_checker"
        run_rec = self.store.create_run(
            title=title,
            prompt=prompt,
            todo_id=todo_id,
            mode=run_mode,
        )
        run_id = run_rec["id"]
        workdir = self.workspace_dir / "work_runs" / run_id
        workdir.mkdir(parents=True, exist_ok=True)
        self.store.update_run(run_id, workspace_dir=str(workdir))

        m_engine, m_model = parse_model_spec(maker_model, maker_engine, "maker")
        m_display = m_model if m_model and m_model != "builtin" else m_engine
        maker_w = self.store.add_worker(run_id, "maker", m_display, "等待执行…")
        maker_w["_engine"] = m_engine
        maker_w["_model"] = m_model

        checker_w = None
        if run_mode == "maker_checker":
            c_engine, c_model = parse_model_spec(checker_model, checker_engine, "checker")
            c_display = c_model if c_model and c_model != "builtin" else c_engine
            checker_w = self.store.add_worker(run_id, "checker", c_display, "等待核对…")
            checker_w["_engine"] = c_engine
            checker_w["_model"] = c_model

        if todo_id:
            try:
                get_todo_store(self.workspace_dir).update_todo(todo_id, status="in_progress")
            except Exception:
                pass

        att_list = list(attachments or [])
        if background:
            t = threading.Thread(
                target=self._execute_pipeline,
                args=(run_id, title, prompt, workdir, maker_w, checker_w, att_list, todo_id),
                daemon=True,
                name=f"navora-work-{run_id}",
            )
            t.start()
            return self.store.get_run(run_id) or run_rec

        self._execute_pipeline(run_id, title, prompt, workdir, maker_w, checker_w, att_list, todo_id)
        return self.store.get_run(run_id) or run_rec

    def _execute_pipeline(
        self,
        run_id: str,
        title: str,
        prompt: str,
        workdir: Path,
        maker_w: Dict[str, Any],
        checker_w: Optional[Dict[str, Any]],
        attachments: List[str],
        todo_id: str,
    ) -> None:
        now = time.time()
        self.store.update_run(run_id, status="running", started_at=now)
        self.store.update_worker(maker_w["id"], status="running", started_at=now, progress_pct=10, progress_label="启动执行…")

        def _maker_prog(pct: int, label: str) -> None:
            self.store.update_worker(maker_w["id"], progress_pct=pct, progress_label=label)

        # Stage local attachment copies inside isolated workdir so external CLIs can read them directly
        staged_attachments: List[str] = []
        staged_names: List[str] = []
        for raw_att in attachments:
            p = Path(str(raw_att or "").strip())
            if p.is_file():
                dst = workdir / p.name
                try:
                    if not dst.exists():
                        shutil.copy2(p, dst)
                    staged_attachments.append(str(dst))
                    staged_names.append(p.name)
                except OSError:
                    staged_attachments.append(str(p))
            elif raw_att:
                staged_attachments.append(str(raw_att))

        artifact_paths: List[str] = []
        m_usage: Dict[str, int] = {}
        m_eng = maker_w.get("_engine") or maker_w["engine"]
        m_mod = maker_w.get("_model") or ""
        try:
            if m_eng == "internal":
                m_ok, m_summary, m_log, artifact_paths = run_builtin_maker(
                    title, prompt, workdir, staged_attachments, _maker_prog
                )
            elif m_eng == "deepseek":
                m_ok, m_summary, m_log, artifact_paths, m_usage = run_deepseek_maker(
                    title, prompt, workdir, staged_attachments, m_mod or "deepseek-chat", _maker_prog
                )
            else:
                att_note = (
                    f"\n当前工作目录已为你准备好输入文件：{', '.join(staged_names)}，请直接读取分析。"
                    if staged_names
                    else ""
                )
                maker_prompt = (
                    f"任务：{title}\n"
                    f"{('要求：' + prompt) if prompt else ''}"
                    f"{att_note}\n"
                    f"请在当前工作目录生成完整、可交互的中文 HTML5 报告并直接保存为 index.html（不要只输出纯文本）。"
                ).strip()
                m_ok, m_summary, m_log, m_usage = run_external_cli(
                    m_eng, maker_prompt, workdir, _maker_prog, model=m_mod
                )
                artifact_paths = [
                    str(p) for p in workdir.glob("*.html") if p.is_file()
                ] + [str(p) for p in workdir.glob("*.md") if p.is_file()]
                if not any(p.endswith(".html") for p in artifact_paths):
                    _, _, _, fallback_arts = run_builtin_maker(
                        title, prompt or title, workdir, staged_attachments, _maker_prog
                    )
                    artifact_paths.extend([a for a in fallback_arts if a not in artifact_paths])
            self.store.update_worker(
                maker_w["id"],
                status="done" if m_ok else "failed",
                progress_pct=100 if m_ok else 90,
                output_summary=m_summary,
                log_text=m_log,
                finished_at=time.time(),
                **m_usage,
            )
        except Exception as e:
            m_ok, m_summary = False, str(e)
            self.store.update_worker(
                maker_w["id"], status="failed", output_summary=m_summary, finished_at=time.time()
            )

        v_ok = True
        v_summary = ""
        if checker_w is not None:
            self.store.update_run(run_id, status="verifying", artifact_paths=artifact_paths, summary=m_summary)
            self.store.update_worker(
                checker_w["id"],
                status="running",
                started_at=time.time(),
                progress_pct=15,
                progress_label="启动独立核对…",
            )

            def _checker_prog(pct: int, label: str) -> None:
                self.store.update_worker(checker_w["id"], progress_pct=pct, progress_label=label)

            c_usage: Dict[str, int] = {}
            c_eng = checker_w.get("_engine") or checker_w["engine"]
            c_mod = checker_w.get("_model") or ""
            try:
                if c_eng == "internal":
                    v_ok, v_summary, v_log = run_builtin_checker(
                        title, workdir, staged_attachments, artifact_paths, _checker_prog
                    )
                elif c_eng == "deepseek":
                    v_ok, v_summary, v_log, c_usage = run_deepseek_checker(
                        title, workdir, staged_attachments, artifact_paths, c_mod or "deepseek-chat", _checker_prog
                    )
                else:
                    verify_prompt = (
                        f"请独立核对以下任务的交付结果是否准确完整：{title}\n"
                        f"产物文件：{', '.join(artifact_paths) or '(工作目录内文件)'}\n"
                        f"工作目录内原始附件：{', '.join(staged_names) or '无'}"
                    )
                    v_ok, v_summary, v_log, c_usage = run_external_cli(
                        c_eng, verify_prompt, workdir, _checker_prog, model=c_mod
                    )
                    if not v_ok:
                        fb_ok, fb_summary, fb_log = run_builtin_checker(
                            title, workdir, staged_attachments, artifact_paths, _checker_prog
                        )
                        v_ok = fb_ok
                        v_summary = f"{fb_summary}（外部 CLI 已自动降级为内置核对）"
                        v_log = f"[external fallback reason] {v_log}\n\n{fb_log}"
                self.store.update_worker(
                    checker_w["id"],
                    status="done" if v_ok else "failed",
                    progress_pct=100 if v_ok else 90,
                    output_summary=v_summary,
                    log_text=v_log,
                    finished_at=time.time(),
                    **c_usage,
                )
            except Exception as e:
                v_ok, v_summary = False, str(e)
                self.store.update_worker(
                    checker_w["id"], status="failed", output_summary=v_summary, finished_at=time.time()
                )

        final_status = "completed" if (m_ok and v_ok) else "failed"
        self.store.update_run(
            run_id,
            status=final_status,
            artifact_paths=artifact_paths,
            summary=m_summary,
            verification_summary=v_summary,
            finished_at=time.time(),
        )
        if final_status == "completed" and todo_id:
            try:
                get_todo_store(self.workspace_dir).update_todo(todo_id, status="done")
            except Exception:
                pass
        logger.info(f"[Work] Run {run_id} finished: status={final_status}, artifacts={len(artifact_paths)}")


def get_work_store(workspace_dir: Optional[Path] = None) -> WorkStore:
    global _store_instance, _orch_instance, _store_path
    target = resolve_assistant_db_path(workspace_dir).resolve()
    with _lock:
        if _store_instance is None or _store_path != target:
            _store_instance = WorkStore(target)
            _store_instance.recover_interrupted_runs()
            _orch_instance = WorkOrchestrator(_store_instance, workspace_dir=target.parent)
            _store_path = target
        return _store_instance


def get_work_orchestrator(workspace_dir: Optional[Path] = None) -> WorkOrchestrator:
    get_work_store(workspace_dir)
    assert _orch_instance is not None
    return _orch_instance


def reset_work() -> None:
    global _store_instance, _orch_instance, _store_path
    with _lock:
        _store_instance = None
        _orch_instance = None
        _store_path = None

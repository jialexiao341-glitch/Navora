"""Work Orchestration endpoints: /api/work/*."""

import json
import sys
from urllib.parse import quote

import web

from agent.todo.service import get_todo_store
from agent.work.orchestrator import get_work_orchestrator, get_work_store
from agent.work.quota import (
    fetch_antigravity_quota,
    fetch_deepseek_balance,
    get_gemini_cli_quota_info,
)
from agent.work.workers import detect_available_engines, list_work_model_options
from channel.web.core._common import _require_auth
from common.log import logger


def _read_json_body() -> dict:
    raw = web.data()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _attach_preview_urls(run: dict) -> dict:
    out = dict(run)
    previews = []
    for p in out.get("artifact_paths") or []:
        previews.append(
            {
                "path": p,
                "url": f"/api/file?path={quote(str(p), safe='')}",
            }
        )
    out["artifacts"] = previews
    return out


class WorkEnginesHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            engines = detect_available_engines()
            model_options = list_work_model_options()
            mcp_cmd = f"{sys.executable} -m agent.mcp_server.local_memory_server"
            return json.dumps(
                {
                    "status": "success",
                    "engines": engines,
                    "model_options": model_options,
                    "mcp_command": mcp_cmd,
                },
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] WorkEngines GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class WorkQuotaHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(refresh="0")
            force = str(params.refresh or "").strip().lower() in ("1", "true", "yes")
            antigravity = fetch_antigravity_quota(force_refresh=force)
            deepseek = fetch_deepseek_balance(force_refresh=force)
            gemini_cli = get_gemini_cli_quota_info()
            wstore = get_work_store()
            local_usage = wstore.usage_summary()
            by_engine = wstore.usage_by_engine()
            antigravity["usage"] = by_engine.get("antigravity_cli", {})
            deepseek["usage"] = by_engine.get("internal", {})
            gemini_cli["usage"] = by_engine.get("gemini_cli", {})
            return json.dumps(
                {
                    "status": "success",
                    "quota": antigravity,
                    "antigravity": antigravity,
                    "deepseek": deepseek,
                    "gemini_cli": gemini_cli,
                    "local_usage": local_usage,
                    "usage_by_engine": by_engine,
                },
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] WorkQuota GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class WorkRunsHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(limit="20")
            try:
                limit = max(1, min(50, int(params.limit)))
            except (TypeError, ValueError):
                limit = 20
            runs = [_attach_preview_urls(r) for r in get_work_store().list_runs(limit=limit)]
            return json.dumps({"status": "success", "runs": runs}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] WorkRuns GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class WorkStartHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            todo_id = (body.get("todo_id") or "").strip()
            title = (body.get("title") or "").strip()
            prompt = (body.get("prompt") or "").strip()
            attachments = body.get("attachments") if isinstance(body.get("attachments"), list) else []

            if todo_id and not title:
                todo = get_todo_store().get_todo(todo_id)
                if todo is None:
                    return json.dumps({"status": "error", "message": "todo not found"}, ensure_ascii=False)
                title = todo["title"]
                if not prompt:
                    prompt = todo.get("description") or todo.get("source_excerpt") or todo["title"]
                if not attachments:
                    attachments = list(todo.get("attachments") or [])

            if not title:
                return json.dumps({"status": "error", "message": "title is required"}, ensure_ascii=False)

            orch = get_work_orchestrator()
            run_rec = orch.start_run(
                title=title,
                prompt=prompt or title,
                todo_id=todo_id,
                mode=(body.get("mode") or "maker_checker").strip(),
                maker_engine=(body.get("maker_engine") or "auto").strip(),
                checker_engine=(body.get("checker_engine") or "auto").strip(),
                maker_model=(body.get("maker_model") or "").strip(),
                checker_model=(body.get("checker_model") or "").strip(),
                attachments=attachments,
                background=bool(body.get("background", True)),
            )
            return json.dumps(
                {"status": "success", "run": _attach_preview_urls(run_rec)},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] WorkStart POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class WorkDeleteHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            rid = (body.get("id") or "").strip()
            if not rid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            deleted = get_work_store().delete_run(rid)
            return json.dumps({"status": "success", "deleted": deleted}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] WorkDelete POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

"""Personal Todo endpoints: /api/todos/*."""

import json
import uuid

import web

from agent.review.service import start_review_background_loop
from agent.todo.service import get_todo_store
from channel.web.core._common import _request_agent_id, _require_auth
from common.log import logger


def _read_json_body() -> dict:
    raw = web.data()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _build_dispatch_prompt(todo: dict) -> str:
    parts = [f"请帮我执行并交付以下待办任务：{todo['title']}"]
    if todo.get("description"):
        parts.append(f"任务说明：{todo['description']}")
    if todo.get("due_at"):
        parts.append(f"截止时间：{todo['due_at']}")
    if todo.get("source_excerpt"):
        parts.append(f"原始上下文：{todo['source_excerpt']}")
    attachments = todo.get("attachments") or []
    if attachments:
        parts.append("相关文件：" + ", ".join(str(a) for a in attachments))
    parts.append(
        "请直接动手完成，并在完成后给出清晰的结果摘要；如产出可视化报告、数据看板或文档，请保存为 HTML/Markdown 产物以便直接预览。"
    )
    return "\n".join(parts)


class TodosHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            start_review_background_loop()
            params = web.input(scope="today", limit="200")
            scope = (params.scope or "today").strip()
            try:
                limit = max(1, min(500, int(params.limit)))
            except (TypeError, ValueError):
                limit = 200
            store = get_todo_store()
            todos = store.list_todos(scope=scope, limit=limit)
            counts = store.counts()
            return json.dumps(
                {"status": "success", "todos": todos, "counts": counts},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] Todos GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            title = (body.get("title") or "").strip()
            if not title:
                return json.dumps(
                    {"status": "error", "message": "title is required"},
                    ensure_ascii=False,
                )
            store = get_todo_store()
            todo = store.create_todo(
                title,
                description=body.get("description") or "",
                status=body.get("status") or "today",
                priority=body.get("priority") or "p1",
                due_at=body.get("due_at") or None,
                remind_at=body.get("remind_at") or None,
                source_type=body.get("source_type") or "manual",
                source_ref=body.get("source_ref") or "",
                source_excerpt=body.get("source_excerpt") or "",
                attachments=body.get("attachments") if isinstance(body.get("attachments"), list) else [],
                agent_id=_request_agent_id(web.input(agent_id="")) or (body.get("agent_id") or ""),
            )
            return json.dumps(
                {"status": "success", "todo": todo, "counts": store.counts()},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] Todos POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class TodoUpdateHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            todo_id = (body.get("id") or "").strip()
            if not todo_id:
                return json.dumps(
                    {"status": "error", "message": "id is required"},
                    ensure_ascii=False,
                )
            allowed = {
                k: body[k]
                for k in (
                    "title", "description", "status", "priority",
                    "due_at", "remind_at", "attachments", "session_id", "agent_id",
                )
                if k in body
            }
            store = get_todo_store()
            updated = store.update_todo(todo_id, **allowed)
            if updated is None:
                return json.dumps(
                    {"status": "error", "message": "todo not found"},
                    ensure_ascii=False,
                )
            return json.dumps(
                {"status": "success", "todo": updated, "counts": store.counts()},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] TodoUpdate error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class TodoDeleteHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            todo_id = (body.get("id") or "").strip()
            if not todo_id:
                return json.dumps(
                    {"status": "error", "message": "id is required"},
                    ensure_ascii=False,
                )
            store = get_todo_store()
            deleted = store.delete_todo(todo_id)
            return json.dumps(
                {"status": "success", "deleted": deleted, "counts": store.counts()},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] TodoDelete error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class TodoDispatchHandler:
    """Prepare a dedicated session and structured prompt to hand a todo to an Agent."""

    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            todo_id = (body.get("id") or "").strip()
            if not todo_id:
                return json.dumps(
                    {"status": "error", "message": "id is required"},
                    ensure_ascii=False,
                )
            store = get_todo_store()
            todo = store.get_todo(todo_id)
            if todo is None:
                return json.dumps(
                    {"status": "error", "message": "todo not found"},
                    ensure_ascii=False,
                )
            session_id = todo.get("session_id") or f"todo_{uuid.uuid4().hex[:12]}"
            agent_id = (body.get("agent_id") or todo.get("agent_id") or "").strip()
            updated = store.update_todo(
                todo_id,
                status="in_progress",
                session_id=session_id,
                agent_id=agent_id,
            )
            prompt = _build_dispatch_prompt(updated or todo)
            return json.dumps(
                {
                    "status": "success",
                    "todo": updated or todo,
                    "session_id": session_id,
                    "agent_id": agent_id,
                    "prompt": prompt,
                    "counts": store.counts(),
                },
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] TodoDispatch error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class TodoRemindersHandler:
    """Poll due todo reminders; atomically marks returned items as reminded."""

    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            from agent.automation.service import get_automation_service, start_system_automation_loop

            start_system_automation_loop()
            if not get_automation_service().is_enabled("sys_ddl_reminder_scan"):
                return json.dumps({"status": "success", "reminders": []}, ensure_ascii=False)
            store = get_todo_store()
            due = store.claim_due_reminders(high_confidence_only=True)
            return json.dumps(
                {"status": "success", "reminders": due},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] TodoReminders error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

"""Bi-temporal Entity Memory Graph & Full-Source Dreaming endpoints."""

import json

import web

from agent.memory.dream_pipeline import (
    get_graph_store,
    run_full_source_dream,
    start_dream_background_loop,
)
from channel.web.core._common import _require_auth
from common.log import logger


class MemoryGraphHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            start_dream_background_loop()
            params = web.input(category="", q="", limit="80")
            cat = (params.category or "").strip() or None
            q = (params.q or "").strip()
            try:
                limit = max(1, min(200, int(params.limit)))
            except (TypeError, ValueError):
                limit = 80
            graph = get_graph_store()
            payload = graph.get_graph_payload(category=cat, query=q, limit=limit)
            return json.dumps({"status": "success", **payload}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryGraph GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class MemoryDreamRunHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            run_rec = run_full_source_dream()
            graph = get_graph_store()
            payload = graph.get_graph_payload()
            return json.dumps(
                {"status": "success", "dream_run": run_rec, **payload},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] MemoryDreamRun POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class MemoryEntityDetailHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(id="")
            eid = (params.id or "").strip()
            if not eid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            detail = get_graph_store().get_entity_detail(eid)
            if detail is None:
                return json.dumps({"status": "error", "message": "entity not found"}, ensure_ascii=False)
            return json.dumps({"status": "success", "entity": detail}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryEntityDetail error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class MemoryGraphQueryHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(q="", limit="10")
            q = (params.q or "").strip()
            try:
                limit = max(1, min(50, int(params.limit)))
            except (TypeError, ValueError):
                limit = 10
            facts = get_graph_store().query_facts(q, limit=limit)
            return json.dumps({"status": "success", "facts": facts}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryGraphQuery error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


def _read_json_body() -> dict:
    raw = web.data()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class MemoryEntityUpdateHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            eid = (body.get("id") or "").strip()
            if not eid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            allowed = {
                k: body[k]
                for k in ("name", "category", "summary", "aliases")
                if k in body
            }
            updated = get_graph_store().update_entity(eid, **allowed)
            if updated is None:
                return json.dumps({"status": "error", "message": "entity not found"}, ensure_ascii=False)
            return json.dumps({"status": "success", "entity": updated}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryEntityUpdate error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class MemoryEntityDeleteHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            eid = (body.get("id") or "").strip()
            if not eid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            deleted = get_graph_store().delete_entity(eid)
            return json.dumps({"status": "success", "deleted": deleted}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryEntityDelete error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class MemoryEntityMergeHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            src_id = (body.get("source_id") or "").strip()
            dst_id = (body.get("target_id") or "").strip()
            if not src_id or not dst_id:
                return json.dumps({"status": "error", "message": "source_id and target_id are required"}, ensure_ascii=False)
            merged = get_graph_store().merge_entities(src_id, dst_id)
            if merged is None:
                return json.dumps({"status": "error", "message": "entity not found"}, ensure_ascii=False)
            return json.dumps({"status": "success", "entity": merged}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] MemoryEntityMerge error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

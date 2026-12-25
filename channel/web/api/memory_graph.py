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

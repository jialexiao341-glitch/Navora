"""Passive Data Sources (Connectors) endpoints: /api/connectors/*."""

import json

import web

from agent.connectors.runner import (
    get_connector_runner,
    get_connector_store,
    start_connector_background_loop,
)
from channel.web.core._common import _require_auth
from common.log import logger


def _read_json_body() -> dict:
    raw = web.data()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class ConnectorsHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            start_connector_background_loop()
            store = get_connector_store()
            connectors = store.list_connectors(mask_secrets=True)
            stats = store.event_stats()
            return json.dumps(
                {"status": "success", "connectors": connectors, "stats": stats},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] Connectors GET error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            store = get_connector_store()
            created = store.create_connector(
                connector_type=body.get("connector_type") or "",
                name=body.get("name") or "",
                config=body.get("config") if isinstance(body.get("config"), dict) else {},
                enabled=bool(body.get("enabled", True)),
                sync_interval_minutes=int(body.get("sync_interval_minutes") or 30),
            )
            masked = store.get_connector(created["id"], mask_secrets=True)
            return json.dumps(
                {"status": "success", "connector": masked},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] Connectors POST error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class ConnectorUpdateHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            cid = (body.get("id") or "").strip()
            if not cid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            store = get_connector_store()
            allowed = {
                k: body[k]
                for k in ("name", "enabled", "sync_interval_minutes", "config")
                if k in body
            }
            updated = store.update_connector(cid, **allowed)
            if updated is None:
                return json.dumps({"status": "error", "message": "connector not found"}, ensure_ascii=False)
            masked = store.get_connector(cid, mask_secrets=True)
            return json.dumps({"status": "success", "connector": masked}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] ConnectorUpdate error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class ConnectorDeleteHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            cid = (body.get("id") or "").strip()
            if not cid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            store = get_connector_store()
            deleted = store.delete_connector(cid)
            return json.dumps({"status": "success", "deleted": deleted}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] ConnectorDelete error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class ConnectorSyncHandler:
    def POST(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            body = _read_json_body()
            cid = (body.get("id") or "").strip()
            if not cid:
                return json.dumps({"status": "error", "message": "id is required"}, ensure_ascii=False)
            runner = get_connector_runner()
            result = runner.sync_connector(cid)
            store = get_connector_store()
            return json.dumps(
                {
                    "status": "success",
                    "result": result,
                    "connector": store.get_connector(cid, mask_secrets=True),
                    "stats": store.event_stats(),
                },
                ensure_ascii=False,
            )
        except KeyError as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"[WebChannel] ConnectorSync error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


class ConnectorEventsHandler:
    def GET(self):
        _require_auth()
        web.header("Content-Type", "application/json; charset=utf-8")
        try:
            params = web.input(connector_id="", dream_status="", limit="30")
            cid = (params.connector_id or "").strip() or None
            dstatus = (params.dream_status or "").strip() or None
            try:
                limit = max(1, min(100, int(params.limit)))
            except (TypeError, ValueError):
                limit = 30
            store = get_connector_store()
            events = store.list_events(connector_id=cid, dream_status=dstatus, limit=limit)
            return json.dumps(
                {"status": "success", "events": events, "stats": store.event_stats()},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.error(f"[WebChannel] ConnectorEvents error: {e}")
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

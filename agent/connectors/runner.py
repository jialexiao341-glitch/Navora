"""Connector registry, incremental sync runner, and background polling loop."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from common.log import logger
from agent.connectors.base import BaseConnector
from agent.connectors.feishu_connector import FeishuConnector
from agent.connectors.github_connector import GitHubConnector
from agent.connectors.imap_connector import ImapEmailConnector
from agent.connectors.local_audio import LocalAudioConnector
from agent.connectors.local_folder import LocalFolderConnector
from agent.connectors.notion_connector import NotionConnector
from agent.connectors.store import ConnectorStore
from agent.todo.service import ingest_todos_from_summary, resolve_assistant_db_path

CONNECTOR_CLASSES: Dict[str, Type[BaseConnector]] = {
    LocalFolderConnector.connector_type: LocalFolderConnector,
    LocalAudioConnector.connector_type: LocalAudioConnector,
    GitHubConnector.connector_type: GitHubConnector,
    ImapEmailConnector.connector_type: ImapEmailConnector,
    NotionConnector.connector_type: NotionConnector,
    FeishuConnector.connector_type: FeishuConnector,
}

_lock = threading.Lock()
_store_instance: Optional[ConnectorStore] = None
_runner_instance: Optional["ConnectorRunner"] = None
_store_path: Optional[Path] = None
_bg_started = False


class ConnectorRunner:
    """Executes passive connector syncs and forwards high-signal events to Todo ingestion."""

    def __init__(self, store: ConnectorStore, workspace_dir: Optional[Path] = None):
        self.store = store
        self.workspace_dir = Path(workspace_dir) if workspace_dir else store.db_path.parent
        self._running_ids: set[str] = set()
        self._run_lock = threading.Lock()

    def build_connector(self, record: Dict[str, Any]) -> BaseConnector:
        ctype = record["connector_type"]
        cls = CONNECTOR_CLASSES.get(ctype)
        if cls is None:
            raise ValueError(f"unsupported connector_type: {ctype}")
        cfg = dict(record.get("config") or {})
        cfg["_workspace_dir"] = str(self.workspace_dir)
        return cls(cfg)

    def sync_connector(self, connector_id: str) -> Dict[str, Any]:
        record = self.store.get_connector(connector_id, mask_secrets=False)
        if record is None:
            raise KeyError(f"connector not found: {connector_id}")

        with self._run_lock:
            if connector_id in self._running_ids:
                return {"status": "busy", "connector_id": connector_id}
            self._running_ids.add(connector_id)

        try:
            connector = self.build_connector(record)
            result = connector.sync(record.get("cursor") or {})
            if result.error:
                self.store.record_sync_state(
                    connector_id,
                    status="error",
                    error=result.error,
                    ingested_count=0,
                )
                return {
                    "status": "error",
                    "connector_id": connector_id,
                    "error": result.error,
                    "ingested": 0,
                    "todos_created": 0,
                }

            ingested = 0
            todos_created = 0
            for draft in result.events:
                ev, is_new = self.store.ingest_event(connector_id, draft)
                if not is_new:
                    continue
                ingested += 1
                if ev.get("dream_status") == "pending":
                    ref_time = (
                        datetime.fromtimestamp(ev["occurred_at"])
                        if ev.get("occurred_at")
                        else None
                    )
                    combined = f"{ev.get('title', '')}\n{ev.get('content', '')}"
                    created = ingest_todos_from_summary(
                        combined,
                        workspace_dir=self.workspace_dir,
                        source_type=ev["source"],
                        source_ref=ev.get("url") or ev.get("source_id") or ev["id"],
                        reference_time=ref_time,
                    )
                    todos_created += len(created)

            self.store.record_sync_state(
                connector_id,
                cursor=result.next_cursor,
                status="ok",
                error="",
                ingested_count=ingested,
            )
            return {
                "status": "ok",
                "connector_id": connector_id,
                "scanned": result.scanned_count,
                "ingested": ingested,
                "todos_created": todos_created,
            }
        except Exception as e:
            logger.warning(f"[Connectors] Sync error for {connector_id}: {e}")
            self.store.record_sync_state(
                connector_id, status="error", error=str(e), ingested_count=0
            )
            return {
                "status": "error",
                "connector_id": connector_id,
                "error": str(e),
                "ingested": 0,
                "todos_created": 0,
            }
        finally:
            with self._run_lock:
                self._running_ids.discard(connector_id)

    def sync_due_connectors(self, now_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        now = float(now_ts if now_ts is not None else time.time())
        outcomes: List[Dict[str, Any]] = []
        for rec in self.store.list_connectors(mask_secrets=False):
            if not rec.get("enabled"):
                continue
            last_sync = rec.get("last_sync_at") or 0.0
            interval_sec = max(300, int(rec.get("sync_interval_minutes") or 30) * 60)
            if now - last_sync >= interval_sec:
                outcomes.append(self.sync_connector(rec["id"]))
        return outcomes


def get_connector_store(workspace_dir: Optional[Path] = None) -> ConnectorStore:
    global _store_instance, _runner_instance, _store_path
    target = resolve_assistant_db_path(workspace_dir).resolve()
    with _lock:
        if _store_instance is None or _store_path != target:
            _store_instance = ConnectorStore(target)
            _runner_instance = ConnectorRunner(_store_instance, workspace_dir=target.parent)
            _store_path = target
        return _store_instance


def get_connector_runner(workspace_dir: Optional[Path] = None) -> ConnectorRunner:
    get_connector_store(workspace_dir)
    assert _runner_instance is not None
    return _runner_instance


def reset_connectors() -> None:
    global _store_instance, _runner_instance, _store_path
    with _lock:
        _store_instance = None
        _runner_instance = None
        _store_path = None


def start_connector_background_loop() -> None:
    """Start a lightweight background daemon thread checking due connectors every 2 minutes."""
    global _bg_started
    with _lock:
        if _bg_started:
            return
        _bg_started = True

    def _loop() -> None:
        while True:
            try:
                runner = get_connector_runner()
                outcomes = runner.sync_due_connectors()
                if outcomes:
                    logger.info(f"[Connectors] Scheduled sync finished for {len(outcomes)} source(s)")
            except Exception as e:
                logger.warning(f"[Connectors] Background sync loop error: {e}")
            time.sleep(120)

    threading.Thread(target=_loop, daemon=True, name="navora-connectors-sync").start()

"""SQLite persistence for connector configs, sync cursors, and raw_events."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from agent.connectors.base import RawEventDraft
from agent.connectors.noise_filter import evaluate_noise

VALID_CONNECTOR_TYPES = ("local_folder", "local_audio", "github", "imap_email", "notion", "feishu")


class ConnectorStore:
    """Thread-safe SQLite store for connectors and ingested raw events."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS connector_configs (
                    id TEXT PRIMARY KEY,
                    connector_type TEXT NOT NULL,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    sync_interval_minutes INTEGER NOT NULL DEFAULT 30,
                    cursor_json TEXT NOT NULL DEFAULT '{}',
                    last_sync_at REAL,
                    last_status TEXT NOT NULL DEFAULT 'idle',
                    last_error TEXT NOT NULL DEFAULT '',
                    last_ingested_count INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS raw_events (
                    id TEXT PRIMARY KEY,
                    connector_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    event_type TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    content_hash TEXT NOT NULL DEFAULT '',
                    occurred_at REAL NOT NULL,
                    ingested_at REAL NOT NULL,
                    dream_status TEXT NOT NULL DEFAULT 'pending',
                    filter_reason TEXT NOT NULL DEFAULT '',
                    UNIQUE(source, source_id)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_raw_events_dream ON raw_events(dream_status, occurred_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_raw_events_connector ON raw_events(connector_id, ingested_at DESC)"
            )

    @staticmethod
    def _config_row_to_dict(row: sqlite3.Row, *, mask_secrets: bool = False) -> Dict[str, Any]:
        d = dict(row)
        d["enabled"] = bool(d.get("enabled", 1))
        for src, dst in (("config_json", "config"), ("cursor_json", "cursor")):
            try:
                val = json.loads(d.pop(src, "{}") or "{}")
                if not isinstance(val, dict):
                    val = {}
            except (TypeError, ValueError):
                val = {}
            d[dst] = val
        if mask_secrets:
            cfg = dict(d["config"])
            for secret_key in ("token", "password", "api_key", "app_secret"):
                if cfg.get(secret_key):
                    cfg[secret_key] = "••••••"
            d["config"] = cfg
        return d

    @staticmethod
    def _event_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            att = json.loads(d.pop("attachments_json", "[]") or "[]")
            if not isinstance(att, list):
                att = []
        except (TypeError, ValueError):
            att = []
        d["attachments"] = att
        return d

    def create_connector(
        self,
        connector_type: str,
        name: str,
        config: Dict[str, Any],
        *,
        enabled: bool = True,
        sync_interval_minutes: int = 30,
    ) -> Dict[str, Any]:
        ctype = (connector_type or "").strip()
        if ctype not in VALID_CONNECTOR_TYPES:
            raise ValueError(f"unsupported connector_type: {ctype}")
        clean_name = " ".join(str(name or "").split())[:100]
        if not clean_name:
            raise ValueError("name is required")
        interval = max(5, min(1440, int(sync_interval_minutes or 30)))
        cid = f"conn_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO connector_configs (
                    id, connector_type, name, enabled, config_json,
                    sync_interval_minutes, cursor_json, last_sync_at,
                    last_status, last_error, last_ingested_count,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, '{}', NULL, 'idle', '', 0, ?, ?)
                """,
                (
                    cid, ctype, clean_name, 1 if enabled else 0,
                    json.dumps(config or {}, ensure_ascii=False),
                    interval, now, now,
                ),
            )
            row = conn.execute("SELECT * FROM connector_configs WHERE id = ?", (cid,)).fetchone()
        return self._config_row_to_dict(row)

    def get_connector(self, connector_id: str, *, mask_secrets: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM connector_configs WHERE id = ?", (connector_id,)
            ).fetchone()
        return self._config_row_to_dict(row, mask_secrets=mask_secrets) if row else None

    def list_connectors(self, *, mask_secrets: bool = False) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM connector_configs ORDER BY created_at DESC"
            ).fetchall()
        return [self._config_row_to_dict(r, mask_secrets=mask_secrets) for r in rows]

    def update_connector(self, connector_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM connector_configs WHERE id = ?", (connector_id,)
            ).fetchone()
            if row is None:
                return None
            cur = self._config_row_to_dict(row, mask_secrets=False)
            sets: List[str] = []
            params: List[Any] = []
            if "name" in fields and fields["name"] is not None:
                clean = " ".join(str(fields["name"]).split())[:100]
                if not clean:
                    raise ValueError("name cannot be empty")
                sets.append("name = ?")
                params.append(clean)
            if "enabled" in fields and fields["enabled"] is not None:
                sets.append("enabled = ?")
                params.append(1 if fields["enabled"] else 0)
            if "sync_interval_minutes" in fields and fields["sync_interval_minutes"] is not None:
                sets.append("sync_interval_minutes = ?")
                params.append(max(5, min(1440, int(fields["sync_interval_minutes"]))))
            if "config" in fields and isinstance(fields["config"], dict):
                merged = dict(cur["config"])
                for k, v in fields["config"].items():
                    if k in ("token", "password", "api_key", "app_secret") and v == "••••••":
                        continue
                    merged[k] = v
                sets.append("config_json = ?")
                params.append(json.dumps(merged, ensure_ascii=False))
            if not sets:
                return cur
            sets.append("updated_at = ?")
            params.append(time.time())
            params.append(connector_id)
            conn.execute(f"UPDATE connector_configs SET {', '.join(sets)} WHERE id = ?", params)
            updated = conn.execute(
                "SELECT * FROM connector_configs WHERE id = ?", (connector_id,)
            ).fetchone()
        return self._config_row_to_dict(updated) if updated else None

    def delete_connector(self, connector_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM connector_configs WHERE id = ?", (connector_id,))
            return cur.rowcount > 0

    def record_sync_state(
        self,
        connector_id: str,
        *,
        cursor: Optional[Dict[str, Any]] = None,
        status: str = "ok",
        error: str = "",
        ingested_count: int = 0,
        now_ts: Optional[float] = None,
    ) -> None:
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock, self._connect() as conn:
            sets = [
                "last_sync_at = ?",
                "last_status = ?",
                "last_error = ?",
                "last_ingested_count = ?",
                "updated_at = ?",
            ]
            params: List[Any] = [ts, status, (error or "")[:500], int(ingested_count), ts]
            if cursor is not None:
                sets.append("cursor_json = ?")
                params.append(json.dumps(cursor, ensure_ascii=False))
            params.append(connector_id)
            conn.execute(
                f"UPDATE connector_configs SET {', '.join(sets)} WHERE id = ?",
                params,
            )

    def ingest_event(
        self,
        connector_id: str,
        draft: RawEventDraft,
        *,
        now_ts: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """Insert or update an event by ``(source, source_id)``.

        Returns ``(event_dict, is_new_or_changed)``.
        """
        ts = float(now_ts if now_ts is not None else time.time())
        occurred = float(draft.occurred_at or ts)
        chash = draft.content_hash()
        is_noise, reason = evaluate_noise(draft)
        dream_status = "ignored" if is_noise else "pending"
        attachments_json = json.dumps(list(draft.attachments or []), ensure_ascii=False)

        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM raw_events WHERE source = ? AND source_id = ?",
                (draft.source, draft.source_id),
            ).fetchone()
            if existing is not None:
                if existing["content_hash"] == chash:
                    return self._event_row_to_dict(existing), False
                conn.execute(
                    """
                    UPDATE raw_events
                    SET connector_id = ?, event_type = ?, author = ?, title = ?,
                        content = ?, url = ?, attachments_json = ?, content_hash = ?,
                        occurred_at = ?, ingested_at = ?, dream_status = ?, filter_reason = ?
                    WHERE id = ?
                    """,
                    (
                        connector_id, draft.event_type, draft.author, draft.title[:300],
                        draft.content[:12000], draft.url[:1000], attachments_json, chash,
                        occurred, ts, dream_status, reason, existing["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM raw_events WHERE id = ?", (existing["id"],)).fetchone()
                return self._event_row_to_dict(row), True

            ev_id = f"ev_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO raw_events (
                    id, connector_id, source, source_id, event_type, author,
                    title, content, url, attachments_json, content_hash,
                    occurred_at, ingested_at, dream_status, filter_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev_id, connector_id, draft.source, draft.source_id,
                    draft.event_type, draft.author[:200], draft.title[:300],
                    draft.content[:12000], draft.url[:1000], attachments_json,
                    chash, occurred, ts, dream_status, reason,
                ),
            )
            row = conn.execute("SELECT * FROM raw_events WHERE id = ?", (ev_id,)).fetchone()
        return self._event_row_to_dict(row), True

    def list_events(
        self,
        *,
        connector_id: Optional[str] = None,
        dream_status: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(300, int(limit)))
        clauses: List[str] = []
        params: List[Any] = []
        if connector_id:
            clauses.append("connector_id = ?")
            params.append(connector_id)
        if dream_status:
            clauses.append("dream_status = ?")
            params.append(dream_status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM raw_events {where} ORDER BY occurred_at DESC, ingested_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._event_row_to_dict(r) for r in rows]

    def event_stats(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT dream_status, COUNT(*) AS cnt FROM raw_events GROUP BY dream_status"
            ).fetchall()
        by_status = {r["dream_status"]: int(r["cnt"]) for r in rows}
        return {
            "pending": by_status.get("pending", 0),
            "processed": by_status.get("processed", 0),
            "ignored": by_status.get("ignored", 0),
            "total": sum(by_status.values()),
        }

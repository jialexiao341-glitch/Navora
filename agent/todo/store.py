"""SQLite-backed personal Todo store.

Stored in a dedicated local database (``assistant.db`` under the shared state
root) so Todo / Review writes never contend with memory vector rebuild locks.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

VALID_STATUSES = ("inbox", "today", "in_progress", "done", "snoozed", "dismissed")
VALID_PRIORITIES = ("p0", "p1", "p2", "p3")
_PRIORITY_ORDER_SQL = (
    "CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END"
)


def normalize_dedup_key(title: str) -> str:
    """Stable normalized key for deduplicating extracted todos."""
    cleaned = re.sub(r"[\s\-_•·\[\]()（）【】:,，。；;！!？?\"'`]+", "", (title or "").strip().lower())
    if not cleaned:
        return ""
    return hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:16]


def parse_iso_timestamp(value: Optional[str]) -> Optional[float]:
    """Parse an ISO-8601 datetime string (or date) into an epoch timestamp."""
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        return dt.timestamp()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.timestamp()
        except ValueError:
            continue
    return None


class TodoStore:
    """Thread-safe SQLite store for personal todos and reminders."""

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
                CREATE TABLE IF NOT EXISTS todos (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'today',
                    priority TEXT NOT NULL DEFAULT 'p1',
                    due_at TEXT,
                    due_ts REAL,
                    remind_at TEXT,
                    remind_ts REAL,
                    reminded_at REAL,
                    source_type TEXT NOT NULL DEFAULT 'manual',
                    source_ref TEXT NOT NULL DEFAULT '',
                    source_excerpt TEXT NOT NULL DEFAULT '',
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    session_id TEXT NOT NULL DEFAULT '',
                    agent_id TEXT NOT NULL DEFAULT '',
                    dedup_key TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    completed_at REAL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_todos_status_due ON todos(status, due_ts)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_todos_remind ON todos(remind_ts, reminded_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_todos_dedup ON todos(dedup_key)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            attachments = json.loads(d.pop("attachments_json", "[]") or "[]")
            if not isinstance(attachments, list):
                attachments = []
        except (TypeError, ValueError):
            attachments = []
        d["attachments"] = attachments
        return d

    def create_todo(
        self,
        title: str,
        *,
        description: str = "",
        status: str = "today",
        priority: str = "p1",
        due_at: Optional[str] = None,
        remind_at: Optional[str] = None,
        source_type: str = "manual",
        source_ref: str = "",
        source_excerpt: str = "",
        attachments: Optional[List[str]] = None,
        session_id: str = "",
        agent_id: str = "",
        dedup_key: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        title = " ".join(str(title or "").split())[:200]
        if not title:
            raise ValueError("title is required")
        status = status if status in VALID_STATUSES else "today"
        priority = priority if priority in VALID_PRIORITIES else "p1"
        due_ts = parse_iso_timestamp(due_at)
        remind_ts = parse_iso_timestamp(remind_at)
        if remind_ts is None and due_ts is not None and status not in ("done", "dismissed"):
            # Default reminder: 30 minutes before DDL (or right at DDL if already within 30m).
            remind_ts = due_ts - 1800
            remind_at = datetime.fromtimestamp(remind_ts).isoformat(timespec="minutes")

        ts = float(now_ts if now_ts is not None else time.time())
        todo_id = f"todo_{uuid.uuid4().hex[:12]}"
        key = dedup_key if dedup_key is not None else normalize_dedup_key(title)
        attachments_json = json.dumps(list(attachments or []), ensure_ascii=False)
        completed_at = ts if status == "done" else None

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO todos (
                    id, title, description, status, priority,
                    due_at, due_ts, remind_at, remind_ts, reminded_at,
                    source_type, source_ref, source_excerpt, attachments_json,
                    session_id, agent_id, dedup_key,
                    created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    todo_id, title, (description or "").strip(), status, priority,
                    due_at, due_ts, remind_at, remind_ts, None,
                    source_type or "manual", source_ref or "", (source_excerpt or "").strip(),
                    attachments_json, session_id or "", agent_id or "", key,
                    ts, ts, completed_at,
                ),
            )
            row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return self._row_to_dict(row)

    def upsert_extracted_todo(
        self,
        title: str,
        *,
        description: str = "",
        status: str = "inbox",
        priority: str = "p1",
        due_at: Optional[str] = None,
        remind_at: Optional[str] = None,
        source_type: str = "dreaming",
        source_ref: str = "",
        source_excerpt: str = "",
        attachments: Optional[List[str]] = None,
        agent_id: str = "",
        now_ts: Optional[float] = None,
    ) -> tuple[Dict[str, Any], bool]:
        """Insert a new extracted todo or enrich an existing open duplicate.

        Returns ``(todo_dict, created_flag)``.
        """
        key = normalize_dedup_key(title)
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock, self._connect() as conn:
            existing = None
            if key:
                existing = conn.execute(
                    """
                    SELECT * FROM todos
                    WHERE dedup_key = ? AND status NOT IN ('done', 'dismissed')
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (key,),
                ).fetchone()
            if existing is not None:
                cur = self._row_to_dict(existing)
                updates: Dict[str, Any] = {}
                if due_at and not cur.get("due_at"):
                    updates["due_at"] = due_at
                    if remind_at:
                        updates["remind_at"] = remind_at
                merged_att = list(cur.get("attachments") or [])
                for att in (attachments or []):
                    if att and att not in merged_att:
                        merged_att.append(att)
                if merged_att != (cur.get("attachments") or []):
                    updates["attachments"] = merged_att
                if updates:
                    updated = self.update_todo(cur["id"], now_ts=ts, **updates)
                    return updated or cur, False
                return cur, False

        created = self.create_todo(
            title,
            description=description,
            status=status,
            priority=priority,
            due_at=due_at,
            remind_at=remind_at,
            source_type=source_type,
            source_ref=source_ref,
            source_excerpt=source_excerpt,
            attachments=attachments,
            agent_id=agent_id,
            dedup_key=key,
            now_ts=ts,
        )
        return created, True

    def get_todo(self, todo_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def complete_by_session(self, session_id: str, *, now_ts: Optional[float] = None) -> int:
        """Mark in_progress todos bound to a dispatched chat session as done."""
        sid = (session_id or "").strip()
        if not sid:
            return 0
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE todos
                SET status = 'done', completed_at = ?, updated_at = ?
                WHERE session_id = ? AND status = 'in_progress'
                """,
                (ts, ts, sid),
            )
            return cur.rowcount

    def update_todo(
        self,
        todo_id: str,
        *,
        now_ts: Optional[float] = None,
        **fields: Any,
    ) -> Optional[Dict[str, Any]]:
        ts = float(now_ts if now_ts is not None else time.time())
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if row is None:
                return None
            cur = self._row_to_dict(row)

            sets: List[str] = []
            params: List[Any] = []

            if "title" in fields and fields["title"] is not None:
                new_title = " ".join(str(fields["title"]).split())[:200]
                if not new_title:
                    raise ValueError("title cannot be empty")
                sets.extend(["title = ?", "dedup_key = ?"])
                params.extend([new_title, normalize_dedup_key(new_title)])
            if "description" in fields and fields["description"] is not None:
                sets.append("description = ?")
                params.append(str(fields["description"]).strip())
            if "status" in fields and fields["status"] in VALID_STATUSES:
                new_status = fields["status"]
                sets.append("status = ?")
                params.append(new_status)
                if new_status == "done" and cur.get("status") != "done":
                    sets.append("completed_at = ?")
                    params.append(ts)
                elif new_status != "done" and cur.get("completed_at") is not None:
                    sets.append("completed_at = NULL")
            if "priority" in fields and fields["priority"] in VALID_PRIORITIES:
                sets.append("priority = ?")
                params.append(fields["priority"])
            if "due_at" in fields:
                due_at = fields["due_at"] or None
                due_ts = parse_iso_timestamp(due_at)
                sets.extend(["due_at = ?", "due_ts = ?"])
                params.extend([due_at, due_ts])
                if "remind_at" not in fields and due_ts is not None:
                    r_ts = due_ts - 1800
                    r_iso = datetime.fromtimestamp(r_ts).isoformat(timespec="minutes")
                    sets.extend(["remind_at = ?", "remind_ts = ?", "reminded_at = NULL"])
                    params.extend([r_iso, r_ts])
            if "remind_at" in fields:
                remind_at = fields["remind_at"] or None
                remind_ts = parse_iso_timestamp(remind_at)
                sets.extend(["remind_at = ?", "remind_ts = ?", "reminded_at = NULL"])
                params.extend([remind_at, remind_ts])
            if "attachments" in fields and isinstance(fields["attachments"], list):
                sets.append("attachments_json = ?")
                params.append(json.dumps(fields["attachments"], ensure_ascii=False))
            if "session_id" in fields:
                sets.append("session_id = ?")
                params.append(str(fields["session_id"] or ""))
            if "agent_id" in fields:
                sets.append("agent_id = ?")
                params.append(str(fields["agent_id"] or ""))

            if not sets:
                return cur

            sets.append("updated_at = ?")
            params.append(ts)
            params.append(todo_id)
            conn.execute(f"UPDATE todos SET {', '.join(sets)} WHERE id = ?", params)
            updated = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return self._row_to_dict(updated) if updated else None

    def delete_todo(self, todo_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            return cur.rowcount > 0

    def list_todos(
        self,
        *,
        scope: str = "today",
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """List todos filtered by view scope and sorted by priority then DDL."""
        where = ""
        params: List[Any] = []
        if scope == "today":
            where = "WHERE status IN ('today', 'in_progress')"
        elif scope == "inbox":
            where = "WHERE status = 'inbox'"
        elif scope == "done":
            where = "WHERE status = 'done'"
        elif scope == "open":
            where = "WHERE status IN ('today', 'in_progress', 'inbox', 'snoozed')"
        elif scope == "all":
            where = "WHERE status != 'dismissed'"
        else:
            where = "WHERE status = ?"
            params.append(scope)

        order = (
            f"ORDER BY CASE WHEN status = 'in_progress' THEN 0 ELSE 1 END, "
            f"{_PRIORITY_ORDER_SQL}, "
            f"CASE WHEN due_ts IS NULL THEN 1 ELSE 0 END, due_ts ASC, created_at DESC"
        )
        if scope == "done":
            order = "ORDER BY completed_at DESC, updated_at DESC"

        params.append(max(1, min(500, int(limit))))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM todos {where} {order} LIMIT ?",
                params,
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_todos_in_window(self, start_ts: float, end_ts: float) -> Dict[str, List[Dict[str, Any]]]:
        """Return todos completed, created, or still open within a time window."""
        with self._lock, self._connect() as conn:
            completed = conn.execute(
                """
                SELECT * FROM todos
                WHERE status = 'done' AND completed_at IS NOT NULL
                  AND completed_at >= ? AND completed_at <= ?
                ORDER BY completed_at DESC
                """,
                (start_ts, end_ts),
            ).fetchall()
            created = conn.execute(
                """
                SELECT * FROM todos
                WHERE created_at >= ? AND created_at <= ? AND status != 'dismissed'
                ORDER BY created_at DESC
                """,
                (start_ts, end_ts),
            ).fetchall()
            pending = conn.execute(
                f"""
                SELECT * FROM todos
                WHERE status IN ('today', 'in_progress', 'inbox')
                ORDER BY {_PRIORITY_ORDER_SQL},
                         CASE WHEN due_ts IS NULL THEN 1 ELSE 0 END,
                         due_ts ASC
                LIMIT 20
                """
            ).fetchall()
        return {
            "completed": [self._row_to_dict(r) for r in completed],
            "created": [self._row_to_dict(r) for r in created],
            "pending": [self._row_to_dict(r) for r in pending],
        }

    def counts(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM todos GROUP BY status"
            ).fetchall()
        by_status = {r["status"]: int(r["cnt"]) for r in rows}
        return {
            "today": by_status.get("today", 0) + by_status.get("in_progress", 0),
            "inbox": by_status.get("inbox", 0),
            "done": by_status.get("done", 0),
            "in_progress": by_status.get("in_progress", 0),
            "total_open": (
                by_status.get("today", 0)
                + by_status.get("in_progress", 0)
                + by_status.get("inbox", 0)
                + by_status.get("snoozed", 0)
            ),
        }

    def _due_reminders_where_clause(self, high_confidence_only: bool) -> str:
        if high_confidence_only:
            # L2 anti-fatigue rule: pop notifications for confirmed active todos or urgent P0 items;
            # low-confidence AI suggestions in 'inbox' stay silent until confirmed.
            return (
                "(status IN ('today', 'in_progress') OR (status = 'inbox' AND priority = 'p0'))"
            )
        return "status IN ('today', 'in_progress', 'inbox')"

    def peek_due_reminders(
        self,
        now_ts: Optional[float] = None,
        *,
        high_confidence_only: bool = True,
    ) -> List[Dict[str, Any]]:
        """Non-destructively list due reminders (used by L2 scanner metrics)."""
        ts = float(now_ts if now_ts is not None else time.time())
        status_clause = self._due_reminders_where_clause(high_confidence_only)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM todos
                WHERE {status_clause}
                  AND remind_ts IS NOT NULL
                  AND remind_ts <= ?
                  AND reminded_at IS NULL
                ORDER BY due_ts ASC, remind_ts ASC
                LIMIT 20
                """,
                (ts,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def claim_due_reminders(
        self,
        now_ts: Optional[float] = None,
        *,
        high_confidence_only: bool = True,
    ) -> List[Dict[str, Any]]:
        """Atomically claim todos whose reminder time has arrived and not yet fired."""
        ts = float(now_ts if now_ts is not None else time.time())
        status_clause = self._due_reminders_where_clause(high_confidence_only)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM todos
                WHERE {status_clause}
                  AND remind_ts IS NOT NULL
                  AND remind_ts <= ?
                  AND reminded_at IS NULL
                ORDER BY due_ts ASC, remind_ts ASC
                LIMIT 20
                """,
                (ts,),
            ).fetchall()
            if not rows:
                return []
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"UPDATE todos SET reminded_at = ?, updated_at = ? WHERE id IN ({placeholders})",
                [ts, ts, *ids],
            )
            claimed = [self._row_to_dict(r) for r in rows]
            for item in claimed:
                item["reminded_at"] = ts
            return claimed

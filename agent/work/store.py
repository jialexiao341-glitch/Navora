"""SQLite store for Work runs and parallel Maker/Checker workers."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


class WorkStore:
    """Thread-safe SQLite store for ``work_runs`` and ``work_workers``."""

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
                CREATE TABLE IF NOT EXISTS work_runs (
                    id TEXT PRIMARY KEY,
                    todo_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    prompt TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'maker_checker',
                    workspace_dir TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    artifact_paths_json TEXT NOT NULL DEFAULT '[]',
                    summary TEXT NOT NULL DEFAULT '',
                    verification_summary TEXT NOT NULL DEFAULT '',
                    started_at REAL,
                    finished_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS work_workers (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    progress_pct INTEGER NOT NULL DEFAULT 0,
                    progress_label TEXT NOT NULL DEFAULT '',
                    output_summary TEXT NOT NULL DEFAULT '',
                    log_text TEXT NOT NULL DEFAULT '',
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    thinking_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    started_at REAL,
                    finished_at REAL
                )
                """
            )
            existing_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(work_workers)").fetchall()
            }
            for col in (
                "input_tokens",
                "output_tokens",
                "thinking_tokens",
                "cache_read_tokens",
                "total_tokens",
            ):
                if col not in existing_cols:
                    conn.execute(f"ALTER TABLE work_workers ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_work_workers_run ON work_workers(run_id)"
            )

    @staticmethod
    def _aggregate_usage(workers: List[Dict[str, Any]]) -> Dict[str, Any]:
        in_t = sum(int(w.get("input_tokens") or 0) for w in workers)
        out_t = sum(int(w.get("output_tokens") or 0) for w in workers)
        think_t = sum(int(w.get("thinking_tokens") or 0) for w in workers)
        cache_t = sum(int(w.get("cache_read_tokens") or 0) for w in workers)
        tot_t = sum(int(w.get("total_tokens") or 0) for w in workers) or (in_t + out_t + think_t)
        denom = in_t + cache_t
        hit_rate = round((cache_t / denom) * 100.0, 1) if denom > 0 else 0.0
        return {
            "input_tokens": in_t,
            "output_tokens": out_t,
            "thinking_tokens": think_t,
            "cache_read_tokens": cache_t,
            "total_tokens": tot_t,
            "cache_hit_rate": hit_rate,
        }

    @classmethod
    def _run_row(cls, row: sqlite3.Row, workers: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        d = dict(row)
        try:
            paths = json.loads(d.pop("artifact_paths_json", "[]") or "[]")
            if not isinstance(paths, list):
                paths = []
        except (TypeError, ValueError):
            paths = []
        w_list = workers if workers is not None else []
        for w in w_list:
            in_t = int(w.get("input_tokens") or 0)
            cache_t = int(w.get("cache_read_tokens") or 0)
            denom = in_t + cache_t
            w["cache_hit_rate"] = round((cache_t / denom) * 100.0, 1) if denom > 0 else 0.0
        d["artifact_paths"] = paths
        d["workers"] = w_list
        d["usage"] = cls._aggregate_usage(w_list)
        return d

    def create_run(
        self,
        title: str,
        prompt: str,
        *,
        todo_id: str = "",
        mode: str = "maker_checker",
        workspace_dir: str = "",
    ) -> Dict[str, Any]:
        clean_title = " ".join(str(title or "").split())[:200]
        if not clean_title:
            raise ValueError("title is required")
        run_id = f"wrk_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO work_runs (
                    id, todo_id, title, prompt, mode, workspace_dir, status,
                    artifact_paths_json, summary, verification_summary,
                    started_at, finished_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', '[]', '', '', NULL, NULL, ?, ?)
                """,
                (run_id, todo_id or "", clean_title, prompt or "", mode, workspace_dir or "", now, now),
            )
            row = conn.execute("SELECT * FROM work_runs WHERE id = ?", (run_id,)).fetchone()
        return self._run_row(row, [])

    def add_worker(self, run_id: str, role: str, engine: str, progress_label: str = "") -> Dict[str, Any]:
        wid = f"wkr_{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO work_workers (
                    id, run_id, role, engine, status, progress_pct,
                    progress_label, output_summary, log_text, started_at, finished_at
                ) VALUES (?, ?, ?, ?, 'queued', 0, ?, '', '', NULL, NULL)
                """,
                (wid, run_id, role, engine, progress_label),
            )
            row = conn.execute("SELECT * FROM work_workers WHERE id = ?", (wid,)).fetchone()
        return dict(row)

    def update_worker(self, worker_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = (
            "status", "progress_pct", "progress_label",
            "output_summary", "log_text", "started_at", "finished_at",
            "input_tokens", "output_tokens", "thinking_tokens",
            "cache_read_tokens", "total_tokens",
        )
        sets: List[str] = []
        params: List[Any] = []
        for k in allowed:
            if k in fields:
                val = fields[k]
                if k == "progress_pct":
                    val = max(0, min(100, int(val)))
                sets.append(f"{k} = ?")
                params.append(val)
        if not sets:
            return None
        params.append(worker_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE work_workers SET {', '.join(sets)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM work_workers WHERE id = ?", (worker_id,)).fetchone()
        return dict(row) if row else None

    def update_run(self, run_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        sets: List[str] = []
        params: List[Any] = []
        for k in ("status", "summary", "verification_summary", "started_at", "finished_at", "workspace_dir"):
            if k in fields:
                sets.append(f"{k} = ?")
                params.append(fields[k])
        if "artifact_paths" in fields and isinstance(fields["artifact_paths"], list):
            sets.append("artifact_paths_json = ?")
            params.append(json.dumps(fields["artifact_paths"], ensure_ascii=False))
        if not sets:
            return self.get_run(run_id)
        sets.append("updated_at = ?")
        params.append(time.time())
        params.append(run_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE work_runs SET {', '.join(sets)} WHERE id = ?", params)
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM work_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            workers = [
                dict(w)
                for w in conn.execute(
                    "SELECT * FROM work_workers WHERE run_id = ? ORDER BY rowid ASC",
                    (run_id,),
                ).fetchall()
            ]
        return self._run_row(row, workers)

    def list_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        limit = max(1, min(100, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM work_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                workers = [
                    dict(w)
                    for w in conn.execute(
                        "SELECT * FROM work_workers WHERE run_id = ? ORDER BY rowid ASC",
                        (r["id"],),
                    ).fetchall()
                ]
                out.append(self._run_row(r, workers))
        return out

    def usage_summary(self) -> Dict[str, Any]:
        """Aggregate local token consumption & cache hit rate across all runs."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(DISTINCT run_id) AS runs_count,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens,
                    COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM work_workers
                """
            ).fetchone()
        in_t = int(row["input_tokens"] or 0)
        out_t = int(row["output_tokens"] or 0)
        think_t = int(row["thinking_tokens"] or 0)
        cache_t = int(row["cache_read_tokens"] or 0)
        tot_t = int(row["total_tokens"] or 0) or (in_t + out_t + think_t)
        denom = in_t + cache_t
        hit_rate = round((cache_t / denom) * 100.0, 1) if denom > 0 else 0.0
        return {
            "runs_count": int(row["runs_count"] or 0),
            "input_tokens": in_t,
            "output_tokens": out_t,
            "thinking_tokens": think_t,
            "cache_read_tokens": cache_t,
            "total_tokens": tot_t,
            "cache_hit_rate": hit_rate,
        }

    def usage_by_engine(self) -> Dict[str, Dict[str, Any]]:
        """Aggregate token consumption & cache hit rate grouped by engine."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    engine,
                    COUNT(*) AS calls,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens,
                    COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM work_workers
                GROUP BY engine
                """
            ).fetchall()

        def _empty() -> Dict[str, Any]:
            return {
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "cache_read_tokens": 0,
                "total_tokens": 0,
                "cache_hit_rate": 0.0,
            }

        out: Dict[str, Dict[str, Any]] = {
            "antigravity_cli": _empty(),
            "gemini_cli": _empty(),
            "internal": _empty(),
        }
        for r in rows:
            raw_eng = str(r["engine"] or "internal")
            if raw_eng.startswith("deepseek") or raw_eng == "internal":
                bucket = "internal"
            elif raw_eng.startswith("gemini_cli"):
                bucket = "gemini_cli"
            else:
                bucket = "antigravity_cli"
            cur = out.setdefault(bucket, _empty())
            cur["calls"] += int(r["calls"] or 0)
            cur["input_tokens"] += int(r["input_tokens"] or 0)
            cur["output_tokens"] += int(r["output_tokens"] or 0)
            cur["thinking_tokens"] += int(r["thinking_tokens"] or 0)
            cur["cache_read_tokens"] += int(r["cache_read_tokens"] or 0)
            cur["total_tokens"] += int(r["total_tokens"] or 0) or (
                int(r["input_tokens"] or 0)
                + int(r["output_tokens"] or 0)
                + int(r["thinking_tokens"] or 0)
            )
        for cur in out.values():
            denom = cur["input_tokens"] + cur["cache_read_tokens"]
            cur["cache_hit_rate"] = round((cur["cache_read_tokens"] / denom) * 100.0, 1) if denom > 0 else 0.0
        return out

    def recover_interrupted_runs(self) -> int:
        """Mark stale queued/running/verifying runs from previous server process as failed."""
        now = time.time()
        with self._lock, self._connect() as conn:
            stale = conn.execute(
                "SELECT id FROM work_runs WHERE status IN ('queued', 'running', 'verifying')"
            ).fetchall()
            if not stale:
                return 0
            ids = [r["id"] for r in stale]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"""
                UPDATE work_runs
                SET status = 'failed',
                    verification_summary = CASE
                        WHEN verification_summary = '' THEN '服务重启，执行已中断（可重新发起）'
                        ELSE verification_summary
                    END,
                    finished_at = ?,
                    updated_at = ?
                WHERE id IN ({placeholders})
                """,
                [now, now, *ids],
            )
            conn.execute(
                f"""
                UPDATE work_workers
                SET status = 'failed',
                    output_summary = CASE
                        WHEN output_summary = '' THEN '服务重启，任务已中断'
                        ELSE output_summary
                    END,
                    finished_at = ?
                WHERE run_id IN ({placeholders}) AND status IN ('queued', 'running')
                """,
                [now, *ids],
            )
            return len(ids)

    def delete_run(self, run_id: str) -> bool:
        """Delete a work run and its worker records."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM work_workers WHERE run_id = ?", (run_id,))
            cur = conn.execute("DELETE FROM work_runs WHERE id = ?", (run_id,))
            return cur.rowcount > 0

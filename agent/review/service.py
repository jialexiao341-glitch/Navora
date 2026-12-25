"""Automated Daily (22:00) & Weekly (Sunday) Review service.

Aggregates completed todos, open next steps, and daily memory highlights into
structured review cards stored in ``assistant.db``. Works fully offline without
requiring an LLM call, while keeping the output concise and actionable.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from common.log import logger
from agent.todo.service import get_todo_store, resolve_assistant_db_path

_service_lock = threading.Lock()
_service_instance: Optional["ReviewService"] = None
_service_path: Optional[Path] = None
_bg_loop_started = False


class ReviewService:
    """SQLite-backed daily and weekly review generator & store."""

    def __init__(self, db_path: str | Path, workspace_dir: Optional[Path] = None):
        self.db_path = Path(db_path)
        self.workspace_dir = Path(workspace_dir) if workspace_dir else self.db_path.parent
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
                CREATE TABLE IF NOT EXISTS reviews (
                    id TEXT PRIMARY KEY,
                    period_type TEXT NOT NULL,
                    period_key TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    date_range TEXT NOT NULL DEFAULT '',
                    progress_json TEXT NOT NULL DEFAULT '[]',
                    next_steps_json TEXT NOT NULL DEFAULT '[]',
                    summary_md TEXT NOT NULL DEFAULT '',
                    stats_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_reviews_type_created ON reviews(period_type, created_at DESC)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        for src, dst, default in (
            ("progress_json", "progress", []),
            ("next_steps_json", "next_steps", []),
            ("stats_json", "stats", {}),
        ):
            try:
                val = json.loads(d.pop(src, "") or json.dumps(default))
            except (TypeError, ValueError):
                val = default
            d[dst] = val
        return d

    @staticmethod
    def period_window(
        period_type: str, target: Optional[datetime] = None
    ) -> tuple[str, str, datetime, datetime]:
        now = target or datetime.now()
        if period_type == "weekly":
            iso_year, iso_week, _ = now.isocalendar()
            monday = (now - timedelta(days=now.weekday())).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            sunday = (monday + timedelta(days=6)).replace(
                hour=23, minute=59, second=59, microsecond=999999
            )
            period_key = f"{iso_year}-W{iso_week:02d}"
            date_range = f"{monday.strftime('%m月%d日')} 至 {sunday.strftime('%m月%d日')}"
            return period_key, date_range, monday, sunday

        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = now.replace(hour=23, minute=59, second=59, microsecond=999999)
        period_key = now.strftime("%Y-%m-%d")
        date_range = now.strftime("%m月%d日")
        return period_key, date_range, start, end

    def _read_memory_highlights(self, start: datetime, end: datetime, max_items: int = 6) -> List[str]:
        memory_dir = self.workspace_dir / "memory"
        if not memory_dir.is_dir():
            return []
        highlights: List[str] = []
        cursor = start.date()
        end_date = end.date()
        while cursor <= end_date:
            path = memory_dir / f"{cursor.strftime('%Y-%m-%d')}.md"
            if path.is_file():
                try:
                    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                        line = raw.strip()
                        if line.startswith("- ") and len(line) > 4:
                            item = line[2:].strip()
                            if item not in highlights:
                                highlights.append(item)
                                if len(highlights) >= max_items:
                                    return highlights
                except OSError:
                    pass
            cursor += timedelta(days=1)
        return highlights

    def generate_review(
        self,
        period_type: str = "daily",
        *,
        target_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Generate (or refresh) a daily or weekly review from local todos & memory."""
        ptype = "weekly" if period_type == "weekly" else "daily"
        period_key, date_range, start_dt, end_dt = self.period_window(ptype, target_time)

        todo_store = get_todo_store(self.workspace_dir)
        window = todo_store.list_todos_in_window(start_dt.timestamp(), end_dt.timestamp())
        completed = window["completed"]
        created = window["created"]
        pending = window["pending"]
        mem_highlights = self._read_memory_highlights(start_dt, end_dt)

        progress: List[str] = []
        for item in completed[:8]:
            progress.append(f"已完成：{item['title']}")
        for h in mem_highlights:
            if len(progress) >= 8:
                break
            progress.append(h)
        if not progress:
            progress.append("本周期暂无记录到已完成的待办或新增进展。")

        next_steps: List[str] = []
        for item in pending[:6]:
            due_suffix = f"（截止 {item['due_at']}）" if item.get("due_at") else ""
            next_steps.append(f"{item['title']}{due_suffix}")
        if not next_steps:
            next_steps.append("当前暂无积压待办，可专注推进下一阶段目标。")

        title = "今日复盘" if ptype == "daily" else "本周复盘"
        stats = {
            "completed_count": len(completed),
            "created_count": len(created),
            "pending_count": len(pending),
            "memory_highlights_count": len(mem_highlights),
        }

        summary_lines = [
            f"## {title}（{date_range}）",
            "",
            "### 进展",
            *[f"- {p}" for p in progress],
            "",
            "### 下一步",
            *[f"- {n}" for n in next_steps],
        ]
        summary_md = "\n".join(summary_lines)
        now_ts = time.time()

        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id, created_at FROM reviews WHERE period_key = ?",
                (period_key,),
            ).fetchone()
            if existing:
                review_id = existing["id"]
                conn.execute(
                    """
                    UPDATE reviews
                    SET title = ?, date_range = ?, progress_json = ?, next_steps_json = ?,
                        summary_md = ?, stats_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        title,
                        date_range,
                        json.dumps(progress, ensure_ascii=False),
                        json.dumps(next_steps, ensure_ascii=False),
                        summary_md,
                        json.dumps(stats, ensure_ascii=False),
                        now_ts,
                        review_id,
                    ),
                )
            else:
                review_id = f"rev_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO reviews (
                        id, period_type, period_key, title, date_range,
                        progress_json, next_steps_json, summary_md, stats_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        review_id,
                        ptype,
                        period_key,
                        title,
                        date_range,
                        json.dumps(progress, ensure_ascii=False),
                        json.dumps(next_steps, ensure_ascii=False),
                        summary_md,
                        json.dumps(stats, ensure_ascii=False),
                        now_ts,
                        now_ts,
                    ),
                )
            row = conn.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
        return self._row_to_dict(row)

    def has_review(self, period_key: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM reviews WHERE period_key = ? LIMIT 1",
                (period_key,),
            ).fetchone()
        return row is not None

    def list_reviews(
        self, *, period_type: Optional[str] = None, limit: int = 30
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(200, int(limit)))
        with self._lock, self._connect() as conn:
            if period_type in ("daily", "weekly"):
                rows = conn.execute(
                    """
                    SELECT * FROM reviews
                    WHERE period_type = ?
                    ORDER BY period_key DESC
                    LIMIT ?
                    """,
                    (period_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM reviews ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def maybe_run_scheduled_reviews(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Idempotently generate daily review after 22:00 and weekly review on Sunday after 22:00."""
        dt = now or datetime.now()
        if dt.hour < 22:
            return []
        generated: List[Dict[str, Any]] = []
        daily_key, _, _, _ = self.period_window("daily", dt)
        if not self.has_review(daily_key):
            generated.append(self.generate_review("daily", target_time=dt))
        if dt.weekday() == 6:  # Sunday
            weekly_key, _, _, _ = self.period_window("weekly", dt)
            if not self.has_review(weekly_key):
                generated.append(self.generate_review("weekly", target_time=dt))
        return generated


def get_review_service(workspace_dir: Optional[Path] = None) -> ReviewService:
    global _service_instance, _service_path
    db_path = resolve_assistant_db_path(workspace_dir).resolve()
    with _service_lock:
        if _service_instance is None or _service_path != db_path:
            _service_instance = ReviewService(db_path, workspace_dir=db_path.parent)
            _service_path = db_path
        return _service_instance


def reset_review_service() -> None:
    """Reset cached singleton (for tests)."""
    global _service_instance, _service_path
    with _service_lock:
        _service_instance = None
        _service_path = None


def start_review_background_loop() -> None:
    """Start a lightweight daemon thread that checks every 5 min for 22:00 daily/weekly reviews."""
    global _bg_loop_started
    with _service_lock:
        if _bg_loop_started:
            return
        _bg_loop_started = True

    def _loop() -> None:
        while True:
            try:
                svc = get_review_service()
                created = svc.maybe_run_scheduled_reviews()
                if created:
                    logger.info(
                        f"[Review] Auto-generated {len(created)} scheduled review(s): "
                        f"{[r['period_key'] for r in created]}"
                    )
            except Exception as e:
                logger.warning(f"[Review] Scheduled review check failed: {e}")
            time.sleep(300)

    threading.Thread(target=_loop, daemon=True, name="navora-review-scheduler").start()

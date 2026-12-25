"""System-level L1/L2 automation registry, unified background loop, and inbox delivery.

Consolidates the four built-in background loops (passive connectors sync,
full-source Dreaming, automated daily/weekly reviews, and DDL reminder scanning)
into a single SQLite-backed control plane surfaced under ``/scheduler``.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from common.log import logger
from agent.todo.service import resolve_assistant_db_path

_TIME_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

SYSTEM_AUTOMATION_DEFAULTS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "sys_connectors_sync",
        "name": "多源被动采集同步",
        "description": "后台静默增量同步本地文档、录音、GitHub、IMAP 邮箱、Notion 与飞书数据源",
        "tier": "L1",
        "schedule_kind": "interval",
        "enabled": True,
        "interval_minutes": 30,
        "trigger_time": "",
        "min_interval_minutes": 5,
        "max_interval_minutes": 1440,
    },
    {
        "id": "sys_full_source_dreaming",
        "name": "全源 Dreaming 记忆整理",
        "description": "定期消费新增事件与每日记忆，更新双时态人物/项目图谱并提取隐含待办",
        "tier": "L1",
        "schedule_kind": "interval",
        "enabled": True,
        "interval_minutes": 120,
        "trigger_time": "",
        "min_interval_minutes": 15,
        "max_interval_minutes": 1440,
    },
    {
        "id": "sys_auto_review",
        "name": "自动复盘（日报 / 周日周报）",
        "description": "每晚按设定时间生成今日复盘，每周日同步汇总本周进展与下一步",
        "tier": "L1",
        "schedule_kind": "daily_time",
        "enabled": True,
        "interval_minutes": 1440,
        "trigger_time": "22:00",
        "min_interval_minutes": 60,
        "max_interval_minutes": 1440,
    },
    {
        "id": "sys_ddl_reminder_scan",
        "name": "DDL 主动提醒巡检",
        "description": "L2 分级触达：高确定性到期提醒弹窗通知，低确定性建议静默归入待确认",
        "tier": "L2",
        "schedule_kind": "interval",
        "enabled": True,
        "interval_minutes": 1,
        "trigger_time": "",
        "min_interval_minutes": 1,
        "max_interval_minutes": 60,
    },
)

_DEFAULT_MAP: Dict[str, Dict[str, Any]] = {
    item["id"]: item for item in SYSTEM_AUTOMATION_DEFAULTS
}

_service_lock = threading.Lock()
_service_instance: Optional["SystemAutomationService"] = None
_service_path: Optional[Path] = None
_loop_started = False


def parse_trigger_time(value: str, default: Tuple[int, int] = (22, 0)) -> Tuple[int, int]:
    """Parse ``HH:MM`` into (hour, minute); raises ValueError when invalid if non-empty."""
    raw = (value or "").strip()
    if not raw:
        return default
    m = _TIME_HHMM_RE.match(raw)
    if not m:
        raise ValueError(f"invalid trigger_time (expected HH:MM): {value}")
    return int(m.group(1)), int(m.group(2))


def compute_next_daily_ts(trigger_time: str, *, now: Optional[datetime] = None, after_run: bool = False) -> float:
    """Compute the next local timestamp for a daily ``HH:MM`` trigger."""
    dt = now or datetime.now()
    hour, minute = parse_trigger_time(trigger_time)
    candidate = dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if after_run or candidate <= dt:
        candidate = candidate + timedelta(days=1)
    return candidate.timestamp()


class SystemAutomationService:
    """SQLite-persisted registry and executor for built-in L1/L2 automations."""

    def __init__(
        self,
        db_path: str | Path,
        workspace_dir: Optional[Path] = None,
        inbox_deliverer: Optional[Callable[[Dict[str, Any]], bool]] = None,
    ):
        self.db_path = Path(db_path)
        self.workspace_dir = Path(workspace_dir) if workspace_dir else self.db_path.parent
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._running_lock = threading.Lock()
        self._running_ids: set[str] = set()
        self._inbox_deliverer = inbox_deliverer
        self._init_schema()
        self._seed_defaults()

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
                CREATE TABLE IF NOT EXISTS system_automations (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    tier TEXT NOT NULL DEFAULT 'L1',
                    schedule_kind TEXT NOT NULL DEFAULT 'interval',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    interval_minutes INTEGER NOT NULL DEFAULT 30,
                    trigger_time TEXT NOT NULL DEFAULT '',
                    last_run_at REAL,
                    next_run_at REAL,
                    last_status TEXT NOT NULL DEFAULT 'idle',
                    last_summary TEXT NOT NULL DEFAULT '',
                    last_error TEXT NOT NULL DEFAULT '',
                    run_count INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )

    def _seed_defaults(self) -> None:
        now_ts = time.time()
        now_dt = datetime.fromtimestamp(now_ts)
        with self._lock, self._connect() as conn:
            for item in SYSTEM_AUTOMATION_DEFAULTS:
                row = conn.execute(
                    "SELECT id FROM system_automations WHERE id = ?",
                    (item["id"],),
                ).fetchone()
                if row is not None:
                    continue
                if item["schedule_kind"] == "daily_time":
                    next_ts = compute_next_daily_ts(item["trigger_time"], now=now_dt)
                else:
                    # Stagger initial automatic tick slightly after startup so boot stays snappy
                    next_ts = now_ts + min(int(item["interval_minutes"]) * 60, 60)
                conn.execute(
                    """
                    INSERT INTO system_automations (
                        id, name, description, tier, schedule_kind,
                        enabled, interval_minutes, trigger_time,
                        last_run_at, next_run_at, last_status,
                        last_summary, last_error, run_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 'idle', '', '', 0, ?)
                    """,
                    (
                        item["id"],
                        item["name"],
                        item["description"],
                        item["tier"],
                        item["schedule_kind"],
                        1 if item["enabled"] else 0,
                        int(item["interval_minutes"]),
                        item["trigger_time"],
                        next_ts,
                        now_ts,
                    ),
                )

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["enabled"] = bool(d.get("enabled"))
        meta = _DEFAULT_MAP.get(d["id"], {})
        d["min_interval_minutes"] = meta.get("min_interval_minutes", 1)
        d["max_interval_minutes"] = meta.get("max_interval_minutes", 1440)
        with self._running_lock:
            d["running"] = d["id"] in self._running_ids
        return d

    def list_automations(self) -> List[Dict[str, Any]]:
        order = {item["id"]: idx for idx, item in enumerate(SYSTEM_AUTOMATION_DEFAULTS)}
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM system_automations").fetchall()
        items = [self._row_to_dict(r) for r in rows]
        items.sort(key=lambda x: order.get(x["id"], 99))
        return items

    def get_automation(self, automation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM system_automations WHERE id = ?",
                (automation_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def is_enabled(self, automation_id: str) -> bool:
        item = self.get_automation(automation_id)
        return bool(item and item.get("enabled"))

    def update_automation(
        self,
        automation_id: str,
        *,
        enabled: Optional[bool] = None,
        interval_minutes: Optional[int] = None,
        trigger_time: Optional[str] = None,
        now_ts: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        cur = self.get_automation(automation_id)
        if cur is None:
            return None
        meta = _DEFAULT_MAP.get(automation_id, {})
        ts = float(now_ts if now_ts is not None else time.time())
        dt = datetime.fromtimestamp(ts)

        new_enabled = cur["enabled"] if enabled is None else bool(enabled)
        new_interval = cur["interval_minutes"]
        new_trigger = cur["trigger_time"]
        next_run_at = cur["next_run_at"]

        if interval_minutes is not None and cur["schedule_kind"] == "interval":
            min_m = int(meta.get("min_interval_minutes", 1))
            max_m = int(meta.get("max_interval_minutes", 1440))
            val = int(interval_minutes)
            if val < min_m or val > max_m:
                raise ValueError(f"interval_minutes must be between {min_m} and {max_m}")
            new_interval = val
            next_run_at = ts + new_interval * 60

        if trigger_time is not None and cur["schedule_kind"] == "daily_time":
            h, m = parse_trigger_time(trigger_time)
            new_trigger = f"{h:02d}:{m:02d}"
            next_run_at = compute_next_daily_ts(new_trigger, now=dt)

        if not cur["enabled"] and new_enabled:
            if cur["schedule_kind"] == "daily_time":
                next_run_at = compute_next_daily_ts(new_trigger or "22:00", now=dt)
            else:
                next_run_at = ts + new_interval * 60

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE system_automations
                SET enabled = ?, interval_minutes = ?, trigger_time = ?,
                    next_run_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    1 if new_enabled else 0,
                    new_interval,
                    new_trigger,
                    next_run_at,
                    ts,
                    automation_id,
                ),
            )
        return self.get_automation(automation_id)

    def _deliver_to_inbox(
        self,
        *,
        automation_id: str,
        task_name: str,
        action_type: str,
        preview: str,
        full_markdown: str,
        trigger: str,
    ) -> bool:
        """Write a silent automation digest into the scheduler runs ledger (surfaced in /inbox)."""
        payload = {
            "automation_id": automation_id,
            "task_name": task_name,
            "action_type": action_type,
            "preview": (preview or "").strip()[:240],
            "full_markdown": (full_markdown or preview or "").strip(),
            "trigger": trigger,
        }
        if not payload["preview"]:
            return False
        if self._inbox_deliverer is not None:
            try:
                return bool(self._inbox_deliverer(payload))
            except Exception as e:
                logger.debug(f"[Automation] Custom inbox deliverer failed: {e}")
                return False
        try:
            from agent.memory import get_conversation_store

            store = get_conversation_store()
            if store is None:
                return False
            run_id = f"sys_{uuid.uuid4().hex[:12]}"
            extras = {
                "task_name": payload["task_name"],
                "action_type": payload["action_type"],
                "channel_type": "system",
                "instance_id": "",
                "trigger": payload["trigger"],
                "output_preview": payload["preview"],
                "delivered_output": payload["full_markdown"],
                "system_automation": True,
                "inbox_read": False,
            }
            created = store.create_run(
                run_id,
                agent_id="",
                task_id=automation_id,
                task_source="scheduler",
                status="running",
                extras=extras,
            )
            if not created:
                return False
            store.finish_run(run_id, status="done", extras=extras)
            return True
        except Exception as e:
            logger.debug(f"[Automation] Failed to deliver inbox item for {automation_id}: {e}")
            return False

    def _execute_connectors_sync(self, *, trigger: str, now_ts: float) -> Tuple[str, Optional[Dict[str, str]]]:
        from agent.connectors.runner import get_connector_runner, get_connector_store

        store = get_connector_store(self.workspace_dir)
        runner = get_connector_runner(self.workspace_dir)
        if trigger == "manual":
            outcomes = [
                runner.sync_connector(rec["id"])
                for rec in store.list_connectors(mask_secrets=False)
                if rec.get("enabled")
            ]
        else:
            outcomes = runner.sync_due_connectors(now_ts=now_ts)

        if not outcomes:
            return "暂无需要同步的已启用数据源", None

        ok_count = sum(1 for o in outcomes if o.get("status") == "ok")
        err_count = sum(1 for o in outcomes if o.get("status") == "error")
        ingested = sum(int(o.get("ingested") or 0) for o in outcomes)
        todos_created = sum(int(o.get("todos_created") or 0) for o in outcomes)

        summary = f"同步 {len(outcomes)} 个数据源（成功 {ok_count}，失败 {err_count}），新增事件 {ingested} 条，提取待办 {todos_created} 条"
        if ingested > 0 or todos_created > 0:
            lines = [
                f"## 多源被动采集同步摘要",
                "",
                f"- 本轮检查数据源：**{len(outcomes)}** 个（成功 {ok_count}，失败 {err_count}）",
                f"- 新增有效事件：**{ingested}** 条",
                f"- 自动提取待办：**{todos_created}** 条",
            ]
            return summary, {
                "task_name": "多源被动采集同步",
                "action_type": "system_connectors",
                "preview": summary,
                "full_markdown": "\n".join(lines),
            }
        return summary, None

    def _execute_dreaming(self, *, trigger: str, now_ts: float) -> Tuple[str, Optional[Dict[str, str]]]:
        from agent.memory.dream_pipeline import run_full_source_dream

        rec = run_full_source_dream(workspace_dir=self.workspace_dir)
        events_count = int(rec.get("events_count") or 0)
        nodes_updated = int(rec.get("nodes_updated") or 0)
        relations_updated = int(rec.get("relations_updated") or 0)
        todos_created = int(rec.get("todos_created") or 0)
        digest = (rec.get("digest_text") or "").strip()
        summary = (
            f"整理 {events_count} 条记录 · 更新 {nodes_updated} 个节点 / {relations_updated} 条关系"
            + (f" · 新待办 {todos_created} 条" if todos_created else "")
        )
        if events_count > 0 or nodes_updated > 0 or todos_created > 0 or trigger == "manual":
            lines = [
                "## 全源 Dreaming 整理报告",
                "",
                f"- 统计：{summary}",
                f"- 本轮摘要：{digest or '无新增变化'}",
            ]
            return summary, {
                "task_name": "全源 Dreaming 记忆整理",
                "action_type": "system_dreaming",
                "preview": digest or summary,
                "full_markdown": "\n".join(lines),
            }
        return summary, None

    def _execute_auto_review(
        self, *, trigger: str, now_ts: float, trigger_time: str
    ) -> Tuple[str, Optional[Dict[str, str]]]:
        from agent.review.service import get_review_service

        svc = get_review_service(self.workspace_dir)
        dt = datetime.fromtimestamp(now_ts)
        hour, minute = parse_trigger_time(trigger_time or "22:00")
        if trigger == "manual":
            generated = [svc.generate_review("daily", target_time=dt)]
            if dt.weekday() == 6:
                generated.append(svc.generate_review("weekly", target_time=dt))
        else:
            generated = svc.maybe_run_scheduled_reviews(
                now=dt, trigger_hour=hour, trigger_minute=minute
            )
        if not generated:
            return f"今日复盘已最新或未到触发时间（{hour:02d}:{minute:02d}）", None

        titles = " / ".join(r.get("title") or r.get("period_key") or "复盘" for r in generated)
        latest = generated[-1]
        summary = f"已生成 {titles}"
        full_md = "\n\n---\n\n".join(r.get("summary_md") or "" for r in generated if r.get("summary_md"))
        first_progress = (latest.get("progress") or [""])[0]
        preview = f"{titles}：{first_progress}" if first_progress else summary
        return summary, {
            "task_name": titles,
            "action_type": "system_review",
            "preview": preview,
            "full_markdown": full_md or summary,
        }

    def _execute_ddl_scan(self, *, trigger: str, now_ts: float) -> Tuple[str, Optional[Dict[str, str]]]:
        from agent.todo.service import get_todo_store

        store = get_todo_store(self.workspace_dir)
        due_high = store.peek_due_reminders(now_ts=now_ts, high_confidence_only=True)
        due_low = store.peek_due_reminders(now_ts=now_ts, high_confidence_only=False)
        silent_count = max(0, len(due_low) - len(due_high))
        if due_high:
            summary = f"待触发高确定性 DDL 提醒 {len(due_high)} 条" + (
                f"（另有 {silent_count} 条低确定性静默留待确认）" if silent_count else ""
            )
        elif silent_count:
            summary = f"无高确定性到期提醒（{silent_count} 条低确定性建议静默留待确认）"
        else:
            summary = "巡检正常，当前无到期 DDL 提醒"
        # High-frequency scan stays silent in inbox to prevent alert fatigue
        return summary, None

    def run_automation(
        self,
        automation_id: str,
        *,
        trigger: str = "manual",
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        item = self.get_automation(automation_id)
        if item is None:
            raise KeyError(f"unknown system automation: {automation_id}")

        with self._running_lock:
            if automation_id in self._running_ids:
                return {"status": "busy", "automation": item}
            self._running_ids.add(automation_id)

        ts = float(now_ts if now_ts is not None else time.time())
        dt = datetime.fromtimestamp(ts)
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE system_automations SET last_status = 'running', updated_at = ? WHERE id = ?",
                (ts, automation_id),
            )

        inbox_delivered = False
        try:
            if automation_id == "sys_connectors_sync":
                summary, inbox_item = self._execute_connectors_sync(trigger=trigger, now_ts=ts)
            elif automation_id == "sys_full_source_dreaming":
                summary, inbox_item = self._execute_dreaming(trigger=trigger, now_ts=ts)
            elif automation_id == "sys_auto_review":
                summary, inbox_item = self._execute_auto_review(
                    trigger=trigger, now_ts=ts, trigger_time=item.get("trigger_time") or "22:00"
                )
            elif automation_id == "sys_ddl_reminder_scan":
                summary, inbox_item = self._execute_ddl_scan(trigger=trigger, now_ts=ts)
            else:
                raise KeyError(f"unsupported system automation: {automation_id}")

            if inbox_item:
                inbox_delivered = self._deliver_to_inbox(
                    automation_id=automation_id,
                    task_name=inbox_item["task_name"],
                    action_type=inbox_item["action_type"],
                    preview=inbox_item["preview"],
                    full_markdown=inbox_item["full_markdown"],
                    trigger=trigger,
                )

            finished_ts = time.time() if now_ts is None else ts
            finished_dt = datetime.fromtimestamp(finished_ts)
            if item["schedule_kind"] == "daily_time":
                next_ts = compute_next_daily_ts(
                    item.get("trigger_time") or "22:00",
                    now=finished_dt,
                    after_run=(trigger == "scheduled"),
                )
            else:
                next_ts = finished_ts + int(item.get("interval_minutes") or 30) * 60

            with self._lock, self._connect() as conn:
                conn.execute(
                    """
                    UPDATE system_automations
                    SET last_run_at = ?, next_run_at = ?, last_status = 'ok',
                        last_summary = ?, last_error = '', run_count = run_count + 1,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (finished_ts, next_ts, summary, finished_ts, automation_id),
                )
            updated = self.get_automation(automation_id)
            return {
                "status": "ok",
                "summary": summary,
                "inbox_delivered": inbox_delivered,
                "automation": updated,
            }
        except Exception as e:
            err = str(e)
            logger.warning(f"[Automation] System automation '{automation_id}' failed: {err}")
            finished_ts = time.time() if now_ts is None else ts
            next_ts = finished_ts + max(60, int(item.get("interval_minutes") or 30) * 60)
            with self._lock, self._connect() as conn:
                conn.execute(
                    """
                    UPDATE system_automations
                    SET last_run_at = ?, next_run_at = ?, last_status = 'error',
                        last_error = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (finished_ts, next_ts, err[:400], finished_ts, automation_id),
                )
            updated = self.get_automation(automation_id)
            return {
                "status": "error",
                "error": err,
                "inbox_delivered": False,
                "automation": updated,
            }
        finally:
            with self._running_lock:
                self._running_ids.discard(automation_id)

    def tick_due_automations(self, now_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        """Run every enabled system automation whose ``next_run_at`` is due."""
        ts = float(now_ts if now_ts is not None else time.time())
        results: List[Dict[str, Any]] = []
        for item in self.list_automations():
            if not item.get("enabled"):
                continue
            next_at = item.get("next_run_at")
            if next_at is not None and float(next_at) > ts:
                continue
            results.append(self.run_automation(item["id"], trigger="scheduled", now_ts=ts))
        return results


def get_automation_service(workspace_dir: Optional[Path] = None) -> SystemAutomationService:
    global _service_instance, _service_path
    db_path = resolve_assistant_db_path(workspace_dir).resolve()
    with _service_lock:
        if _service_instance is None or _service_path != db_path:
            _service_instance = SystemAutomationService(db_path, workspace_dir=db_path.parent)
            _service_path = db_path
        return _service_instance


def reset_automation_service() -> None:
    """Reset cached singleton (for tests)."""
    global _service_instance, _service_path, _loop_started
    with _service_lock:
        _service_instance = None
        _service_path = None
        _loop_started = False


def start_system_automation_loop(poll_seconds: int = 30) -> None:
    """Start the single unified background daemon loop for all L1/L2 system automations."""
    global _loop_started
    with _service_lock:
        if _loop_started:
            return
        _loop_started = True

    # Ensure table and defaults are initialized eagerly at startup
    try:
        get_automation_service()
    except Exception as e:
        logger.warning(f"[Automation] Eager initialization warning: {e}")

    def _loop() -> None:
        logger.info("[Automation] Unified L1/L2 system automation loop started")
        while True:
            try:
                svc = get_automation_service()
                svc.tick_due_automations()
            except Exception as e:
                logger.warning(f"[Automation] Background tick error: {e}")
            time.sleep(max(10, int(poll_seconds)))

    threading.Thread(target=_loop, daemon=True, name="navora-system-automation").start()

"""High-level Todo service singleton and memory-hook ingestion."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from common.log import logger
from agent.todo.extractor import extract_todos_from_text
from agent.todo.store import TodoStore

_store_lock = threading.Lock()
_store_instance: Optional[TodoStore] = None
_store_path: Optional[Path] = None


def resolve_assistant_db_path(workspace_dir: Optional[Path] = None) -> Path:
    """Single SQLite path shared by Todo and Review stores."""
    if workspace_dir is not None:
        return Path(workspace_dir) / "assistant.db"
    from common import state_dir
    return state_dir.shared_root() / "assistant.db"


def get_todo_store(workspace_dir: Optional[Path] = None) -> TodoStore:
    global _store_instance, _store_path
    target = resolve_assistant_db_path(workspace_dir).resolve()
    with _store_lock:
        if _store_instance is None or _store_path != target:
            _store_instance = TodoStore(target)
            _store_path = target
        return _store_instance


def reset_todo_store() -> None:
    """Reset cached singleton (for tests)."""
    global _store_instance, _store_path
    with _store_lock:
        _store_instance = None
        _store_path = None


def ingest_todos_from_summary(
    text: str,
    *,
    workspace_dir: Optional[Path] = None,
    source_type: str = "dreaming",
    source_ref: str = "",
    agent_id: str = "",
    reference_time: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Extract and upsert todos from a daily summary or Deep Dream output.

    Best-effort: errors are logged and swallowed so memory summarization never
    fails because of todo ingestion.
    """
    if not text or not text.strip():
        return []
    try:
        candidates = extract_todos_from_text(
            text,
            reference_time=reference_time,
            source_type=source_type,
            source_ref=source_ref,
        )
        if not candidates:
            return []
        store = get_todo_store(workspace_dir)
        created_items: List[Dict[str, Any]] = []
        for item in candidates:
            todo, created = store.upsert_extracted_todo(
                item["title"],
                description=item.get("description", ""),
                status=item.get("status", "inbox"),
                priority=item.get("priority", "p1"),
                due_at=item.get("due_at"),
                source_type=item.get("source_type", source_type),
                source_ref=item.get("source_ref", source_ref),
                source_excerpt=item.get("source_excerpt", ""),
                attachments=item.get("attachments") or [],
                agent_id=agent_id,
            )
            if created:
                created_items.append(todo)
        if created_items:
            logger.info(
                f"[Todo] Extracted {len(created_items)} new todo(s) from {source_type}"
            )
        return created_items
    except Exception as e:
        logger.warning(f"[Todo] Failed to ingest todos from {source_type}: {e}")
        return []

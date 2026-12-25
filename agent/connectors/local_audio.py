"""Local audio folder passive connector & Audio Ideas SQLite store (P2 Sprint 5)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from agent.connectors.base import BaseConnector, RawEventDraft, SyncResult
from agent.todo.service import resolve_assistant_db_path
from voice.multimodal_audio import AUDIO_EXTENSIONS, AudioAnalysisResult, analyze_audio

_lock = threading.Lock()
_idea_store: Optional["AudioIdeaStore"] = None
_idea_path: Optional[Path] = None


class AudioIdeaStore:
    """Persists analyzed voice memos, speaker segments, waveform peaks & project links."""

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
                CREATE TABLE IF NOT EXISTS audio_ideas (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    idea_summary TEXT NOT NULL DEFAULT '',
                    tone_tag TEXT NOT NULL DEFAULT 'neutral',
                    provider TEXT NOT NULL DEFAULT 'local_fallback',
                    matched_project_id TEXT NOT NULL DEFAULT '',
                    matched_project_name TEXT NOT NULL DEFAULT '',
                    segments_json TEXT NOT NULL DEFAULT '[]',
                    waveform_json TEXT NOT NULL DEFAULT '[]',
                    highlight_ms INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audio_ideas_created ON audio_ideas(created_at DESC)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        for src, dst in (("segments_json", "segments"), ("waveform_json", "waveform")):
            try:
                val = json.loads(d.pop(src, "[]") or "[]")
                if not isinstance(val, list):
                    val = []
            except (TypeError, ValueError):
                val = []
            d[dst] = val
        return d

    def save_analysis(
        self,
        res: AudioAnalysisResult,
        *,
        workspace_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Link the extracted idea to the closest existing project entity and persist."""
        from agent.memory.dream_pipeline import get_graph_store
        graph = get_graph_store(workspace_dir or self.db_path.parent)
        projects = graph.list_entities(category="project", limit=50)
        blob = f"{res.title} {res.idea_summary} " + " ".join(s.transcript for s in res.segments)
        matched_id = ""
        matched_name = ""
        best_score = 0
        for proj in projects:
            pname = proj["name"]
            # Match full project name or overlapping 2-char bigrams
            score = 10 if pname.lower() in blob.lower() else 0
            if score == 0 and len(pname) >= 2:
                bigrams = {pname[i : i + 2] for i in range(len(pname) - 1)}
                score = sum(1 for bg in bigrams if bg in blob)
            if score > best_score:
                best_score = score
                matched_id = proj["id"]
                matched_name = pname

        if matched_id:
            topic_ent, _ = graph.upsert_entity(
                "topic", f"灵感：{res.idea_summary[:32]}", summary=res.idea_summary
            )
            graph.upsert_relation(
                topic_ent["id"],
                matched_id,
                "related_to",
                f"语音灵感（{res.tone_tag}）：{res.idea_summary}",
                evidence_excerpt=res.idea_summary,
                evidence_url=res.file_path,
            )

        highlight_ms = 0
        for seg in res.segments:
            if seg.tone_tag != "neutral" or seg.transcript in res.idea_summary:
                highlight_ms = seg.start_ms
                break

        idea_id = f"aud_{uuid.uuid4().hex[:12]}"
        segs_data = [
            {
                "speaker_label": s.speaker_label,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "transcript": s.transcript,
                "tone_tag": s.tone_tag,
            }
            for s in res.segments
        ]
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audio_ideas (
                    id, title, file_path, duration_ms, idea_summary, tone_tag,
                    provider, matched_project_id, matched_project_name,
                    segments_json, waveform_json, highlight_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    idea_id,
                    res.title[:160],
                    res.file_path,
                    int(res.duration_ms),
                    res.idea_summary[:300],
                    res.tone_tag,
                    res.provider,
                    matched_id,
                    matched_name,
                    json.dumps(segs_data, ensure_ascii=False),
                    json.dumps(res.waveform_peaks),
                    int(highlight_ms),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM audio_ideas WHERE id = ?", (idea_id,)).fetchone()
        return self._row_to_dict(row)

    def list_ideas(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audio_ideas ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]


def get_audio_idea_store(workspace_dir: Optional[Path] = None) -> AudioIdeaStore:
    global _idea_store, _idea_path
    target = resolve_assistant_db_path(workspace_dir).resolve()
    with _lock:
        if _idea_store is None or _idea_path != target:
            _idea_store = AudioIdeaStore(target)
            _idea_path = target
        return _idea_store


def reset_audio_idea_store() -> None:
    global _idea_store, _idea_path
    with _lock:
        _idea_store = None
        _idea_path = None


class LocalAudioConnector(BaseConnector):
    """Watches a local voice memo folder (e.g. Just Press Record) and extracts ideas."""

    connector_type = "local_audio"

    def sync(self, cursor: Dict[str, Any]) -> SyncResult:
        root_str = (self.config.get("path") or "").strip()
        if not root_str:
            return SyncResult(error="path is required")
        root = Path(root_str).expanduser()
        if not root.exists() or not root.is_dir():
            return SyncResult(error=f"directory not found: {root}")

        prev_mtimes = dict(cursor.get("file_mtimes") or {})
        next_mtimes = dict(prev_mtimes)
        events: List[RawEventDraft] = []
        scanned = 0
        ws_dir = self.config.get("_workspace_dir")
        idea_store = get_audio_idea_store(Path(ws_dir) if ws_dir else None)

        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if fname.startswith("."):
                    continue
                fpath = Path(dirpath) / fname
                if fpath.suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                scanned += 1
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                sig = f"{int(st.st_mtime)}:{st.st_size}"
                if prev_mtimes.get(rel) == sig:
                    continue
                next_mtimes[rel] = sig

                audio_mode = (self.config.get("audio_mode") or "").strip() or None
                local_engine = (self.config.get("local_engine") or "auto").strip()
                use_remote = self.config.get("use_remote_api")
                analysis = analyze_audio(
                    fpath,
                    mode=audio_mode,
                    use_remote_api=bool(use_remote) if use_remote is not None else None,
                    local_engine=local_engine,
                )
                saved = idea_store.save_analysis(
                    analysis, workspace_dir=Path(ws_dir) if ws_dir else None
                )
                proj_prefix = f"「{saved['matched_project_name']}」" if saved.get("matched_project_name") else ""
                events.append(
                    RawEventDraft(
                        source=self.connector_type,
                        source_id=f"{root.resolve()}::{rel}",
                        event_type="audio_idea",
                        title=f"{proj_prefix}{analysis.title}",
                        content=f"语气：{analysis.tone_tag} | 灵感：{analysis.idea_summary}",
                        author="voice_memo",
                        url=str(fpath.resolve()),
                        attachments=[str(fpath.resolve())],
                        occurred_at=st.st_mtime,
                    )
                )

        return SyncResult(
            events=events,
            next_cursor={"file_mtimes": next_mtimes},
            scanned_count=scanned,
        )

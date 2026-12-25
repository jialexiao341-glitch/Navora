"""SQLite bi-temporal entity & relation knowledge graph store (P0 Sprint 3).

Inspired by Graphiti (Episode -> Entity -> bi-temporal Edge with valid_at /
invalid_at) and Mem0 (dedup/merge updates), implemented purely on top of local
SQLite in ``assistant.db`` with zero external graph DB dependencies.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

ENTITY_CATEGORIES = ("project", "person", "topic", "schedule", "knowledge", "life")
RELATION_TYPES = ("owns", "works_on", "blocked_by", "promised", "mentioned_in", "related_to")


def _norm_name(name: str) -> str:
    return re.sub(r"[\s\-_•·\[\]()（）【】:,，。；;！!？?\"'`]+", "", (name or "").strip().lower())


class MemoryGraphStore:
    """Thread-safe SQLite store for entities, bi-temporal relations, and dream runs."""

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
                CREATE TABLE IF NOT EXISTS mem_entities (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    norm_name TEXT NOT NULL,
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    mention_count INTEGER NOT NULL DEFAULT 1,
                    first_seen_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_mem_entities_cat_norm ON mem_entities(category, norm_name)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mem_relations (
                    id TEXT PRIMARY KEY,
                    src_entity_id TEXT NOT NULL,
                    dst_entity_id TEXT NOT NULL,
                    relation_type TEXT NOT NULL DEFAULT 'related_to',
                    fact TEXT NOT NULL DEFAULT '',
                    evidence_event_id TEXT NOT NULL DEFAULT '',
                    evidence_excerpt TEXT NOT NULL DEFAULT '',
                    evidence_url TEXT NOT NULL DEFAULT '',
                    valid_at REAL NOT NULL,
                    invalid_at REAL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_mem_relations_src ON mem_relations(src_entity_id, invalid_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_mem_relations_dst ON mem_relations(dst_entity_id, invalid_at)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS dream_runs (
                    id TEXT PRIMARY KEY,
                    started_at REAL NOT NULL,
                    finished_at REAL NOT NULL,
                    events_count INTEGER NOT NULL DEFAULT 0,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    nodes_updated INTEGER NOT NULL DEFAULT 0,
                    relations_updated INTEGER NOT NULL DEFAULT 0,
                    todos_created INTEGER NOT NULL DEFAULT 0,
                    digest_text TEXT NOT NULL DEFAULT ''
                )
                """
            )

    @staticmethod
    def _entity_row(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            aliases = json.loads(d.pop("aliases_json", "[]") or "[]")
            if not isinstance(aliases, list):
                aliases = []
        except (TypeError, ValueError):
            aliases = []
        d["aliases"] = aliases
        return d

    @staticmethod
    def _dream_row(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            sources = json.loads(d.pop("sources_json", "[]") or "[]")
            if not isinstance(sources, list):
                sources = []
        except (TypeError, ValueError):
            sources = []
        d["sources"] = sources
        return d

    def upsert_entity(
        self,
        category: str,
        name: str,
        *,
        aliases: Optional[List[str]] = None,
        summary: str = "",
        now_ts: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """Resolve by normalized name or alias; merge or insert entity."""
        cat = category if category in ENTITY_CATEGORIES else "topic"
        clean_name = " ".join(str(name or "").split())[:100]
        if not clean_name:
            raise ValueError("entity name is required")
        norm = _norm_name(clean_name)
        alias_list = [a.strip() for a in (aliases or []) if str(a).strip() and str(a).strip() != clean_name]
        norm_aliases = {_norm_name(a) for a in alias_list if _norm_name(a)}
        ts = float(now_ts if now_ts is not None else time.time())

        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM mem_entities WHERE category = ? AND norm_name = ? LIMIT 1",
                (cat, norm),
            ).fetchone()
            if row is None and (norm or norm_aliases):
                # Fallback alias match within the same category
                candidates = conn.execute(
                    "SELECT * FROM mem_entities WHERE category = ?", (cat,)
                ).fetchall()
                for cand in candidates:
                    c_dict = self._entity_row(cand)
                    cand_norms = {c_dict["norm_name"]} | {_norm_name(a) for a in c_dict["aliases"]}
                    if norm in cand_norms or (norm_aliases & cand_norms):
                        row = cand
                        break

            if row is not None:
                cur = self._entity_row(row)
                merged_aliases = list(cur["aliases"])
                for a in [clean_name, *alias_list]:
                    if a != cur["name"] and a not in merged_aliases:
                        merged_aliases.append(a)
                new_summary = summary.strip() if summary and len(summary.strip()) > len(cur.get("summary") or "") else (cur.get("summary") or "")
                conn.execute(
                    """
                    UPDATE mem_entities
                    SET aliases_json = ?, summary = ?, mention_count = mention_count + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(merged_aliases, ensure_ascii=False), new_summary[:400], ts, cur["id"]),
                )
                updated = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (cur["id"],)).fetchone()
                return self._entity_row(updated), False

            eid = f"ent_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO mem_entities (
                    id, category, name, norm_name, aliases_json, summary,
                    status, mention_count, first_seen_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'active', 1, ?, ?)
                """,
                (
                    eid, cat, clean_name, norm,
                    json.dumps(alias_list, ensure_ascii=False),
                    (summary or "").strip()[:400], ts, ts,
                ),
            )
            created = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (eid,)).fetchone()
        return self._entity_row(created), True

    def upsert_relation(
        self,
        src_entity_id: str,
        dst_entity_id: str,
        relation_type: str,
        fact: str,
        *,
        evidence_event_id: str = "",
        evidence_excerpt: str = "",
        evidence_url: str = "",
        valid_at: Optional[float] = None,
        supersede_existing: bool = False,
        now_ts: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """Insert a bi-temporal relation edge; optionally invalidate conflicting active edges."""
        if src_entity_id == dst_entity_id:
            raise ValueError("self-loop relation is not allowed")
        rtype = relation_type if relation_type in RELATION_TYPES else "related_to"
        ts = float(now_ts if now_ts is not None else time.time())
        v_at = float(valid_at if valid_at is not None else ts)
        clean_fact = " ".join(str(fact or "").split())[:300]

        with self._lock, self._connect() as conn:
            active_rows = conn.execute(
                """
                SELECT * FROM mem_relations
                WHERE src_entity_id = ? AND dst_entity_id = ? AND relation_type = ? AND invalid_at IS NULL
                ORDER BY valid_at DESC
                """,
                (src_entity_id, dst_entity_id, rtype),
            ).fetchall()

            for row in active_rows:
                if _norm_name(row["fact"]) == _norm_name(clean_fact):
                    return dict(row), False

            if supersede_existing and active_rows:
                for row in active_rows:
                    conn.execute(
                        "UPDATE mem_relations SET invalid_at = ? WHERE id = ?",
                        (v_at, row["id"]),
                    )

            rid = f"rel_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO mem_relations (
                    id, src_entity_id, dst_entity_id, relation_type, fact,
                    evidence_event_id, evidence_excerpt, evidence_url,
                    valid_at, invalid_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    rid, src_entity_id, dst_entity_id, rtype, clean_fact,
                    evidence_event_id or "", (evidence_excerpt or "")[:400],
                    (evidence_url or "")[:1000], v_at, ts,
                ),
            )
            created = conn.execute("SELECT * FROM mem_relations WHERE id = ?", (rid,)).fetchone()
        return dict(created), True

    def record_dream_run(
        self,
        *,
        started_at: float,
        finished_at: float,
        events_count: int,
        sources: List[str],
        nodes_updated: int,
        relations_updated: int,
        todos_created: int,
        digest_text: str,
    ) -> Dict[str, Any]:
        run_id = f"drm_{uuid.uuid4().hex[:12]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO dream_runs (
                    id, started_at, finished_at, events_count, sources_json,
                    nodes_updated, relations_updated, todos_created, digest_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, started_at, finished_at, int(events_count),
                    json.dumps(list(dict.fromkeys(sources)), ensure_ascii=False),
                    int(nodes_updated), int(relations_updated), int(todos_created),
                    (digest_text or "").strip()[:600],
                ),
            )
            row = conn.execute("SELECT * FROM dream_runs WHERE id = ?", (run_id,)).fetchone()
        return self._dream_row(row)

    def latest_dream_run(self) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM dream_runs ORDER BY finished_at DESC LIMIT 1"
            ).fetchone()
        return self._dream_row(row) if row else None

    def list_dream_runs(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM dream_runs ORDER BY finished_at DESC LIMIT ?",
                (max(1, min(50, int(limit))),),
            ).fetchall()
        return [self._dream_row(r) for r in rows]

    def category_counts(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM mem_entities WHERE status = 'active' GROUP BY category"
            ).fetchall()
        counts = {cat: 0 for cat in ENTITY_CATEGORIES}
        for r in rows:
            if r["category"] in counts:
                counts[r["category"]] = int(r["cnt"])
        counts["all"] = sum(counts.values())
        return counts

    def list_entities(
        self,
        *,
        category: Optional[str] = None,
        query: str = "",
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses = ["status = 'active'"]
        params: List[Any] = []
        if category and category in ENTITY_CATEGORIES:
            clauses.append("category = ?")
            params.append(category)
        q = (query or "").strip().lower()
        if q:
            clauses.append("(LOWER(name) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(aliases_json) LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        params.append(max(1, min(300, int(limit))))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM mem_entities WHERE {' AND '.join(clauses)} "
                f"ORDER BY mention_count DESC, updated_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._entity_row(r) for r in rows]

    def get_entity_detail(self, entity_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (entity_id,)).fetchone()
            if row is None:
                return None
            entity = self._entity_row(row)
            rel_rows = conn.execute(
                """
                SELECT r.*,
                       s.name AS src_name, s.category AS src_category,
                       d.name AS dst_name, d.category AS dst_category
                FROM mem_relations r
                LEFT JOIN mem_entities s ON r.src_entity_id = s.id
                LEFT JOIN mem_entities d ON r.dst_entity_id = d.id
                WHERE r.src_entity_id = ? OR r.dst_entity_id = ?
                ORDER BY (r.invalid_at IS NOT NULL) ASC, r.valid_at DESC
                LIMIT 50
                """,
                (entity_id, entity_id),
            ).fetchall()
        entity["relations"] = [dict(r) for r in rel_rows]
        return entity

    def get_graph_payload(
        self, *, category: Optional[str] = None, query: str = "", limit: int = 80
    ) -> Dict[str, Any]:
        """Return D3-compatible nodes, links, category counts, and latest dream run."""
        entities = self.list_entities(category=category, query=query, limit=limit)
        entity_ids = {e["id"] for e in entities}
        links: List[Dict[str, Any]] = []
        if entity_ids:
            placeholders = ",".join("?" for _ in entity_ids)
            with self._lock, self._connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT * FROM mem_relations
                    WHERE invalid_at IS NULL
                      AND src_entity_id IN ({placeholders})
                      AND dst_entity_id IN ({placeholders})
                    ORDER BY valid_at DESC LIMIT 200
                    """,
                    [*entity_ids, *entity_ids],
                ).fetchall()
            for r in rows:
                links.append(
                    {
                        "id": r["id"],
                        "source": r["src_entity_id"],
                        "target": r["dst_entity_id"],
                        "type": r["relation_type"],
                        "fact": r["fact"],
                        "evidence_url": r["evidence_url"],
                    }
                )
        return {
            "nodes": entities,
            "links": links,
            "counts": self.category_counts(),
            "latest_dream": self.latest_dream_run(),
        }

    def update_entity(
        self,
        entity_id: str,
        *,
        name: Optional[str] = None,
        category: Optional[str] = None,
        summary: Optional[str] = None,
        aliases: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update an entity's name, category, summary, or aliases."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (entity_id,)).fetchone()
            if row is None:
                return None
            sets: List[str] = []
            params: List[Any] = []
            if name is not None:
                clean = " ".join(str(name).split())[:100]
                if not clean:
                    raise ValueError("entity name cannot be empty")
                sets.extend(["name = ?", "norm_name = ?"])
                params.extend([clean, _norm_name(clean)])
            if category is not None:
                if category not in ENTITY_CATEGORIES:
                    raise ValueError(f"invalid category: {category}")
                sets.append("category = ?")
                params.append(category)
            if summary is not None:
                sets.append("summary = ?")
                params.append(str(summary).strip()[:400])
            if aliases is not None:
                clean_aliases = [str(a).strip() for a in aliases if str(a).strip()]
                sets.append("aliases_json = ?")
                params.append(json.dumps(list(dict.fromkeys(clean_aliases)), ensure_ascii=False))
            if not sets:
                return self._entity_row(row)
            sets.append("updated_at = ?")
            params.append(time.time())
            params.append(entity_id)
            conn.execute(f"UPDATE mem_entities SET {', '.join(sets)} WHERE id = ?", params)
            updated = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (entity_id,)).fetchone()
        return self._entity_row(updated) if updated else None

    def delete_entity(self, entity_id: str) -> bool:
        """Delete an entity and all relations incident to it."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM mem_relations WHERE src_entity_id = ? OR dst_entity_id = ?",
                (entity_id, entity_id),
            )
            cur = conn.execute("DELETE FROM mem_entities WHERE id = ?", (entity_id,))
            return cur.rowcount > 0

    def merge_entities(self, source_id: str, target_id: str) -> Optional[Dict[str, Any]]:
        """Merge source_id into target_id, migrating aliases, mention_count, and relations."""
        if not source_id or not target_id or source_id == target_id:
            raise ValueError("source_id and target_id must be distinct")
        with self._lock, self._connect() as conn:
            src_row = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (source_id,)).fetchone()
            dst_row = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (target_id,)).fetchone()
            if src_row is None or dst_row is None:
                return None
            src = self._entity_row(src_row)
            dst = self._entity_row(dst_row)

            merged_aliases = list(dst["aliases"])
            for cand in [src["name"], *src["aliases"]]:
                if cand and cand != dst["name"] and cand not in merged_aliases:
                    merged_aliases.append(cand)
            new_summary = dst["summary"] or src["summary"]
            new_mentions = int(dst.get("mention_count") or 1) + int(src.get("mention_count") or 1)
            conn.execute(
                """
                UPDATE mem_entities
                SET aliases_json = ?, summary = ?, mention_count = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(merged_aliases, ensure_ascii=False),
                    new_summary[:400],
                    new_mentions,
                    time.time(),
                    target_id,
                ),
            )

            # Re-point relations from source -> target; drop self-loops and duplicate facts
            rel_rows = conn.execute(
                "SELECT * FROM mem_relations WHERE src_entity_id = ? OR dst_entity_id = ?",
                (source_id, source_id),
            ).fetchall()
            for r in rel_rows:
                new_src = target_id if r["src_entity_id"] == source_id else r["src_entity_id"]
                new_dst = target_id if r["dst_entity_id"] == source_id else r["dst_entity_id"]
                if new_src == new_dst:
                    conn.execute("DELETE FROM mem_relations WHERE id = ?", (r["id"],))
                    continue
                dup = conn.execute(
                    """
                    SELECT id FROM mem_relations
                    WHERE src_entity_id = ? AND dst_entity_id = ? AND relation_type = ? AND fact = ? AND id != ?
                    LIMIT 1
                    """,
                    (new_src, new_dst, r["relation_type"], r["fact"], r["id"]),
                ).fetchone()
                if dup is not None:
                    conn.execute("DELETE FROM mem_relations WHERE id = ?", (r["id"],))
                else:
                    conn.execute(
                        "UPDATE mem_relations SET src_entity_id = ?, dst_entity_id = ? WHERE id = ?",
                        (new_src, new_dst, r["id"]),
                    )

            conn.execute("DELETE FROM mem_entities WHERE id = ?", (source_id,))
            updated = conn.execute("SELECT * FROM mem_entities WHERE id = ?", (target_id,)).fetchone()
        return self._entity_row(updated) if updated else None

    def _extract_query_terms(self, query: str) -> List[str]:
        """Extract English words and CJK tokens/bigrams for natural-language queries."""
        raw = (query or "").strip().lower()
        if not raw:
            return []
        terms: List[str] = []
        # 1. Alphanumeric words
        for w in re.findall(r"[a-z0-9_.\-]{2,}", raw):
            if w not in terms:
                terms.append(w)
        # 2. CJK runs: add full run (if short) plus sliding 2-grams for Chinese QA
        for run in re.findall(r"[\u4e00-\u9fff]{2,}", raw):
            if len(run) <= 4 and run not in terms:
                terms.append(run)
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in terms:
                    terms.append(bg)
        return terms[:24]

    def query_facts(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Retrieve active & historical facts matching a natural-language query."""
        tokens = self._extract_query_terms(query)
        if not tokens:
            return []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.*, s.name AS src_name, d.name AS dst_name
                FROM mem_relations r
                LEFT JOIN mem_entities s ON r.src_entity_id = s.id
                LEFT JOIN mem_entities d ON r.dst_entity_id = d.id
                ORDER BY (r.invalid_at IS NOT NULL) ASC, r.valid_at DESC
                LIMIT 200
                """
            ).fetchall()
        scored: List[Tuple[int, Dict[str, Any]]] = []
        for r in rows:
            blob = f"{r['src_name'] or ''} {r['dst_name'] or ''} {r['fact'] or ''} {r['evidence_excerpt'] or ''}".lower()
            score = sum(1 for tok in tokens if tok in blob)
            if score > 0:
                scored.append((score, dict(r)))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["invalid_at"] is not None, -pair[1]["valid_at"]))
        return [item for _, item in scored[:limit]]

    def search_graph_context(self, query: str, limit: int = 6) -> Dict[str, Any]:
        """Search entities, bi-temporal facts, and audio ideas for GraphRAG augmentation."""
        tokens = self._extract_query_terms(query)
        if not tokens:
            return {"entities": [], "facts": [], "audio_ideas": []}

        facts = self.query_facts(query, limit=limit)
        with self._lock, self._connect() as conn:
            ent_rows = conn.execute(
                "SELECT * FROM mem_entities WHERE status = 'active' ORDER BY mention_count DESC, updated_at DESC LIMIT 200"
            ).fetchall()
            audio_rows: List[sqlite3.Row] = []
            has_audio = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='audio_ideas'"
            ).fetchone()
            if has_audio:
                audio_rows = conn.execute(
                    "SELECT * FROM audio_ideas ORDER BY created_at DESC LIMIT 60"
                ).fetchall()

        ent_scored: List[Tuple[int, Dict[str, Any]]] = []
        for row in ent_rows:
            e = self._entity_row(row)
            blob = f"{e['name']} {' '.join(e['aliases'])} {e['summary']}".lower()
            score = sum(1 for tok in tokens if tok in blob)
            if score > 0:
                ent_scored.append((score, e))
        ent_scored.sort(key=lambda p: (-p[0], -int(p[1].get("mention_count") or 0)))

        audio_scored: List[Tuple[int, Dict[str, Any]]] = []
        for row in audio_rows:
            d = dict(row)
            blob = f"{d.get('title') or ''} {d.get('idea_summary') or ''} {d.get('transcript') or ''} {d.get('matched_project_name') or ''}".lower()
            score = sum(1 for tok in tokens if tok in blob)
            if score > 0:
                audio_scored.append((score, d))
        audio_scored.sort(key=lambda p: (-p[0], -float(p[1].get("created_at") or 0)))

        return {
            "entities": [e for _, e in ent_scored[:limit]],
            "facts": facts,
            "audio_ideas": [a for _, a in audio_scored[: min(4, limit)]],
        }

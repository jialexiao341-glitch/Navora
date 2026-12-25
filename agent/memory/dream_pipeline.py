"""Full-source scheduled Dreaming pipeline (P0 Sprint 3).

Runs every 2 hours (or on-demand via API) to digest:
1. Pending ``raw_events`` ingested by passive Connectors (local docs, GitHub, IMAP)
2. Recent daily memory markdown records under ``workspace/memory/``

Produces structured entities (project/person/topic/schedule/knowledge/life),
bi-temporal relations with source evidence, and a ``dream_runs`` digest card.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common.log import logger
from agent.connectors.runner import get_connector_store
from agent.memory.graph_store import ENTITY_CATEGORIES, MemoryGraphStore, RELATION_TYPES
from agent.todo.service import ingest_todos_from_summary, resolve_assistant_db_path

_lock = threading.Lock()
_graph_instance: Optional[MemoryGraphStore] = None
_graph_path: Optional[Path] = None
_dream_bg_started = False

_PROJECT_BRACKET_RE = re.compile(r"[「【\[]([^」】\]]{2,30})[」】\]]")
_PERSON_STOPWORDS = frozenset({
    "我们", "大家", "今天", "明天", "需要", "已经", "负责", "新增", "更新", "持续",
    "支持", "完善", "修复", "合并", "直接", "自动", "完成", "开始", "继续", "准备",
    "用户", "系统", "任务", "项目", "接口", "功能", "文档", "代码", "测试", "配置",
    "重构", "优化", "拆分", "移除", "清理", "实现", "调整", "统一", "精简", "补齐",
    "接入", "切换", "增加", "删除", "修改", "升级", "处理", "提升", "启用", "禁用",
})
_PERSON_NOISE_SUBSTRINGS = (
    "新增", "更新", "修复", "重构", "优化", "完善", "支持", "拆分", "合并", "移除",
    "清理", "实现", "调整", "统一", "精简", "补齐", "接入", "持续", "自动", "系统",
    "模块", "接口", "配置", "功能", "页面", "视图", "数据", "任务", "待办", "记忆",
    "图谱", "看板", "音频", "脚本", "版本", "测试", "文档", "主题", "样式", "布局",
    "通道", "引擎", "额度", "缓存", "通知", "弹窗", "复盘", "助手", "助理", "收件",
)
_PERSON_ASSIGN_RE = re.compile(
    r"(?:^|[\s,，。：:；;（(\-])([\u4e00-\u9fff]{2,3}|[A-Z][a-z]{2,15})(?:负责|主导|跟进|打样|owns|leads)"
)
_EMAIL_NAME_RE = re.compile(r'^"?([^"<@]{2,40})"?\s*<([^>]+)>')
_SCHEDULE_CUE_RE = re.compile(r"(评审|会议|截止|DDL|周[一二三四五六日天]|明天|下周|meeting|review)", re.IGNORECASE)
_LIFE_CUE_RE = re.compile(r"(健身|体检|旅行|家人|买菜|天气|热汤|休假|生日|生活)", re.IGNORECASE)


def _is_valid_person_name(name: str) -> bool:
    """Filter out Chinese verb/technical phrases mistakenly captured as person names."""
    clean = (name or "").strip()
    if len(clean) < 2 or len(clean) > 40:
        return False
    if clean in _PERSON_STOPWORDS:
        return False
    if clean.isdigit():
        return False
    # Reject Chinese phrases containing common engineering/commit action words
    if any("\u4e00" <= ch <= "\u9fff" for ch in clean):
        if len(clean) > 4:
            return False
        if any(sub in clean for sub in _PERSON_NOISE_SUBSTRINGS):
            return False
    return True


def get_graph_store(workspace_dir: Optional[Path] = None) -> MemoryGraphStore:
    global _graph_instance, _graph_path
    target = resolve_assistant_db_path(workspace_dir).resolve()
    with _lock:
        if _graph_instance is None or _graph_path != target:
            _graph_instance = MemoryGraphStore(target)
            _graph_path = target
        return _graph_instance


def reset_graph_store() -> None:
    global _graph_instance, _graph_path
    with _lock:
        _graph_instance = None
        _graph_path = None


def _extract_person_from_author(author: str) -> Optional[Tuple[str, List[str]]]:
    raw = (author or "").strip()
    if not raw or raw.lower() in ("local", "system", "unknown"):
        return None
    m = _EMAIL_NAME_RE.match(raw)
    if m:
        name = m.group(1).strip()
        addr = m.group(2).strip()
        return name, [addr]
    if "@" in raw:
        local_part = raw.split("@", 1)[0].strip()
        return local_part, [raw]
    return raw[:40], []


def _extract_project_from_event(ev: Dict[str, Any]) -> Optional[str]:
    source = ev.get("source") or ""
    title = ev.get("title") or ""
    source_id = ev.get("source_id") or ""
    if source == "github":
        # "[owner/repo #12] title" or "owner/repo@sha"
        m = re.match(r"^\[?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", title) or re.match(
            r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", source_id
        )
        if m:
            return m.group(1).split("/")[-1]
    m = _PROJECT_BRACKET_RE.search(title) or _PROJECT_BRACKET_RE.search(ev.get("content") or "")
    if m:
        candidate = m.group(1).strip()
        if not candidate.startswith("#") and "/" not in candidate:
            return candidate
    if source == "local_folder" and title:
        stem = Path(title).stem.strip()
        if len(stem) >= 2:
            return stem[:40]
    return None


def _classify_event_category(text: str) -> str:
    if _LIFE_CUE_RE.search(text):
        return "life"
    if _SCHEDULE_CUE_RE.search(text):
        return "schedule"
    return "topic"


def _extract_semantic_triples_llm(
    events: List[Dict[str, Any]],
    *,
    timeout_seconds: int = 25,
) -> Dict[str, Any]:
    """Use DeepSeek Flash to extract rich entities & relations (promised/blocked_by/owns)."""
    candidates = [
        ev for ev in events
        if ev.get("event_type") != "github_commit"
        and len((ev.get("content") or ev.get("title") or "").strip()) >= 12
    ][:8]
    if not candidates:
        return {"entities": [], "relations": []}

    try:
        from agent.work.quota import _resolve_deepseek_credentials
        api_key, api_base, _ = _resolve_deepseek_credentials()
    except Exception:
        return {"entities": [], "relations": []}
    if not api_key:
        return {"entities": [], "relations": []}

    snippets: List[str] = []
    for idx, ev in enumerate(candidates):
        title = (ev.get("title") or "")[:120]
        content = (ev.get("content") or "")[:700]
        author = (ev.get("author") or "")[:60]
        snippets.append(f"[{idx}] source={ev.get('source')} author={author} title={title}\n{content}")

    payload = {
        "model": "deepseek-flash",
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是个人知识图谱信息抽取助手。请从给定事件中提取结构化实体与关系，严格输出 JSON：\n"
                    '{"entities":[{"name":"","category":"project|person|topic|schedule|knowledge|life","aliases":[],"summary":""}],'
                    '"relations":[{"src":"","src_category":"person","dst":"","dst_category":"project",'
                    '"type":"owns|works_on|blocked_by|promised|related_to","fact":"","event_index":0}]}\n'
                    "规则：仅提取真实出现的人物/项目/阻塞卡点/承诺，严禁编造，不要把动词短语当成人名。"
                ),
            },
            {"role": "user", "content": "\n\n---\n\n".join(snippets)},
        ],
    }
    req = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "Navora-Dream/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
        content = str((((raw.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
        start = content.find("{")
        if start == -1:
            return {"entities": [], "relations": []}
        parsed = json.loads(content[start:])
        if not isinstance(parsed, dict):
            return {"entities": [], "relations": []}
        return {
            "entities": parsed.get("entities") if isinstance(parsed.get("entities"), list) else [],
            "relations": parsed.get("relations") if isinstance(parsed.get("relations"), list) else [],
            "_candidates": candidates,
        }
    except Exception as e:
        logger.debug(f"[DreamPipeline] LLM semantic extraction skipped: {e}")
        return {"entities": [], "relations": []}


def run_full_source_dream(
    workspace_dir: Optional[Path] = None,
    *,
    max_events: int = 80,
    use_llm: bool = True,
) -> Dict[str, Any]:
    """Digest all pending raw_events + today's daily memory into the entity graph."""
    started = time.time()
    conn_store = get_connector_store(workspace_dir)
    graph = get_graph_store(workspace_dir)
    ws = Path(workspace_dir) if workspace_dir else graph.db_path.parent

    pending_events = conn_store.list_events(dream_status="pending", limit=max_events)
    sources: List[str] = []
    nodes_updated = 0
    relations_updated = 0
    todos_created = 0
    digest_snippets: List[str] = []
    processed_ids: List[str] = []

    # Also read today's daily memory if it has bullets
    today_file = ws / "memory" / f"{datetime.now().strftime('%Y-%m-%d')}.md"
    synthetic_events: List[Dict[str, Any]] = list(pending_events)
    if today_file.is_file():
        try:
            text = today_file.read_text(encoding="utf-8", errors="ignore").strip()
            bullets = [ln[2:].strip() for ln in text.splitlines() if ln.strip().startswith("- ") and len(ln.strip()) > 6]
            if bullets:
                synthetic_events.append(
                    {
                        "id": f"daily_{today_file.stem}",
                        "source": "daily_memory",
                        "source_id": today_file.name,
                        "author": "",
                        "title": f"今日记忆 ({today_file.stem})",
                        "content": "\n".join(f"- {b}" for b in bullets[:12]),
                        "url": str(today_file),
                        "occurred_at": today_file.stat().st_mtime,
                        "_synthetic": True,
                    }
                )
        except OSError:
            pass

    for ev in synthetic_events:
        src = ev.get("source") or "unknown"
        if src not in sources:
            sources.append(src)
        title = (ev.get("title") or "").strip()
        content = (ev.get("content") or "").strip()
        combined = f"{title}\n{content}".strip()
        occurred_at = float(ev.get("occurred_at") or started)
        excerpt = (content.splitlines()[0] if content else title)[:220]

        # 1. Project entity
        project_ent = None
        proj_name = _extract_project_from_event(ev)
        if proj_name:
            project_ent, created = graph.upsert_entity(
                "project", proj_name, summary=excerpt, now_ts=occurred_at
            )
            nodes_updated += 1

        # 2. Person entities (author + explicit assignee mentions)
        person_entities: List[Dict[str, Any]] = []
        author_info = _extract_person_from_author(ev.get("author") or "")
        if author_info:
            pname, aliases = author_info
            pent, _ = graph.upsert_entity(
                "person", pname, aliases=aliases, summary=f"来源：{src}", now_ts=occurred_at
            )
            person_entities.append(pent)
            nodes_updated += 1

        # Skip regex person mining on raw git commit messages (author field is already authoritative)
        if ev.get("event_type") != "github_commit":
            for m in _PERSON_ASSIGN_RE.finditer(combined):
                mentioned_name = m.group(1).strip()
                if not _is_valid_person_name(mentioned_name):
                    continue
                pent, _ = graph.upsert_entity(
                    "person", mentioned_name, summary=excerpt, now_ts=occurred_at
                )
                if not any(p["id"] == pent["id"] for p in person_entities):
                    person_entities.append(pent)
                    nodes_updated += 1

        # 3. Topic / Schedule / Life entity if no project was matched
        target_ent = project_ent
        if target_ent is None and title:
            cat = _classify_event_category(combined)
            target_ent, _ = graph.upsert_entity(
                cat, title[:60], summary=excerpt, now_ts=occurred_at
            )
            nodes_updated += 1

        # 4. Link persons -> project/topic with bi-temporal evidence
        if target_ent is not None:
            for pent in person_entities:
                if pent["id"] == target_ent["id"]:
                    continue
                is_owner = bool(re.search(rf"{re.escape(pent['name'])}(?:负责|主导|打样|owns|leads)", combined))
                rel_type = "owns" if is_owner else "works_on"
                fact = f"{pent['name']} {'负责' if is_owner else '参与'}「{target_ent['name']}」：{excerpt}"
                _, rel_created = graph.upsert_relation(
                    pent["id"],
                    target_ent["id"],
                    rel_type,
                    fact,
                    evidence_event_id=ev.get("id") or "",
                    evidence_excerpt=excerpt,
                    evidence_url=ev.get("url") or "",
                    valid_at=occurred_at,
                    supersede_existing=is_owner,
                )
                if rel_created:
                    relations_updated += 1

        # 5. Extract any missed todos/DDLs
        if not ev.get("_synthetic"):
            created_todos = ingest_todos_from_summary(
                combined,
                workspace_dir=ws,
                source_type=src,
                source_ref=ev.get("url") or ev.get("source_id") or ev.get("id") or "",
                reference_time=datetime.fromtimestamp(occurred_at),
            )
            todos_created += len(created_todos)
            processed_ids.append(ev["id"])

        if title and len(digest_snippets) < 3:
            digest_snippets.append(title[:50])

    # 6. Optional DeepSeek Flash semantic extraction for promised / blocked_by / cross-project links
    if use_llm and synthetic_events:
        sem = _extract_semantic_triples_llm(synthetic_events)
        sem_candidates = sem.get("_candidates") or synthetic_events
        ent_lookup: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for item in sem.get("entities") or []:
            if not isinstance(item, dict):
                continue
            ename = str(item.get("name") or "").strip()
            ecat = str(item.get("category") or "topic").strip().lower()
            if ecat not in ENTITY_CATEGORIES or not ename:
                continue
            if ecat == "person" and not _is_valid_person_name(ename):
                continue
            aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
            esum = str(item.get("summary") or "").strip()[:300]
            try:
                ent, _ = graph.upsert_entity(ecat, ename, aliases=aliases, summary=esum, now_ts=started)
                ent_lookup[(ecat, ename.lower())] = ent
                nodes_updated += 1
            except Exception:
                continue

        for rel in sem.get("relations") or []:
            if not isinstance(rel, dict):
                continue
            src_name = str(rel.get("src") or "").strip()
            dst_name = str(rel.get("dst") or "").strip()
            src_cat = str(rel.get("src_category") or "person").strip().lower()
            dst_cat = str(rel.get("dst_category") or "project").strip().lower()
            rtype = str(rel.get("type") or "related_to").strip().lower()
            fact = str(rel.get("fact") or "").strip()
            if not src_name or not dst_name or not fact or src_name.lower() == dst_name.lower():
                continue
            if src_cat not in ENTITY_CATEGORIES:
                src_cat = "topic"
            if dst_cat not in ENTITY_CATEGORIES:
                dst_cat = "topic"
            if (src_cat == "person" and not _is_valid_person_name(src_name)) or (
                dst_cat == "person" and not _is_valid_person_name(dst_name)
            ):
                continue
            if rtype not in RELATION_TYPES:
                rtype = "related_to"
            try:
                src_ent = ent_lookup.get((src_cat, src_name.lower())) or graph.upsert_entity(src_cat, src_name, now_ts=started)[0]
                dst_ent = ent_lookup.get((dst_cat, dst_name.lower())) or graph.upsert_entity(dst_cat, dst_name, now_ts=started)[0]
                if src_ent["id"] == dst_ent["id"]:
                    continue
                ev_idx = int(rel.get("event_index") or 0)
                ev_ref = sem_candidates[ev_idx] if 0 <= ev_idx < len(sem_candidates) else {}
                _, rel_created = graph.upsert_relation(
                    src_ent["id"],
                    dst_ent["id"],
                    rtype,
                    fact[:300],
                    evidence_event_id=str(ev_ref.get("id") or ""),
                    evidence_excerpt=str((ev_ref.get("content") or ev_ref.get("title") or "")[:220]),
                    evidence_url=str(ev_ref.get("url") or ""),
                    valid_at=float(ev_ref.get("occurred_at") or started),
                    supersede_existing=(rtype == "owns"),
                )
                if rel_created:
                    relations_updated += 1
            except Exception:
                continue

    # Mark consumed raw_events as processed
    if processed_ids:
        with conn_store._lock, conn_store._connect() as conn:
            placeholders = ",".join("?" for _ in processed_ids)
            conn.execute(
                f"UPDATE raw_events SET dream_status = 'processed' WHERE id IN ({placeholders})",
                processed_ids,
            )

    digest_text = (
        "；".join(digest_snippets)
        if digest_snippets
        else "本轮无新增待整理事件，记忆图谱保持最新。"
    )
    finished = time.time()
    run_record = graph.record_dream_run(
        started_at=started,
        finished_at=finished,
        events_count=len(synthetic_events),
        sources=sources,
        nodes_updated=nodes_updated,
        relations_updated=relations_updated,
        todos_created=todos_created,
        digest_text=digest_text,
    )
    logger.info(
        f"[DreamPipeline] Completed run {run_record['id']}: "
        f"events={len(synthetic_events)}, sources={len(sources)}, "
        f"nodes={nodes_updated}, relations={relations_updated}, todos={todos_created}"
    )
    return run_record


def start_dream_background_loop(interval_seconds: int = 7200) -> None:
    """Start background daemon thread running full-source Dreaming every 2 hours."""
    global _dream_bg_started
    with _lock:
        if _dream_bg_started:
            return
        _dream_bg_started = True

    def _loop() -> None:
        while True:
            time.sleep(max(300, int(interval_seconds)))
            try:
                run_full_source_dream()
            except Exception as e:
                logger.warning(f"[DreamPipeline] Scheduled dream failed: {e}")

    threading.Thread(target=_loop, daemon=True, name="navora-dream-pipeline").start()

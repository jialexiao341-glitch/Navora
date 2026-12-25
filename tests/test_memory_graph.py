# encoding:utf-8
"""Tests for P0 Sprint 3: Bi-temporal Memory Graph, Full-Source Dreaming
pipeline, entity alias resolution, and Memory Graph Web APIs."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.connectors.base import RawEventDraft
from agent.connectors.runner import get_connector_store, reset_connectors
from agent.memory.dream_pipeline import (
    get_graph_store,
    reset_graph_store,
    run_full_source_dream,
)
from agent.todo.service import reset_todo_store


class TestMemoryGraphAndDreamPipeline(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_connectors()
        reset_graph_store()
        reset_todo_store()

    def tearDown(self):
        reset_connectors()
        reset_graph_store()
        reset_todo_store()
        self._tmp.cleanup()

    def test_alias_resolution_and_bitemporal_superseding(self):
        graph = get_graph_store(self.workspace)
        p1, created1 = graph.upsert_entity("person", "唐悦", aliases=["Nina"], summary="原型设计")
        self.assertTrue(created1)
        # Same person referenced by alias should merge into the same node
        p1_alias, created2 = graph.upsert_entity("person", "Nina", summary="移动端改版原型设计")
        self.assertFalse(created2)
        self.assertEqual(p1_alias["id"], p1["id"])
        self.assertEqual(p1_alias["mention_count"], 2)

        proj, _ = graph.upsert_entity("project", "移动端改版")
        rel1, _ = graph.upsert_relation(
            p1["id"], proj["id"], "owns", "唐悦负责第一版交互稿", valid_at=1000.0
        )
        rel2, _ = graph.upsert_relation(
            p1["id"],
            proj["id"],
            "owns",
            "唐悦负责最终评审打样",
            valid_at=2000.0,
            supersede_existing=True,
        )
        self.assertNotEqual(rel1["id"], rel2["id"])

        detail = graph.get_entity_detail(p1["id"])
        rels_by_id = {r["id"]: r for r in detail["relations"]}
        self.assertEqual(rels_by_id[rel1["id"]]["invalid_at"], 2000.0)
        self.assertIsNone(rels_by_id[rel2["id"]]["invalid_at"])

        facts = graph.query_facts("唐悦 打样")
        self.assertTrue(any("最终评审打样" in f["fact"] for f in facts))

    def test_full_source_dream_digests_events_and_marks_processed(self):
        cstore = get_connector_store(self.workspace)
        conn = cstore.create_connector("local_folder", "Notes", {"path": str(self.workspace)})
        cstore.ingest_event(
            conn["id"],
            RawEventDraft(
                source="imap_email",
                source_id="mail-1",
                event_type="email",
                title="「移动端改版」周四评审安排",
                content="唐悦负责打样第一版交互稿，请于明天 17:00 前确认。",
                author="唐悦 <nina@company.com>",
                url="mailto:nina@company.com",
                occurred_at=1766640000.0,
            ),
        )

        run_rec = run_full_source_dream(self.workspace)
        self.assertEqual(run_rec["events_count"], 1)
        self.assertIn("imap_email", run_rec["sources"])
        self.assertGreaterEqual(run_rec["nodes_updated"], 2)
        self.assertGreaterEqual(run_rec["relations_updated"], 1)

        # Raw event should now be marked processed
        pending_after = cstore.list_events(dream_status="pending")
        self.assertEqual(len(pending_after), 0)
        processed_after = cstore.list_events(dream_status="processed")
        self.assertEqual(len(processed_after), 1)

        # Graph payload should contain both person and project linked together
        payload = get_graph_store(self.workspace).get_graph_payload()
        names = {n["name"] for n in payload["nodes"]}
        self.assertIn("移动端改版", names)
        self.assertIn("唐悦", names)
        self.assertGreaterEqual(len(payload["links"]), 1)

    def test_memory_graph_web_api_roundtrip(self):
        from channel.web.web_channel import build_app

        cstore = get_connector_store(self.workspace)
        conn = cstore.create_connector("github", "Navora", {"repos": "jialexiao341-glitch/Navora"})
        cstore.ingest_event(
            conn["id"],
            RawEventDraft(
                source="github",
                source_id="jialexiao341-glitch/Navora@abc123",
                event_type="github_commit",
                title="[jialexiao341-glitch/Navora] feat(todos): 实现待办引擎",
                content="feat(todos): 实现待办引擎与自动复盘",
                author="jialexiao341-glitch",
                url="https://github.com/jialexiao341-glitch/Navora/commit/abc123",
                occurred_at=1766650000.0,
            ),
        )

        app = build_app()
        with patch("common.state_dir.shared_root", return_value=self.workspace), \
             patch("channel.web.api.memory_graph._require_auth", return_value=None), \
             patch("agent.memory.dream_pipeline.start_dream_background_loop", return_value=None):
            res_run = app.request("/api/memory/dream/run", method="POST")
            self.assertEqual(res_run.status.split()[0], "200")
            run_body = json.loads(res_run.data.decode("utf-8"))
            self.assertEqual(run_body["status"], "success")
            self.assertGreaterEqual(len(run_body["nodes"]), 2)

            res_graph = app.request("/api/memory/graph?category=project", method="GET")
            g_body = json.loads(res_graph.data.decode("utf-8"))
            self.assertEqual(g_body["status"], "success")
            self.assertTrue(any(n["name"] == "Navora" for n in g_body["nodes"]))

            ent_id = g_body["nodes"][0]["id"]
            res_ent = app.request(f"/api/memory/entity?id={ent_id}", method="GET")
            e_body = json.loads(res_ent.data.decode("utf-8"))
            self.assertEqual(e_body["status"], "success")
            self.assertEqual(e_body["entity"]["id"], ent_id)

            res_q = app.request("/api/memory/graph/query?q=Navora", method="GET")
            q_body = json.loads(res_q.data.decode("utf-8"))
            self.assertEqual(q_body["status"], "success")
            self.assertGreaterEqual(len(q_body["facts"]), 1)

    def test_commit_noise_filtering_entity_crud_and_graphrag_search(self):
        from agent.tools.memory.memory_search import MemorySearchTool

        cstore = get_connector_store(self.workspace)
        conn = cstore.create_connector("github", "Navora", {"repos": "jialexiao341-glitch/Navora"})
        # Previously "新增持续跟进" and "更新跟进" mistakenly created PERSON entities
        cstore.ingest_event(
            conn["id"],
            RawEventDraft(
                source="github",
                source_id="jialexiao341-glitch/Navora@noisy1",
                event_type="github_commit",
                title="[jialexiao341-glitch/Navora] feat(assistant): 新增持续跟进与助理收件箱",
                content="feat(assistant): 新增持续跟进与助理收件箱",
                author="jialexiao341-glitch",
                url="https://github.com/jialexiao341-glitch/Navora/commit/noisy1",
                occurred_at=1766651000.0,
            ),
        )
        run_full_source_dream(self.workspace)
        graph = get_graph_store(self.workspace)
        names = {n["name"] for n in graph.list_entities()}
        self.assertNotIn("新增持续", names)
        self.assertNotIn("更新", names)
        self.assertIn("Navora", names)

        # Entity rename, merge & delete
        p_cn, _ = graph.upsert_entity("person", "唐悦", summary="原型设计")
        p_en, _ = graph.upsert_entity("person", "Nina", summary="移动端")
        proj, _ = graph.upsert_entity("project", "移动端改版")
        graph.upsert_relation(p_en["id"], proj["id"], "owns", "Nina 负责第一版打样")

        merged = graph.merge_entities(p_en["id"], p_cn["id"])
        self.assertIsNotNone(merged)
        self.assertIn("Nina", merged["aliases"])
        self.assertIsNone(graph.get_entity_detail(p_en["id"]))

        renamed = graph.update_entity(p_cn["id"], name="唐悦·Nina")
        self.assertEqual(renamed["name"], "唐悦·Nina")

        # Natural Chinese QA without spaces should match via CJK bigrams & GraphRAG
        class _DummyConfig:
            def __init__(self, ws):
                self._ws = ws
            def get_workspace(self):
                return str(self._ws)

        class _DummyMemoryManager:
            def __init__(self, ws):
                self.config = _DummyConfig(ws)
            async def search(self, **kwargs):
                return []

        tool = MemorySearchTool(_DummyMemoryManager(self.workspace))
        res = tool.execute({"query": "上次移动端改版谁负责打样？"})
        self.assertEqual(res.status, "success")
        self.assertIn("Entity Graph & Bi-temporal Facts", str(res.result))
        self.assertIn("唐悦·Nina", str(res.result))
        self.assertIn("第一版打样", str(res.result))

        self.assertTrue(graph.delete_entity(proj["id"]))
        self.assertIsNone(graph.get_entity_detail(proj["id"]))

    def test_llm_semantic_extraction_and_markdown_preview_renderer(self):
        from channel.web.api.files import _render_markdown_document

        cstore = get_connector_store(self.workspace)
        conn = cstore.create_connector("local_folder", "Notes", {"path": str(self.workspace)})
        cstore.ingest_event(
            conn["id"],
            RawEventDraft(
                source="local_folder",
                source_id="notes/block.md",
                event_type="local_doc",
                title="评审记录",
                content="移动端改版目前卡在场地预订协议盖章，唐悦承诺明天17点前确认。",
                author="me",
                occurred_at=1766652000.0,
            ),
        )

        fake_llm = {
            "entities": [
                {"name": "移动端改版", "category": "project", "aliases": [], "summary": "核心改版项目"},
                {"name": "场地预订协议", "category": "topic", "aliases": [], "summary": "阻塞项"},
                {"name": "唐悦", "category": "person", "aliases": ["Nina"], "summary": "负责人"},
                {"name": "新增持续", "category": "person", "aliases": [], "summary": "噪音应被过滤"},
            ],
            "relations": [
                {
                    "src": "移动端改版",
                    "src_category": "project",
                    "dst": "场地预订协议",
                    "dst_category": "topic",
                    "type": "blocked_by",
                    "fact": "移动端改版卡在场地预订协议盖章",
                    "event_index": 0,
                },
                {
                    "src": "唐悦",
                    "src_category": "person",
                    "dst": "移动端改版",
                    "dst_category": "project",
                    "type": "promised",
                    "fact": "唐悦承诺明天17点前确认交互稿",
                    "event_index": 0,
                },
            ],
        }
        with patch("agent.memory.dream_pipeline._extract_semantic_triples_llm", return_value=fake_llm):
            run_full_source_dream(self.workspace, use_llm=True)

        graph = get_graph_store(self.workspace)
        names = {n["name"] for n in graph.list_entities()}
        self.assertNotIn("新增持续", names)
        facts = graph.query_facts("场地预订协议 盖章")
        self.assertTrue(any(f["relation_type"] == "blocked_by" for f in facts))
        promised = graph.query_facts("唐悦 承诺")
        self.assertTrue(any(f["relation_type"] == "promised" for f in promised))

        # Markdown preview renderer: table, heading, XSS escape, raw link
        rendered = _render_markdown_document(
            "# 交付说明\n\n| 产物 | 路径 |\n| --- | --- |\n| 原型 | `index.html` |\n\n<script>alert(1)</script>",
            "交付说明.md",
            "/api/file?path=demo&raw=1",
        ).decode("utf-8")
        self.assertIn("<h1>交付说明</h1>", rendered)
        self.assertIn("<table>", rendered)
        self.assertIn("<code>index.html</code>", rendered)
        self.assertIn("查看原始 Markdown", rendered)
        self.assertNotIn("<script>alert(1)</script>", rendered)


if __name__ == "__main__":
    unittest.main()

# encoding:utf-8
"""Tests for P0 Sprint 1: Personal Todo engine, Dreaming extraction,
Automated Daily/Weekly Reviews, and Web API endpoints."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from agent.memory.summarizer import MemoryFlushManager
from agent.review.service import ReviewService, reset_review_service
from agent.todo.extractor import extract_todos_from_text
from agent.todo.service import get_todo_store, reset_todo_store
from agent.todo.store import TodoStore


class TestTodoExtractorAndStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_todo_store()
        reset_review_service()

    def tearDown(self):
        reset_todo_store()
        reset_review_service()
        self._tmp.cleanup()

    def test_extract_todos_with_deadline_and_attachments(self):
        ref = datetime(2026, 12, 25, 10, 0)
        text = "\n".join([
            "- 签署场地合同，今天 17:00 截止，附件见 场地预订协议.pdf",
            "- 待办：制作本周订单看板并核对 orders.csv",
            "- [x] 已完成旧任务，不应再次提取",
            "- 普通闲聊没有行动项",
        ])
        items = extract_todos_from_text(text, reference_time=ref, source_type="dreaming")
        self.assertEqual(len(items), 2)

        contract = items[0]
        self.assertIn("签署场地合同", contract["title"])
        self.assertEqual(contract["due_at"], "2026-12-25T17:00")
        self.assertEqual(contract["priority"], "p0")
        self.assertEqual(contract["status"], "today")
        self.assertIn("场地预订协议.pdf", contract["attachments"])

        dashboard = items[1]
        self.assertIn("制作本周订单看板", dashboard["title"])
        self.assertIn("orders.csv", dashboard["attachments"])
        self.assertEqual(dashboard["status"], "inbox")

    def test_store_crud_dedup_priority_and_reminders(self):
        store = TodoStore(self.workspace / "assistant.db")
        now_dt = datetime(2026, 12, 25, 16, 40)
        due_iso = "2026-12-25T17:00"

        t1, created1 = store.upsert_extracted_todo(
            "签署场地合同",
            status="today",
            priority="p0",
            due_at=due_iso,
            attachments=["场地预订协议.pdf"],
            now_ts=now_dt.timestamp() - 3600,
        )
        self.assertTrue(created1)

        # Duplicate title should merge attachments rather than creating a second row
        t1_dup, created2 = store.upsert_extracted_todo(
            "签署场地合同！",
            status="today",
            priority="p0",
            due_at=due_iso,
            attachments=["补充条款.docx"],
            now_ts=now_dt.timestamp() - 1800,
        )
        self.assertFalse(created2)
        self.assertEqual(t1_dup["id"], t1["id"])
        self.assertEqual(t1_dup["attachments"], ["场地预订协议.pdf", "补充条款.docx"])

        # Add a lower priority item and verify ordering
        t2 = store.create_todo("整理下周会议纪要", status="today", priority="p2")
        today_list = store.list_todos(scope="today")
        self.assertEqual([x["id"] for x in today_list], [t1["id"], t2["id"]])

        # Default remind_at is 30 min before 17:00 -> 16:30, so at 16:40 it fires once
        due_reminders = store.claim_due_reminders(now_ts=now_dt.timestamp())
        self.assertEqual(len(due_reminders), 1)
        self.assertEqual(due_reminders[0]["id"], t1["id"])
        # Second claim at the same time must be empty (atomic dedup)
        self.assertEqual(store.claim_due_reminders(now_ts=now_dt.timestamp()), [])

        # Complete and verify counts
        done = store.update_todo(t1["id"], status="done")
        self.assertEqual(done["status"], "done")
        self.assertIsNotNone(done["completed_at"])
        self.assertEqual(store.counts()["done"], 1)
        self.assertEqual(store.counts()["today"], 1)

    def test_memory_daily_summary_triggers_todo_ingestion(self):
        mgr = MemoryFlushManager(workspace_dir=self.workspace)
        ok = mgr.write_daily_summary(
            "- 待办：提交采购预算，明天下午 16:00 截止",
            reason="trim",
        )
        self.assertTrue(ok)
        store = get_todo_store(self.workspace)
        items = store.list_todos(scope="all")
        self.assertEqual(len(items), 1)
        self.assertIn("提交采购预算", items[0]["title"])
        self.assertEqual(items[0]["source_type"], "daily_summary")

    def test_review_service_daily_weekly_and_schedule(self):
        store = get_todo_store(self.workspace)
        now = datetime(2026, 12, 27, 22, 15)  # Sunday 22:15
        done_todo = store.create_todo("交付本周订单看板", status="today", priority="p0", now_ts=now.timestamp() - 7200)
        store.update_todo(done_todo["id"], status="done", now_ts=now.timestamp() - 3600)
        store.create_todo("跟进雨天备货方案", status="today", priority="p1", due_at="2026-12-28T14:00", now_ts=now.timestamp() - 1800)

        mem_dir = self.workspace / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "2026-12-27.md").write_text(
            "## Daily Summary\n\n- 完成三场用户访谈，确认离线地图需求\n",
            encoding="utf-8",
        )

        svc = ReviewService(self.workspace / "assistant.db", workspace_dir=self.workspace)
        # Before 22:00 should not auto-generate
        self.assertEqual(svc.maybe_run_scheduled_reviews(now=datetime(2026, 12, 27, 21, 59)), [])

        # Sunday 22:15 generates both daily and weekly reviews once
        generated = svc.maybe_run_scheduled_reviews(now=now)
        self.assertEqual(len(generated), 2)
        types = {r["period_type"] for r in generated}
        self.assertEqual(types, {"daily", "weekly"})

        daily = next(r for r in generated if r["period_type"] == "daily")
        self.assertTrue(any("交付本周订单看板" in p for p in daily["progress"]))
        self.assertTrue(any("完成三场用户访谈" in p for p in daily["progress"]))
        self.assertTrue(any("跟进雨天备货方案" in n for n in daily["next_steps"]))

        # Idempotent on second call
        self.assertEqual(svc.maybe_run_scheduled_reviews(now=now + timedelta(minutes=5)), [])


class TestTodosAndReviewsWebApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name)
        reset_todo_store()
        reset_review_service()

    def tearDown(self):
        reset_todo_store()
        reset_review_service()
        self._tmp.cleanup()

    def test_web_api_roundtrip(self):
        from channel.web.web_channel import build_app

        app = build_app()
        with patch("common.state_dir.shared_root", return_value=self.workspace), \
             patch("channel.web.api.todos._require_auth", return_value=None), \
             patch("channel.web.api.reviews._require_auth", return_value=None), \
             patch("agent.review.service.start_review_background_loop", return_value=None):
            # Create todo
            res = app.request(
                "/api/todos",
                method="POST",
                data=json.dumps({
                    "title": "核对本周 1248 笔订单",
                    "priority": "p0",
                    "due_at": "2026-12-25T17:00",
                    "attachments": ["orders.csv"],
                }),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(res.status.split()[0], "200")
            body = json.loads(res.data.decode("utf-8"))
            self.assertEqual(body["status"], "success")
            todo_id = body["todo"]["id"]

            # List todos
            res_list = app.request("/api/todos?scope=today", method="GET")
            list_body = json.loads(res_list.data.decode("utf-8"))
            self.assertEqual(len(list_body["todos"]), 1)

            # Dispatch todo to Work
            res_disp = app.request(
                "/api/todos/dispatch",
                method="POST",
                data=json.dumps({"id": todo_id}),
                headers={"Content-Type": "application/json"},
            )
            disp_body = json.loads(res_disp.data.decode("utf-8"))
            self.assertEqual(disp_body["status"], "success")
            self.assertEqual(disp_body["todo"]["status"], "in_progress")
            self.assertTrue(disp_body["session_id"].startswith("todo_"))
            self.assertIn("orders.csv", disp_body["prompt"])

            # Generate daily review
            res_rev = app.request(
                "/api/reviews/generate",
                method="POST",
                data=json.dumps({"period_type": "daily"}),
                headers={"Content-Type": "application/json"},
            )
            rev_body = json.loads(res_rev.data.decode("utf-8"))
            self.assertEqual(rev_body["status"], "success")
            self.assertEqual(rev_body["review"]["period_type"], "daily")

            # List reviews
            res_revs = app.request("/api/reviews?period_type=daily", method="GET")
            revs_body = json.loads(res_revs.data.decode("utf-8"))
            self.assertEqual(len(revs_body["reviews"]), 1)


if __name__ == "__main__":
    unittest.main()
